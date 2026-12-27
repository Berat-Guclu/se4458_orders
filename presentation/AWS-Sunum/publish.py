"""Publish only the presentation for the verified Frankfurt order stack."""
import os,sys,hashlib,gzip,json,secrets,time,base64,zlib
from pathlib import Path
BASE=Path(__file__).resolve().parent
APP=BASE.parent/'Canli-Sunum'
sys.path.insert(0,str(APP))
import server as s

NAME='se4458-present'
PASSWORD=BASE.parent/'Sunum-Parolasi.txt'
REGION=s.REGION
def check():
    if REGION!='eu-central-1':raise SystemExit('Hesap veya bölge hatalı.')
    s.guard()
    out=s.resources()
    scheduler=s.timer(out)
    if not scheduler['Target']['RoleArn'].startswith('arn:aws:iam::'+s.ACCOUNT+':role/se4458-orders-'):
        raise SystemExit('Zamanlayıcı rolü beklenenden farklı.')
    return out,scheduler

def source():
    code=(APP/'server.py').read_text().split('class Web(')[0]
    code=code[code.index('import os,'):]
    code=code.replace("profile_name='se4458',","")
    code=code[:code.index('def guard():')]+"""def guard():
    if os.environ['AWS_REGION']!=REGION:raise Problem('Region mismatch')

def resources():
    outputs=json.loads(os.environ['TARGETS'])
"""+code[code.index('    for k,s in [('):]
    code=code[:code.index('def watch(w):')]+code[code.index('def start_schedule(out):'):]
    code=code.replace('        threading.Thread(target=watch,args=(w,),daemon=True).start()','')
    code=code.replace("HOST = '127.0.0.1:4468'","")
    code+='\nLOGIN_HTML='+repr((BASE/'login.html').read_text())+'\n'+(BASE/'cloud.py').read_text()
    compile(code,'index.py','exec')
    return code

def webpage():
    html=(APP/'index.html').read_text()
    assert 'const liveNonce=""' in html and 'P300' in html
    html=html.replace("if(!live)location.replace('http://127.0.0.1:4468/index.html'+location.hash)","if(!live)location.reload()")
    html=html.replace("let d=await r.json()", "if(r.status===401){location.reload();throw Error('Oturum kapandı.')}let d=await r.json()")
    html=html.replace('</nav></header>','''<button id="logout" title="Oturumu kapat / Sign out" aria-label="Oturumu kapat / Sign out"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5"/></svg></button></nav></header>''')
    html=html.replace('</style></head>',"""@media(max-width:440px){nav{gap:7px}.brand{font-size:13px;gap:4px}.brand svg{width:22px}#full{display:none}.lang{padding-left:6px}}</style></head>""")
    html=html.replace('else {page=fromHash();render();initLab();resumeCloud()}',"""else {page=fromHash();render();initLab();resumeCloud()}
document.getElementById('logout').onclick=async()=>{
 const r=await fetch('/logout',{method:'POST',headers:{'Content-Type':'application/json','X-Demo':liveNonce},body:'{}'})
 if(r.ok||r.status===401){sessionStorage.removeItem('inflightAWS');location.reload()}
}
addEventListener('pageshow',e=>{if(e.persisted)location.reload()})""")
    return gzip.compress(html.encode(),mtime=0)

def resource(kind,**p):return {'Type':'AWS::'+kind,'Properties':p}
def ref(name):return {'Ref':name}
def att(name,key='Arn'):return {'Fn::GetAtt':[name,key]}
def sub(value):return {'Fn::Sub':value}
def allow(actions,targets,**extra):return dict(Effect='Allow',Action=actions.split(),Resource=targets,**extra)

def template(out,scheduler,site,login):
    code=source()
    region=REGION+':'+s.ACCOUNT+':'
    db='arn:aws:dynamodb:'+region+'table/'+out['Data']
    incoming='arn:aws:s3:::'+out['Incoming']
    reports='arn:aws:s3:::'+out['Reports']
    flows=[out['OrderFlow'],out['ReportFlow']]
    functions=['Validate','Customer','Product','Price','Payment','Commit','Notify','Report','Publish','Seed']
    statements=[
      allow('logs:CreateLogStream logs:PutLogEvents','arn:aws:logs:'+region+'log-group:/aws/lambda/'+NAME+':*'),
      allow('dynamodb:GetItem dynamodb:PutItem dynamodb:DeleteItem',att('Store')),
      allow('dynamodb:GetItem dynamodb:Query dynamodb:Scan',db),
      allow('dynamodb:PutItem',db,Condition={'ForAllValues:StringLike':{'dynamodb:LeadingKeys':['PRODUCT#MON-PRICE-*']}}),
      allow('dynamodb:UpdateItem dynamodb:ConditionCheckItem',db,Condition={'ForAllValues:StringLike':{'dynamodb:LeadingKeys':['PRODUCT#P300','ORDER#RACE-A-*','ORDER#RACE-B-*']}}),
      allow('s3:ListBucket',[incoming,reports],Condition={'StringEquals':{'s3:prefix':['orders/','reports/']}}),
      allow('s3:GetObject',[incoming+'/orders/*',reports+'/reports/*']),
      allow('s3:PutObject',[incoming+'/orders/'+k+'-*.json' for k in ['DEMO','PRICE','RACE-A','RACE-B']]),
      allow('states:DescribeStateMachine states:ListExecutions',flows),
      allow('states:DescribeExecution states:GetExecutionHistory',[v.replace(':stateMachine:',':execution:')+':*' for v in flows]),
      allow('states:StartExecution',out['ReportFlow']),
      allow('lambda:GetFunctionConfiguration',['arn:aws:lambda:'+region+'function:se4458-orders-'+k for k in functions]),
      allow('scheduler:GetSchedule scheduler:UpdateSchedule',scheduler['Arn']),
      allow('iam:PassRole',scheduler['Target']['RoleArn'],Condition={'StringEquals':{'iam:PassedToService':'scheduler.amazonaws.com'}})]
    r={}
    r['Store']=resource('DynamoDB::Table',BillingMode='PAY_PER_REQUEST',AttributeDefinitions=[dict(AttributeName='id',AttributeType='S')],KeySchema=[dict(AttributeName='id',KeyType='HASH')],TimeToLiveSpecification=dict(AttributeName='expires',Enabled=True))
    r['Log']=resource('Logs::LogGroup',LogGroupName='/aws/lambda/'+NAME,RetentionInDays=7)
    r['Role']=resource('IAM::Role',AssumeRolePolicyDocument=dict(Version='2012-10-17',Statement=[dict(Effect='Allow',Principal=dict(Service='lambda.amazonaws.com'),Action='sts:AssumeRole')]),Policies=[dict(PolicyName='Slides',PolicyDocument=dict(Version='2012-10-17',Statement=statements))])
    r['Api']=resource('ApiGatewayV2::Api',Name=NAME,ProtocolType='HTTP')
    env=dict(WEB_HOST=sub('${Api}.execute-api.${AWS::Region}.amazonaws.com'),EXPECTED_ACCOUNT_ID=ref('AWS::AccountId'),WEB_TABLE=ref('Store'),SITE=site,LOGIN_DIGEST=login,TARGETS=json.dumps({k:out[k] for k in ['Incoming','Reports','Data','Timer','OrderFlow','ReportFlow']}))
    r['Web']=resource('Lambda::Function',FunctionName=NAME,Runtime='python3.13',Role=att('Role'),Handler='index.handler',MemorySize=512,Timeout=28,Environment={'Variables':env},Code={'ZipFile':code})
    r['Web']['DependsOn']='Log'
    r['GatewayPermission']=resource('Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=ref('Web'),Principal='apigateway.amazonaws.com',SourceArn=sub('arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Api}/*/*/*'))
    r['Proxy']=resource('ApiGatewayV2::Integration',ApiId=ref('Api'),IntegrationType='AWS_PROXY',IntegrationUri=att('Web'),PayloadFormatVersion='2.0',TimeoutInMillis=29000)
    for key,path in dict(Root='GET /',Index='GET /index.html',Login='POST /login',Logout='POST /logout',Demo='POST /api').items():
        r[key]=resource('ApiGatewayV2::Route',ApiId=ref('Api'),RouteKey=path,Target=sub('integrations/${Proxy}'))
    r['Stage']=resource('ApiGatewayV2::Stage',ApiId=ref('Api'),AutoDeploy=True,StageName='$default',DefaultRouteSettings=dict(ThrottlingRateLimit=6,ThrottlingBurstLimit=14),RouteSettings={'POST /login':dict(ThrottlingRateLimit=1,ThrottlingBurstLimit=4)})
    r['Stage']['DependsOn']=['Login','Logout','Root','Index','Demo']
    r['OnReport']=resource('Events::Rule',EventPattern={'source':['aws.states'],'detail-type':['Step Functions Execution Status Change'],'detail':{'stateMachineArn':[out['ReportFlow']],'status':['SUCCEEDED']}},Targets=[dict(Id='FinishTimer',Arn=att('Web'),RetryPolicy=dict(MaximumRetryAttempts=3,MaximumEventAgeInSeconds=300))])
    r['ReportPermission']=resource('Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=ref('Web'),Principal='events.amazonaws.com',SourceArn=att('OnReport'))
    doc=dict(Resources=r,Outputs={'URL':dict(Value=att('Api','ApiEndpoint')),'Table':dict(Value=ref('Store'))})
    data=json.dumps(doc,ensure_ascii=False,separators=(',',':'))
    if len(data.encode())>51000:
        r['Web']['Properties']['Code']['ZipFile']="import zlib,base64\nexec(zlib.decompress(base64.b64decode("+repr(base64.b64encode(zlib.compress(code.encode(),9)))+")))"
        data=json.dumps(doc,separators=(',',':'))
    print('CloudFormation bytes',len(data.encode()),flush=True)
    return data
def publish():
    out,scheduler=check()
    cf=s.client('cloudformation')
    if not PASSWORD.exists():
        with os.fdopen(os.open(PASSWORD,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as f:f.write(secrets.token_urlsafe(24)+'\n')
    os.chmod(PASSWORD,0o600)
    password=PASSWORD.read_text().strip()
    if len(password)<30:raise SystemExit('Sunum parolası geçersiz.')
    html=webpage()
    site='site-'+hashlib.sha256(html).hexdigest()[:20]
    body=template(out,scheduler,site,hashlib.sha256(password.encode()).hexdigest())
    cf.validate_template(TemplateBody=body)
    def stack():
        try:
            obj=cf.describe_stacks(StackName=NAME)['Stacks'][0]
            assert obj['StackId'].startswith(f'arn:aws:cloudformation:{REGION}:{s.ACCOUNT}:stack/{NAME}/')
            assert {'Key':'Application','Value':'SE4458Presenter'} in obj['Tags']
            return obj
        except s.ClientError as e:
            if 'does not exist' not in str(e):raise
    def outputs(obj):return {x['OutputKey']:x['OutputValue'] for x in obj['Outputs']}
    def upload(obj):
        s.client('dynamodb').put_item(TableName=outputs(obj)['Table'],Item={'id':{'S':site},'page':{'B':html}})
    args=dict(StackName=NAME,TemplateBody=body,Capabilities=['CAPABILITY_IAM'],Tags=[dict(Key='Application',Value='SE4458Presenter')])
    old=stack()
    if old:
        upload(old)
        try:cf.update_stack(**args)
        except s.ClientError as e:
            if 'No updates' not in str(e):raise
    else:cf.create_stack(**args,OnFailure='ROLLBACK')
    last=''
    for _ in range(110):
        time.sleep(3)
        obj=stack()
        stage=obj['StackStatus']
        if last!=stage:
            print(stage,flush=True)
            last=stage
        if stage in ('CREATE_COMPLETE','UPDATE_COMPLETE'):break
        if 'ROLLBACK' in stage or 'FAILED' in stage:
            for e in cf.describe_stack_events(StackName=NAME)['StackEvents']:
                if e['ResourceStatus'].endswith('FAILED'):
                    print(e['LogicalResourceId'],e['ResourceStatusReason'].replace(s.ACCOUNT,'[account]')[:350])
            raise SystemExit('Stack operation failed.')
    else:raise SystemExit('Stack timeout')
    upload(obj)
    url=outputs(obj)['URL']+'/'
    (BASE/'Sunum.webloc').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>URL</key><string>'+url+'</string></dict></plist>\n')
    print(url,flush=True)

if __name__=='__main__':publish()
