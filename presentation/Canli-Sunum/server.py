"""Loopback-only presentation server. The browser never receives AWS credentials."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os, sys, json, threading, time, secrets, re, signal, atexit
from datetime import datetime, timezone, timedelta
from pathlib import Path
from decimal import Decimal
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, BotoCoreError
from boto3.dynamodb.types import TypeDeserializer

BASE = Path(__file__).resolve().parent
ACCOUNT = os.environ.get('EXPECTED_ACCOUNT_ID', '')
if not re.fullmatch(r'[0-9]{12}', ACCOUNT):
    sys.exit('Set EXPECTED_ACCOUNT_ID to the personal account first.')
REGION = 'eu-central-1'
STACK = 'se4458-orders'
HOST = '127.0.0.1:4468'
NONCE = secrets.token_hex(24)
conf = Config(connect_timeout=5,read_timeout=10,retries={'max_attempts':2},region_name=REGION)
session = None
clients = {}
guard_lock = threading.RLock()
schedule_lock = threading.RLock()
window = None
last_status = ''
class Problem(Exception):
    pass

def client(service):
    global session
    with guard_lock:
        if session is None:
            session = boto3.Session(profile_name='se4458',region_name=REGION)
        if service not in clients:
            clients[service]=session.client(service,config=conf)
        return clients[service]

def guard():
    if client('sts').get_caller_identity()['Account'] != ACCOUNT:
        raise Problem('Hesap eşleşmiyor. İşlem durduruldu.')

def resources():
    stack=client('cloudformation').describe_stacks(StackName=STACK)['Stacks'][0]
    if not stack['StackId'].startswith(f'arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{STACK}/'):
        raise Problem('Beklenen Frankfurt projesi bulunamadı.')
    outputs={r['OutputKey']:r['OutputValue'] for r in stack['Outputs']}
    for k,s in [('OrderFlow','Order'),('ReportFlow','Report')]:
        if outputs[k]!=f'arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:{STACK}-{s}':
            raise Problem('İş akışı hedefi değişmiş.')
    for k in ['Incoming','Reports','Data','Timer']:
        if not outputs[k].lower().startswith(STACK+'-'+k.lower()+'-'):
            raise Problem('Beklenmeyen kaynak adı.')
    return outputs

def decode(item):
    d=TypeDeserializer()
    return {k:d.deserialize(v) for k,v in item.items() if k in {'pk','sk','stock','productId','unitPriceCents','eligible','status','totalCents','amountCents','processedAt','quantity','notification','reason','customerId','deliveryCents','discountCents','subtotalCents','orderId','deliveryType','paymentMethod','demoOwner','previousStatus','reversedAt','voidedAmountCents','previousTotalCents','raceGroup'}}

def data(out):
    db=client('dynamodb')
    rows=[]
    query=dict(TableName=out['Data'],ConsistentRead=True)
    for _ in range(8):
        page=db.scan(**query)
        rows.extend(decode(x) for x in page['Items'])
        if 'LastEvaluatedKey' not in page: break
        query['ExclusiveStartKey']=page['LastEvaluatedKey']
    orders=sorted([r for r in rows if r.get('processedAt') and r.get('sk')=='META' and r.get('pk','').startswith('ORDER#')],key=lambda x:x['processedAt'],reverse=True)[:60]
    keep={x['pk'] for x in orders}
    return dict(rows=[r for r in rows if r.get('pk') in keep or r.get('pk','').startswith(('PRODUCT#','CUSTOMER#'))],orders=orders)

def browse(out,d):
    # Only this project's two JSON prefixes can be read from the local UI.
    kind=d.get('kind')
    if kind not in ('orders','reports'):
        raise Problem('Geçersiz klasör.')
    prefix=kind+'/'
    args=dict(Bucket=out['Incoming' if kind=='orders' else 'Reports'],ExpectedBucketOwner=ACCOUNT)
    s3=client('s3')
    def valid(key):
        return isinstance(key,str) and key.startswith(prefix) and key.endswith('.json') and len(key)<=512 and '..' not in key and not any(ord(c)<32 for c in key)
    if 'key' not in d:
        rows=[]
        pages=s3.get_paginator('list_objects_v2').paginate(**args,Prefix=prefix,PaginationConfig={'MaxItems':5000})
        for page in pages:
            rows.extend(dict(key=x['Key'],at=x['LastModified'].isoformat(),size=x['Size'])
                        for x in page.get('Contents',[]) if valid(x['Key']))
        rows.sort(key=lambda x:(x['at'],x['key']),reverse=True)
        return dict(files=rows[:200],limited=len(rows)>200 or bool(page.get('IsTruncated')))
    key=d['key']
    if not valid(key):
        raise Problem('Bu dosya sunuma ait değil.')
    response=s3.get_object(**args,Key=key)
    with response['Body'] as body:
        raw=body.read(32769)
    if len(raw)>32768:
        raise Problem('Önizleme sınırı 32 KB.')
    try:
        obj=json.loads(raw)
        if not isinstance(obj,dict): raise ValueError()
    except (ValueError,RecursionError):
        raise Problem('Dosya geçerli bir JSON nesnesi içermiyor.')
    fields=('orderId','customerId','items','deliveryType','paymentMethod','simulate') if kind=='orders' else (
        'generatedAt','periodStart','periodEnd','totalProcessed','successful','rejected','totalRevenueCents','totalRevenueUSD')
    record={k:v for k,v in obj.items() if k in fields and type(v) in (str,int,float,bool)}
    if kind=='orders' and isinstance(obj.get('items'),list):
        record['items']=[{k:v for k,v in x.items() if k in ('productId','quantity') and type(v) in (str,int)}
                         for x in obj['items'] if isinstance(x,dict)]
    return dict(record=record,filtered=record!=obj)

def make_order(d):
    oid=d.get('id','')
    if not isinstance(oid,str) or not re.fullmatch(r'DEMO-[A-F0-9]{8}',oid):
        raise Problem('Sipariş numarası geçersiz.')
    q=d.get('q',2); k=d.get('k',1)
    if type(q)!=int or type(k)!=int or not 1<=q<=3 or not 0<=k<=2:
        raise Problem('Adet aralık dışında.')
    case=d.get('scenario','cart')
    if case not in ('cart','invalid','stock','blocked','TEMPORARY','PERMANENT','NOTIFICATION'):
        raise Problem('Geçersiz senaryo.')
    items=[dict(productId='P100',quantity={'invalid':0,'stock':999}.get(case,q))]
    if k: items.append(dict(productId='P200',quantity=k))
    doc=dict(orderId=oid,customerId='CUST-102' if case=='blocked' else 'CUST-101',items=items,paymentMethod='CREDIT_CARD',deliveryType='STANDARD' if d.get('standard') is True else 'EXPRESS')
    if case.isupper(): doc['simulate']=case
    return doc

# The browser only selects a predefined exercise. The server owns all keys,
# order IDs, request bodies and workflow ARNs.
runs={}
run_lock=threading.RLock()
def product(out,pid):
    r=client('dynamodb').get_item(TableName=out['Data'],Key={'pk':{'S':'PRODUCT#'+pid},'sk':{'S':'META'}},ConsistentRead=True)
    if not r.get('Item'):raise Problem('Ürün kaydı bulunamadı.')
    return decode(r['Item'])

def special_sku(out,pid,owner,price):
    client('dynamodb').put_item(TableName=out['Data'],ConditionExpression='attribute_not_exists(pk)',
        Item={'pk':{'S':'PRODUCT#'+pid},'sk':{'S':'META'},'productId':{'S':pid},
              'stock':{'N':'1'},'unitPriceCents':{'N':str(price)},'demoOwner':{'S':owner}})

def claim_mouse(out,group):
    # Only the order workflow decrements stock. This marker scopes undo to one pair.
    db=client('dynamodb')
    try:
        result=db.update_item(TableName=out['Data'],
            Key={'pk':{'S':'PRODUCT#P300'},'sk':{'S':'META'}},
            UpdateExpression='SET raceGroup = :g REMOVE reversedAt',
            ConditionExpression=('productId = :id AND #s = :one AND unitPriceCents = :price '
                                 'AND (attribute_not_exists(raceGroup) OR attribute_exists(reversedAt))'),
            ExpressionAttributeNames={'#s':'stock'},ReturnValues='ALL_NEW',
            ExpressionAttributeValues={':id':{'S':'P300'},':one':{'N':'1'},':price':{'N':'3500'},':g':{'S':group}})
        return decode(result['Attributes'])
    except db.exceptions.ConditionalCheckFailedException:
        raise Problem('P300 hazır değil. Sayfayı yenile ve önceki yarışı geri al.')

def send_file(out,doc,tag):
    key='orders/'+doc['orderId']+'-'+tag+'.json'
    client('s3').put_object(Bucket=out['Incoming'],Key=key,ExpectedBucketOwner=ACCOUNT,
        Body=json.dumps(doc).encode(),ContentType='application/json')
    return dict(key=key,doc=doc,status='WAITING',steps=[])

def read_order(out,entry):
    if entry.get('head'):return
    sf=client('stepfunctions')
    if not entry.get('arn'):
        # Select by exact EventBridge bucket + object key, never by latest run.
        candidates=sf.list_executions(stateMachineArn=out['OrderFlow'],maxResults=24)['executions']
        for row in candidates:
            if row['startDate'].timestamp()<entry['since']-10:continue
            desc=sf.describe_execution(executionArn=row['executionArn'])
            detail=json.loads(desc['input']).get('detail',{})
            if detail.get('bucket',{}).get('name')==out['Incoming'] and detail.get('object',{}).get('key')==entry['key']:
                entry['arn']=row['executionArn']
                break
        else:return
    else:desc=sf.describe_execution(executionArn=entry['arn'])
    history=sf.get_execution_history(executionArn=entry['arn'],maxResults=400,includeExecutionData=False)['events']
    steps=[];fails=[];attempts=notices=0
    for e in history:
        name=e.get('stateEnteredEventDetails',{}).get('name')
        if name:steps.append(name)
        if e['type']=='LambdaFunctionFailed':
            fails.append(e['lambdaFunctionFailedEventDetails'].get('error','LambdaFunctionFailed'))
        if e['type']=='LambdaFunctionScheduled':
            fn=e.get('lambdaFunctionScheduledEventDetails',{}).get('resource','')
            if fn.endswith('-Payment'):attempts+=1
            if fn.endswith('-Notify') and 'Defer notification' not in steps:notices+=1
    entry.update(steps=steps,fails=fails,maps=steps.count('Read product'),payment=attempts,notices=notices,
                 status=desc['status'],execution=desc['name'],started=desc['startDate'].isoformat())
    if desc['status']=='RUNNING':return
    if desc['status']!='SUCCEEDED' and desc.get('error')!='OrderRejected':
        raise Problem('Step Functions · '+desc['status']+' · '+desc.get('error','İş akışı hatası'))
    rs=client('dynamodb').query(TableName=out['Data'],KeyConditionExpression='pk = :pk',
          ExpressionAttributeValues={':pk':{'S':'ORDER#'+entry['doc']['orderId']}},ConsistentRead=True)
    receipt=[decode(x) for x in rs['Items']]
    head=next((r for r in receipt if r['sk']=='META'),None)
    if not head:return
    charges=[r for r in receipt if r['sk']=='CAPTURE']
    duplicate='Duplicate ignored' in steps or json.loads(desc.get('output') or '{}').get('status')=='DUPLICATE'
    entry.update(status='DUPLICATE' if duplicate else head['status'],head=head,receipt=receipt,
        captures=len(charges),capture=sum(int(x['amountCents']) for x in charges),stopped=desc['stopDate'].isoformat())

def unused_day(out):
    today=datetime.now(timezone.utc).date()
    used=set()
    query=dict(TableName=out['Data'],ConsistentRead=True,ProjectionExpression='processedAt',
               FilterExpression='attribute_exists(processedAt)')
    while True:
        res=client('dynamodb').scan(**query)
        used.update(row['processedAt']['S'][:10] for row in res['Items'])
        if not res.get('LastEvaluatedKey'):break
        query['ExclusiveStartKey']=res['LastEvaluatedKey']
    for k in range(1,3661):
        day=(today-timedelta(days=k)).isoformat()
        if day not in used:return day
    raise Problem('Siparişsiz geçmiş gün bulunamadı.')

def submit_live(out,d):
    from concurrent.futures import ThreadPoolExecutor
    n=d.get('slide');c=d.get('choice');token=d.get('requestId')
    if type(n)!=int or type(c)!=int or not 4<=n<=12 or not 0<=c<[4,2,2,2,1,2,1,1,1][n-4]:
        raise Problem('Geçersiz senaryo.')
    if not isinstance(token,str) or not re.fullmatch('[a-f0-9]{32}',token):raise Problem('Geçersiz istek.')
    with run_lock:
        now=time.time()
        for key in list(runs):
            if runs[key]['since']<now-3600:del runs[key]
        if token in runs:return public_run(runs[token])
        if any(not x.get('done') and x['since']>now-150 for x in runs.values()):
            raise Problem('Önceki AWS çalışması sürüyor. Bitmesini bekle.')
        group=secrets.token_hex(6).upper()
        job=dict(slide=n,choice=c,since=now,orders=[],done=False)
        if n in (10,11):
            payload={'trigger':'manual'}
            if n==11:payload=dict(trigger='historical',day=unused_day(out))
            run=client('stepfunctions').start_execution(stateMachineArn=out['ReportFlow'],name='web-'+group,input=json.dumps(payload))
            job.update(trigger=payload['trigger'],day=payload.get('day'),arn=run['executionArn'],execution='web-'+group,status='RUNNING')
        else:
            case={4:['cart','invalid','stock','blocked'][c],5:'PERMANENT' if c else 'cart',
                  6:'PERMANENT' if c else 'TEMPORARY',7:'NOTIFICATION' if c else 'cart',
                  9:'cart' if c else 'NOTIFICATION'}.get(n,'cart')
            dual=n==5 or (n==4 and c==0)
            doc=make_order(dict(id='DEMO-'+group[:8],scenario=case,q=2 if dual else 1,k=int(dual),standard=not dual))
            doc['orderId']='DEMO-'+group
            if n==12:
                doc['items']=[dict(productId='P300',quantity=1)]
                job.update(group=group,products=[claim_mouse(out,group)])
                with ThreadPoolExecutor(max_workers=2) as pool:
                    work=[pool.submit(send_file,out,dict(doc,orderId='RACE-'+side+'-'+group),side) for side in 'AB']
                    for fut in work:
                        try:job['orders'].append(fut.result())
                        except (BotoCoreError,ClientError):job['partial']=True
                if not job['orders']:raise Problem('S3 yüklemesi başarısız oldu.')
            else:
                if n==7 and c==0:
                    pid='MON-PRICE-'+group
                    doc['orderId']='PRICE-'+group
                    doc['items']=[dict(productId=pid,quantity=1)]
                    special_sku(out,pid,doc['orderId'],25000)
                job['products']=[product(out,x['productId']) for x in doc['items']]
                job['orders']=[send_file(out,doc,'original')]
            for entry in job['orders']:entry.update(since=now,before=[int(p['stock']) for p in job['products']])
        runs[token]=job
        return public_run(job)

def public_run(job):
    return dict({k:v for k,v in job.items() if k not in ('arn','orders','since')},
           orders=[{k:v for k,v in r.items() if k not in ('arn','since')} for r in job['orders']])

def poll_live(out,d):
    with run_lock:
        job=runs.get(d.get('requestId'))
        if job is None:raise Problem('Çalışma bulunamadı. Veriler menüsünü kontrol et.')
        if job['done']:return public_run(job)
        try:
            if job['slide'] in (10,11):
                sf=client('stepfunctions')
                e=sf.describe_execution(executionArn=job['arn'])
                job['status']=e['status']
                if e['status']=='RUNNING':return public_run(job)
                if e['status']!='SUCCEEDED':raise Problem('Rapor akışı · '+e['status'])
                key=json.loads(e['output'])['key']
                payload=browse(out,dict(kind='reports',key=key))['record']
                if job.get('day') and payload['periodStart'][:10]!=job['day']:raise Problem('Rapor dönemi eşleşmedi.')
                job.update(report=payload,key=key,done=True)
            else:
                for x in job['orders']:
                    read_order(out,x)
                    if 'head' in x and 'after' not in x:
                        x['after']=[int(product(out,p['productId'])['stock']) for p in job['products']]
                if all(x.get('head') for x in job['orders']):
                    if job['slide']==8 and len(job['orders'])==1:
                        a=job['orders'][0]
                        b=send_file(out,a['doc'],'copy')
                        b.update(since=time.time()-2,before=a['after'])
                        job['orders'].append(b)
                    else:
                        job.update(done=True,final=[product(out,p['productId']) for p in job['products']])
        except Problem:
            job['done']=True
            raise
        return public_run(job)

def get_report(out):
    sf=client('stepfunctions')
    success=sf.list_executions(stateMachineArn=out['ReportFlow'],statusFilter='SUCCEEDED',maxResults=20)['executions']
    if not success: return dict(report=None)
    for entry in success:
        e=sf.describe_execution(executionArn=entry['executionArn'])
        if json.loads(e['input']).get('trigger')=='scheduler':break
    else:return dict(report=None)
    key=json.loads(e.get('output') or '{}').get('key','')
    if not key.startswith('reports/') or not key.endswith('.json'):raise Problem('Rapor yolu doğrulanamadı.')
    doc=browse(out,dict(kind='reports',key=key))['record']
    return dict(report=doc,key=key,trigger=json.loads(e['input']).get('trigger','manual'),execution=e['name'])

def timer(out):
    s=client('scheduler').get_schedule(Name=out['Timer'])
    if s['Target']['Arn']!=out['ReportFlow'] or s['ScheduleExpression']!='rate(5 minutes)':
        raise Problem('Zamanlayıcı hedefi veya aralığı değişmiş.')
    return s

def schedule_info(out):
    s=timer(out)
    return dict(enabled=s['State']=='ENABLED',owns=window is not None,expression=s['ScheduleExpression'],until=s['EndDate'].isoformat() if s.get('EndDate') else None,notice=last_status,**get_report(out))

def update(out,s,state,end=None):
    args={k:s[k] for k in ['Name','GroupName','ScheduleExpression','FlexibleTimeWindow','Target','ScheduleExpressionTimezone','StartDate','Description','ActionAfterCompletion','KmsKeyArn'] if k in s}
    if end:args['EndDate']=end
    client('scheduler').update_schedule(**args,State=state)

def stop_schedule(reason='stopped'):
    global window,last_status
    with schedule_lock:
        if not window: return
        guard()
        out=resources()
        s=timer(out)
        if s.get('EndDate') and abs((s['EndDate']-window['end']).total_seconds())<2:
            update(out,s,'DISABLED',window['prior'])
        window=None
        last_status=reason

def watch(w):
    while window is w:
        time.sleep(8)
        if window is not w:return
        try:
            guard()
            out=resources()
            recent=get_report(out)
            if window is not w:return
            if recent.get('trigger')=='scheduler' and recent.get('key')!=w['key']:
                stop_schedule('generated');return
            if datetime.now(timezone.utc)>=w['end']:
                stop_schedule('timeout');return
        except Exception:
            if datetime.now(timezone.utc)>w['end']+timedelta(minutes=1):return

def start_schedule(out):
    global window,last_status
    with schedule_lock:
        s=timer(out)
        if s['State']!='DISABLED' or window:raise Problem('Zamanlayıcı zaten açık.')
        w=dict(key=get_report(out).get('key'),end=datetime.now(timezone.utc).replace(microsecond=0)+timedelta(minutes=7),prior=s.get('EndDate'))
        update(out,s,'ENABLED',w['end'])
        window=w;last_status='waiting'
        threading.Thread(target=watch,args=(w,),daemon=True).start()

def race_state(out,d):
    current=product(out,'P300')
    if 'group' not in d and (not current.get('raceGroup') or current.get('reversedAt')):
        return dict(empty=True,stock=current['stock'])
    group=d.get('group',current.get('raceGroup'))
    if not isinstance(group,str) or not re.fullmatch('[A-F0-9]{12}',group):
        raise Problem('Yarış numarası geçersiz.')
    if current.get('raceGroup')!=group or current.get('productId')!='P300' or current.get('unitPriceCents')!=3500:
        raise Problem('Bu yarış artık güncel değil. Sayfayı yenile.')
    orders=[]
    for side in 'AB':
        oid='RACE-'+side+'-'+group
        rs=client('dynamodb').query(TableName=out['Data'],KeyConditionExpression='pk = :pk',
              ExpressionAttributeValues={':pk':{'S':'ORDER#'+oid}},ConsistentRead=True)
        rows=[decode(x) for x in rs['Items']]
        meta=next((x for x in rows if x['sk']=='META'),{})
        if not meta and 'group' not in d:
            return dict(pending=True,group=group)
        if meta.get('orderId')!=oid or meta.get('customerId')!='CUST-101':
            raise Problem('Yarışın iki siparişi de tamamlanmış olmalı.')
        charge=next((x for x in rows if x['sk']=='CAPTURE'),{})
        orders.append(dict(doc={'orderId':oid},key='orders/'+oid+'-'+side+'.json',head=meta,
             receipt=rows,capture=charge.get('amountCents',0),status=meta['status'],steps=[]))
    undone=all(x['status']=='REVERSED' for x in orders)
    return dict(done=True,slide=12,choice=0,group=group,products=[dict(current,stock=1)],final=[current],orders=orders,undone=undone)

def undo_race(out,d):
    # Compensate only the dedicated pair, preserving the original audit history.
    from boto3.dynamodb.types import TypeSerializer
    enc=TypeSerializer().serialize
    def values(**kw):return {':'+k:enc(v) for k,v in kw.items()}
    with run_lock:
        if not d.get('group'):raise Problem('Yarış numarası gerekli.')
        race_info=race_state(out,d)
        if race_info['undone']:return race_info
        pair=race_info['orders']
        if sorted(x['status'] for x in pair)!=['CONFIRMED','REJECTED']:
            raise Problem('Yarış tek onay ve tek ret ile bitmedi.')
        pid=race_info['final'][0]['productId']
        win=next(x for x in pair if x['status']=='CONFIRMED')
        winner=win['head']['pk']
        timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        def item(pk,sk='META'):
            return dict(TableName=out['Data'],Key={'pk':enc(pk),'sk':enc(sk)})
        ops=[{'Update':dict(item('PRODUCT#'+pid),
               UpdateExpression='SET #s = :one, reversedAt = :now',
               ConditionExpression='raceGroup = :owner AND productId = :pid AND #s = :zero AND attribute_not_exists(reversedAt)',
               ExpressionAttributeNames={'#s':'stock'},
               ExpressionAttributeValues=values(owner=d['group'],pid='P300',zero=0,one=1,now=timestamp))},
             {'ConditionCheck':dict(item(winner,'ITEM#'+pid),
               ConditionExpression='productId = :p AND quantity = :one AND unitPriceCents = :fee',
               ExpressionAttributeValues=values(p=pid,one=1,fee=3500))},
             {'Update':dict(item(winner,'CAPTURE'),
               ConditionExpression='amountCents = :fee AND attribute_not_exists(reversedAt)',
               UpdateExpression='SET amountCents = :zero, voidedAmountCents = :fee, reversedAt = :now',
               ExpressionAttributeValues=values(fee=3500,zero=0,now=timestamp))}]
        for x in pair:
            status=x['status']
            ops.append({'Update':dict(item(x['head']['pk']),
                 ConditionExpression='#s = :old AND totalCents = :amount AND attribute_not_exists(reversedAt)',
                 UpdateExpression='SET #s = :new, previousStatus = :old, reversedAt = :now, totalCents = :zero, previousTotalCents = :amount',
                 ExpressionAttributeNames={'#s':'status'},ExpressionAttributeValues=values(
                    old=status,amount=3500 if status=='CONFIRMED' else 0,new='REVERSED',zero=0,now=timestamp))})
        client('dynamodb').transact_write_items(TransactItems=ops)
        return race_state(out,d)

def api(d):
    guard()
    out=resources()
    op=d.get('op')
    sf=client('stepfunctions')
    if op=='info':
        return dict(region=REGION,stack=STACK)
    if op=='functions':
        names=['Validate','Customer','Product','Price','Payment','Commit','Notify','Report','Publish','Seed']
        rows=[]
        for name in names:
            x=client('lambda').get_function_configuration(FunctionName=STACK+'-'+name)
            rows.append(dict(name=name,state=x['State'],runtime=x['Runtime'],memory=x['MemorySize'],timeout=x['Timeout'],handler=x['Handler']))
        return dict(functions=rows)
    if op=='browse':return browse(out,d)
    if op=='database':return data(out)
    if op=='flows':
        flows=[]
        for k in ('OrderFlow','ReportFlow'):
            arn=out[k]
            m=sf.describe_state_machine(stateMachineArn=arn)
            states=json.loads(m['definition'])['States']
            runs=sf.list_executions(stateMachineArn=arn,maxResults=6)['executions']
            flows.append(dict(name=m['name'],type=m['type'],state=m['status'],states=[dict(name=n,type=v['Type']) for n,v in states.items()],runs=[dict(at=r['startDate'].isoformat(),status=r['status']) for r in runs]))
        return dict(flows=flows)
    if op=='race_state':return race_state(out,d)
    if op=='undo_race':return undo_race(out,d)
    if op=='start':return submit_live(out,d)
    if op=='progress':return poll_live(out,d)
    if op=='schedule_on':start_schedule(out)
    if op=='schedule_off':stop_schedule()
    if op in ('schedule_on','schedule_off','schedule'):return schedule_info(out)
    if op=='report':return get_report(out)
    raise Problem('Bilinmeyen işlem.')

class Web(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,output,code=200,kind='application/json'):
        body=(json.dumps(output,default=lambda v:int(v) if isinstance(v,Decimal) else str(v)) if kind=='application/json' else output).encode()
        self.send_response(code)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.headers.get('Host')!=HOST or self.path not in ['/','/index.html']:return self.send({},404)
        html=(BASE/'index.html').read_text().replace('const liveNonce=""','const liveNonce='+json.dumps(NONCE))
        self.send(html,kind='text/html')
    def do_POST(self):
        if (self.path!='/api' or self.headers.get('Host')!=HOST or self.headers.get('Origin')!='http://'+HOST or self.headers.get('X-Demo')!=NONCE or self.headers.get_content_type()!='application/json'):
            return self.send({},403)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n>1600 or n<2:return self.send({},400)
            d=json.loads(self.rfile.read(n))
            ret=api(d)
        except Problem as exc: return self.send(dict(error=str(exc)),400)
        except ClientError as exc:
            return self.send(dict(error='AWS · '+exc.response['Error']['Code']),503)
        except BotoCoreError as exc:
            return self.send(dict(error='AWS oturumunu yenile · '+type(exc).__name__),503)
        except Exception as exc:
            return self.send(dict(error='Demo · '+type(exc).__name__),500)
        self.send(ret)

if __name__=='__main__':
    atexit.register(stop_schedule)
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
    web=ThreadingHTTPServer(('127.0.0.1',4468),Web)
    print('http://'+HOST,flush=True)
    web.serve_forever()
