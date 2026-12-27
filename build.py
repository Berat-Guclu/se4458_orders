"""Build one self-contained CloudFormation template with inline Lambda sources."""
import json
from pathlib import Path

ROOT = Path(__file__).parent
resources = {}
outputs = {}


def ref(id):
    return {'Ref': id}


def arn(id):
    return {'Fn::GetAtt': [id, 'Arn']}


def sub(s):
    return {'Fn::Sub': s}


def resource(id, kind, **props):
    resources[id] = dict(Type='AWS::' + kind, Properties=props)


def allow(actions, targets):
    return dict(Effect='Allow', Action=actions, Resource=targets)


def role(name, service, statements):
    resource(name, 'IAM::Role',
             AssumeRolePolicyDocument=dict(Version='2012-10-17', Statement=[dict(
                 Effect='Allow', Principal={'Service': service+'.amazonaws.com'}, Action='sts:AssumeRole')]),
             Policies=[dict(PolicyName='Coursework', PolicyDocument=dict(
                 Version='2012-10-17', Statement=statements))])
    resources[name]['Condition'] = 'CreateRoles'
    return {'Fn::If': ['CreateRoles', arn(name), ref('ExistingRoleArn')]}


for bucket in ('Incoming', 'Reports'):
    resource(bucket, 'S3::Bucket', PublicAccessBlockConfiguration=dict(
        BlockPublicAcls=True, BlockPublicPolicy=True, IgnorePublicAcls=True, RestrictPublicBuckets=True),
        BucketEncryption={'ServerSideEncryptionConfiguration': [
            {'ServerSideEncryptionByDefault': {'SSEAlgorithm': 'AES256'}}]})
    outputs[bucket] = dict(Value=ref(bucket))
resources['Incoming']['Properties'].update(
    NotificationConfiguration={'EventBridgeConfiguration': {'EventBridgeEnabled': True}},
    VersioningConfiguration={'Status': 'Enabled'})
resource('Data', 'DynamoDB::Table', BillingMode='PAY_PER_REQUEST',
         AttributeDefinitions=[dict(AttributeName=k, AttributeType='S') for k in ('pk','sk')],
         KeySchema=[dict(AttributeName='pk', KeyType='HASH'), dict(AttributeName='sk', KeyType='RANGE')])
outputs['Data'] = dict(Value=ref('Data'))
log = allow(['logs:CreateLogStream','logs:PutLogEvents'],
            sub('arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/${AWS::StackName}-*:*'))
read = allow('dynamodb:GetItem', arn('Data'))
functions = {
    'Validate': [read,allow(['s3:GetObject','s3:GetObjectVersion'],sub('${Incoming.Arn}/orders/*'))],
    'Customer': [read], 'Product': [read], 'Price': [], 'Payment': [],
    'Commit': [read,allow(['dynamodb:PutItem','dynamodb:UpdateItem','dynamodb:ConditionCheckItem'],arn('Data'))],
    'Notify': [allow('dynamodb:UpdateItem',arn('Data'))],
    'Report': [allow('dynamodb:Scan',arn('Data'))],
    'Publish': [allow('s3:PutObject',sub('${Reports.Arn}/reports/*'))],
    'Seed': [allow('dynamodb:PutItem',arn('Data'))]}
for fn, permissions in functions.items():
    name = '${AWS::StackName}-'+fn
    resource(fn+'Logs','Logs::LogGroup',LogGroupName=sub('/aws/lambda/'+name),RetentionInDays=7)
    code = (ROOT/'src'/f'{fn.lower()}.py').read_text()
    if permissions:
        code = (ROOT/'src/common.py').read_text()+'\n\n'+code
    resource(fn, 'Lambda::Function', Runtime='python3.12', Handler='index.handler',
             FunctionName=sub(name), Timeout=120 if fn=='Report' else 30, MemorySize=256,
             Role=role(fn+'Role','lambda',[log]+permissions),
             Environment=dict(Variables={'TABLE':ref('Data'),'INPUT_BUCKET':ref('Incoming'),
                                         'REPORT_BUCKET':ref('Reports')}),
             Code={'ZipFile':code})
    resources[fn]['DependsOn'] = fn+'Logs'
resources['Catalog'] = dict(Type='Custom::Seed',Properties=dict(
    ServiceToken=arn('Seed'), ServiceTimeout='120', Rows=[
        {k: str(v) for k,v in row.items()} for row in json.loads((ROOT/'samples/catalog.json').read_text())]))
for wf,names in [('Order',list(functions)[:7]),('Report',['Report','Publish'])]:
    definition = (ROOT/'workflows'/f'{wf.lower()}.json').read_text()
    compact = json.dumps(json.loads(definition),separators=(',',':'))
    resource(wf+'Flow','StepFunctions::StateMachine', StateMachineName=sub('${AWS::StackName}-'+wf),
             StateMachineType='STANDARD', DefinitionString=compact,
             DefinitionSubstitutions={fn+'Arn':arn(fn) for fn in names},
             RoleArn=role(wf+'RoleSF','states',[allow('lambda:InvokeFunction',[arn(fn) for fn in names])]))
    outputs[wf+'Flow'] = dict(Value=ref(wf+'Flow'))
resource('UploadRule','Events::Rule',State='ENABLED', EventPattern={
    'source':['aws.s3'],'detail-type':['Object Created'],
    'detail':{'bucket':{'name':[ref('Incoming')]},'object':{'key':[{'wildcard':'orders/*.json'}]}}},
    Targets=[dict(Id='StartOrder',Arn=ref('OrderFlow'),RoleArn=role('UploadRole','events',[
        allow('states:StartExecution',ref('OrderFlow'))]))])
resource('Timer','Scheduler::Schedule',FlexibleTimeWindow={'Mode':'OFF'},State=ref('ScheduleState'),
         ScheduleExpression='rate(5 minutes)',Target=dict(Arn=ref('ReportFlow'),Input='{"trigger":"scheduler"}',
         RoleArn=role('TimerRole','scheduler',[allow('states:StartExecution',ref('ReportFlow'))])))
outputs['Timer'] = dict(Value=ref('Timer'))
template = dict(AWSTemplateFormatVersion='2010-09-09', Description='SE 4458 serverless order processing',
    Parameters=dict(ScheduleState=dict(Type='String',Default='DISABLED',AllowedValues=['ENABLED','DISABLED']),
        ExistingRoleArn=dict(Type='String',Default='',Description='Optional preconfigured lab role for all services')),
    Conditions=dict(CreateRoles={'Fn::Equals':[ref('ExistingRoleArn'),'']}),
    Resources=resources,Outputs=outputs)
if __name__ == '__main__':
    data = json.dumps(template,separators=(',',':'))+'\n'
    assert len(data.encode()) <= 51200, 'Direct CloudFormation request size exceeded'
    (ROOT/'template.json').write_text(data)
    print('template.json',len(data.encode()),'bytes')
