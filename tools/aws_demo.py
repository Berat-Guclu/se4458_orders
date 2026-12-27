"""Run from a terminal with an authenticated AWS CLI v2 profile. No saved secrets."""
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STACK = os.getenv('STACK', 'se4458-orders')
CLI = os.getenv('AWS_CLI', 'aws')
REGION = os.getenv('AWS_REGION','eu-central-1')


def aws(*args, raw=False):
    cmd = [CLI,'--region',REGION,'--no-cli-pager','--output','json',*args]
    output = subprocess.check_output(cmd,text=True)
    if raw:
        return output.strip()
    return json.loads(output) if output.strip() else {}


def check_account():
    """Stop before a deployment or test if the selected profile is unexpected."""
    expected = os.environ.get('EXPECTED_ACCOUNT_ID')
    if expected is None:
        return
    if not (expected.isascii() and expected.isdecimal() and len(expected) == 12):
        sys.exit('EXPECTED_ACCOUNT_ID must contain 12 digits.')
    if aws('sts', 'get-caller-identity')['Account'] != expected:
        sys.exit('AWS account mismatch. No project changes made.')


def deploy():
    subprocess.run([sys.executable,str(ROOT/'build.py')],check=True)
    for workflow, functions in [('order',['Validate','Customer','Product','Price','Payment','Commit','Notify']),
                                ('report',['Report','Publish'])]:
        definition = (ROOT/f'workflows/{workflow}.json').read_text()
        for fn in functions:
            definition = definition.replace('${'+fn+'Arn}',f'arn:aws:lambda:{REGION}:123456789012:function:{fn}')
        check = aws('stepfunctions','validate-state-machine-definition','--definition',definition)
        if check['result'] != 'OK':
            raise RuntimeError(check['diagnostics'])
    role = os.getenv('LAB_ROLE_ARN')
    options = ['ExistingRoleArn='+role] if role else []
    print(aws('cloudformation','deploy','--stack-name',STACK,'--template-file',str(ROOT/'template.json'),
              '--capabilities','CAPABILITY_IAM','--parameter-overrides','ScheduleState=DISABLED',*options,
              '--no-fail-on-empty-changeset',raw=True))
    print(outputs())


def outputs():
    stack=aws('cloudformation','describe-stacks','--stack-name',STACK)['Stacks'][0]
    return {p['OutputKey']:p['OutputValue'] for p in stack['Outputs']}


def schedule(out, enabled):
    # Preserve the target, expression and role managed by CloudFormation.
    current=aws('scheduler','get-schedule','--name',out['Timer'])
    state='ENABLED' if enabled else 'DISABLED'
    aws('scheduler','update-schedule','--name',out['Timer'],'--state',state,
        '--flexible-time-window',json.dumps(current['FlexibleTimeWindow']),
        '--schedule-expression',current['ScheduleExpression'],'--target',json.dumps(current['Target']))
    print('Scheduler',state,flush=True)


def wait_for(check, seconds=420):
    deadline=time.monotonic()+seconds
    while True:
        value=check()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError('Check EventBridge, Step Functions execution history and CloudWatch')
        time.sleep(5)


def test_cloud(out):
    # Use only a dedicated stack with the original fixture inventory.
    def key(pk,sk='META'):
        return json.dumps({'pk':{'S':pk},'sk':{'S':sk}})

    def read(pk,sk='META'):
        return aws('dynamodb','get-item','--table-name',out['Data'],'--key',key(pk,sk),
                   '--consistent-read').get('Item',{})

    def stock(pid):
        return int(read('PRODUCT#'+pid)['stock']['N'])

    def change_price(old,new):
        aws('dynamodb','update-item','--table-name',out['Data'],'--key',key('PRODUCT#P100'),
            '--update-expression','SET unitPriceCents = :new','--condition-expression','unitPriceCents = :old',
            '--expression-attribute-values',json.dumps({':new':{'N':str(new)},':old':{'N':str(old)}}))

    def executions(flow):
        return aws('stepfunctions','list-executions','--state-machine-arn',out[flow],
                   '--max-results','30','--no-paginate')['executions']

    def history(execution):
        return aws('stepfunctions','get-execution-history','--execution-arn',execution,
                   '--no-include-execution-data')['events']

    if stock('P100')!=100 or stock('P200')!=100 or read('ORDER#ORD-1001'):
        raise RuntimeError('Use a fresh, isolated stack. Existing orders must be preserved.')
    seen={row['executionArn'] for row in executions('OrderFlow')}
    results=[]
    for n in range(1,11):
        file=next((ROOT/'samples').glob(f'T{n:02}-*.json'))
        oid=json.loads(file.read_text())['orderId']
        pk='ORDER#'+oid
        k='orders/'+uuid.uuid4().hex+'-'+file.name
        before=stock('P100')
        def finished():
            for execution in executions('OrderFlow'):
                arn=execution['executionArn']
                if arn in seen or execution['status']=='RUNNING':
                    continue
                desc=aws('stepfunctions','describe-execution','--execution-arn',arn)
                seen.add(arn)
                if json.loads(desc['input'])['detail']['object']['key']==k:
                    return desc
        print('Uploading',file.name,flush=True)
        aws('s3api','put-object','--bucket',out['Incoming'],'--key',k,'--body',str(file))
        # Event delivery may still be propagating right after stack creation.
        if n==1:
            try:
                execution=wait_for(finished,60)
            except TimeoutError:
                print('Waiting for S3 EventBridge activation before resubmitting T01',flush=True)
                time.sleep(260)
                if not (execution:=finished()):
                    aws('s3api','put-object','--bucket',out['Incoming'],'--key',k,'--body',str(file))
                    execution=wait_for(finished,120)
        else:
            execution=wait_for(finished,120)
        row=read(pk)
        rejected=n in [2,3,4,7]
        expected='REJECTED' if rejected else 'CONFIRMED'
        assert row['status']['S']==expected,execution['status']
        assert execution['status']==('FAILED' if rejected else 'SUCCEEDED')
        if rejected:
            assert execution['error']=='OrderRejected'
            assert row['reason']['S']=={2:'INVALID_ORDER',3:'INSUFFICIENT_STOCK',4:'CUSTOMER_INELIGIBLE',7:'PAYMENT_DECLINED'}[n]
        assert bool(read(pk,'CAPTURE')) != rejected
        assert before-stock('P100')==(0 if rejected or n==8 else 2 if n in [5,9] else 1)
        if n==5:
            assert stock('P200')==99 and row['totalCents']['N']=='55500'
        if n==6:
            assert sum(e.get('stateEnteredEventDetails',{}).get('name')=='Authorize payment'
                       for e in history(execution['executionArn'])) >= 1
            assert any(e['type']=='LambdaFunctionFailed' for e in history(execution['executionArn']))
        if n==8:
            assert json.loads(execution['output'])['status']=='DUPLICATE'
        if n==10:
            change_price(25000,30000)
            try:
                assert read('PRODUCT#P100')['unitPriceCents']['N']=='30000'
                assert read(pk)['totalCents']['N']==read(pk,'ITEM#P100')['unitPriceCents']['N']=='25000'
            finally:
                change_price(30000,25000)
        results.append(f"T{n:02} {file.name} | {'DUPLICATE' if n==8 else expected} | P100={stock('P100')}")
        print(results[-1],flush=True)
    previous={e['executionArn'] for e in executions('ReportFlow')}
    def scheduled():
        for e in executions('ReportFlow'):
            if e['executionArn'] not in previous and e['status']=='SUCCEEDED':
                desc=aws('stepfunctions','describe-execution','--execution-arn',e['executionArn'])
                if json.loads(desc['input']).get('trigger')=='scheduler':
                    return json.loads(desc['output'])
    try:
        schedule(out,True)
        report=wait_for(scheduled,480)
        aws('s3api','head-object','--bucket',out['Reports'],'--key',report['key'])
        assert [report[k] for k in ['totalProcessed','successful','rejected','totalRevenueUSD']]==[9,5,4,'1805.00']
        results.append('T11 Scheduler | '+json.dumps(report))
    finally:
        schedule(out,False)
    path=ROOT/'docs/aws-results.txt'
    path.write_text(datetime.now(timezone.utc).isoformat()+'\n'+'\n'.join(results)+'\n')
    print(path.read_text())


if __name__=='__main__':
    command=sys.argv[1:] or ['help']
    if len(command) == 1 and command[0] in ('deploy','test','on','off','info'):
        check_account()
    if command==['deploy']:
        deploy()
    elif command==['test']:
        test_cloud(outputs())
    elif command in (['on'],['off']):
        schedule(outputs(),command==['on'])
    elif command==['info']:
        print(outputs())
    else:
        sys.exit('usage: python3 tools/aws_demo.py deploy|info|test|on|off')
