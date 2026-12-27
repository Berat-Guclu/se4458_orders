import json
from pathlib import Path
from unittest.mock import patch
import boto3
import pytest
from moto import mock_aws
from build import ROOT, resources
from runner import Runner

def sample(n):
    return json.loads(next((ROOT/'samples').glob(f'T{n:02}-*.json')).read_text())


@pytest.fixture()
def app(monkeypatch):
    for k,v in dict(AWS_DEFAULT_REGION='us-east-1',AWS_ACCESS_KEY_ID='testing',
                    AWS_SECRET_ACCESS_KEY='testing',TABLE='orders',INPUT_BUCKET='incoming',
                    REPORT_BUCKET='reports').items():
        monkeypatch.setenv(k,v)
    with mock_aws():
        boto3.client('dynamodb').create_table(TableName='orders',**resources['Data']['Properties'])
        s3 = boto3.client('s3')
        for name in ('incoming','reports'):
            s3.create_bucket(Bucket=name)
        s3.put_bucket_versioning(Bucket='incoming',VersioningConfiguration={'Status':'Enabled'})
        runner = Runner()
        seed = dict(RequestType='Create',ResourceProperties=resources['Catalog']['Properties'],
                    ResponseURL='https://example.invalid',StackId='stack',RequestId='req',LogicalResourceId='seed')
        with patch('urllib.request.urlopen') as request:
            runner.fns['Seed'].handler(seed,None)
            assert json.loads(request.call_args.args[0].data)['Status']=='SUCCESS'
        runner.read = runner.fns['Commit'].lookup
        def upload(order):
            key = 'orders/test.json'
            response = s3.put_object(Bucket='incoming',Key=key,Body=json.dumps(order).encode())
            return {'detail':{'bucket':{'name':'incoming'},'object':{'key':key,'version-id':response['VersionId']}}}
        runner.upload = upload
        runner.submit = lambda n: runner.run('Order',upload(sample(n)))
        yield runner


def test_T01_valid(app):
    assert app.submit(1)['status']=='CONFIRMED'
    assert app.read('ORDER#ORD-1001')['totalCents']==25000

@pytest.mark.parametrize('n,reason',[(2,'INVALID_ORDER'),(3,'INSUFFICIENT_STOCK'),(4,'CUSTOMER_INELIGIBLE'),(7,'PAYMENT_DECLINED')],ids=['T02','T03','T04','T07'])
def test_rejection(app,n,reason):
    assert app.submit(n)['reason']==reason
    pk='ORDER#'+sample(n)['orderId']
    assert app.read(pk)['status']=='REJECTED'
    assert not app.read(pk,'CAPTURE')
    assert app.read('PRODUCT#P100')['stock']==100
    assert app.trace.count('Authorize payment')==int(n==7)

def test_T05_multiple(app):
    assert app.submit(5)['status']=='CONFIRMED'
    hdr=app.read('ORDER#ORD-1005')
    assert [hdr[k] for k in ('subtotalCents','discountCents','deliveryCents','totalCents')]==[60000,6000,1500,55500]
    assert app.read('ORDER#ORD-1005','ITEM#P200')['unitPriceCents']==10000
    assert [app.read('PRODUCT#'+pid)['stock'] for pid in ('P100','P200')]==[98,99]
    assert app.trace.count('Read product')==2

def test_T06_transient(app):
    assert app.submit(6)['status']=='CONFIRMED'
    assert app.trace.count('Authorize payment')==2
    assert app.trace.count('Commit decision')==1

def test_T08_duplicate(app):
    event=app.upload(sample(1))
    app.upload(sample(4))
    assert app.run('Order',event)['status']=='CONFIRMED'
    assert app.submit(8)['status']=='DUPLICATE'
    assert app.read('PRODUCT#P100')['stock']==99
    assert app.trace.count('Authorize payment')==1
    assert app.read('ORDER#ORD-1001','CAPTURE')['amountCents']==25000

def test_T09_inventory(app):
    assert app.submit(9)['status']=='CONFIRMED'
    assert app.read('PRODUCT#P100')['stock']==98
    assert app.read('ORDER#ORD-1009')['discountCents']==0

def test_T10_history(app):
    app.submit(10)
    fn=app.fns['Commit']
    fn.db.update_item(TableName='orders',Key=fn.encode(fn.key('PRODUCT#P100')),
                      UpdateExpression='SET unitPriceCents = :p',ExpressionAttributeValues=fn.encode({':p':30000}))
    assert app.read('PRODUCT#P100')['unitPriceCents']==30000
    assert app.read('ORDER#ORD-1010','ITEM#P100')['unitPriceCents']==25000
    assert app.read('ORDER#ORD-1010')['totalCents']==25000

def test_T11_reporting_logic_and_schedule_config(app):
    timer=resources['Timer']['Properties']
    assert timer['Target']['Arn']=={'Ref':'ReportFlow'}
    assert timer['ScheduleExpression']=='rate(5 minutes)'
    assert app.run('Report',{})['totalProcessed']==0
    for n in [1,2,3,4,5,6,7,8,9,10]:
        app.submit(n)
    r=app.run('Report',json.loads(timer['Target']['Input']))
    saved=json.load(app.fns['Publish'].s3.get_object(Bucket='reports',Key=r['key'])['Body'])
    assert [saved[k] for k in ('totalProcessed','successful','rejected','totalRevenueUSD')]==[9,5,4,'1805.00']

def test_notification_outage(app):
    o=json.loads((ROOT/'samples/extra-deferred.json').read_text())
    assert app.run('Order',app.upload(o))['notification']=='DEFERRED'
    assert app.trace.count('Notify customer')==3
    assert app.trace.count('Authorize payment')==1
    assert app.read('ORDER#ORD-1011')['status']=='CONFIRMED'

def test_competing_commits(app):
    commit=app.fns['Commit'].handler
    base=dict(sample(1),authorization='AUTH-1',items=[dict(productId='P300',quantity=1,unitPriceCents=3500)],
              totalCents=3500,subtotalCents=3500,discountCents=0,deliveryCents=0)
    assert commit(base,None)['status']=='CONFIRMED'
    assert commit(base,None)['status']=='DUPLICATE'
    assert commit(dict(base,orderId='OTHER'),None)['status']=='REJECTED'
    assert not app.read('ORDER#OTHER','CAPTURE')
    assert app.read('PRODUCT#P300')['stock']==0

def test_missing_identifier(app):
    event=app.upload({'items':[]})
    rejected=app.run('Order',event)
    assert app.read('ORDER#'+rejected['orderId'])['status']=='REJECTED'
    assert app.run('Order',event)['status']=='DUPLICATE'
