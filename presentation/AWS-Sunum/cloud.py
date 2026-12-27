# Appended to the shared server functions by publish.py.
import base64, gzip, hashlib, hmac
from http.cookies import SimpleCookie
from contextlib import contextmanager

TABLE=os.environ['WEB_TABLE']
SITE=os.environ['SITE']
PASSWORD=os.environ['LOGIN_DIGEST']
COOKIE='__Host-se4458'
SESSION_SECONDS=43200
def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def load(key):
    item=client('dynamodb').get_item(TableName=TABLE,Key={'id':{'S':key}},ConsistentRead=True).get('Item')
    if item and int(item['expires']['N'])>time.time():
        return json.loads(item['body']['S'])

def stringify(value):
    return json.dumps(value,default=lambda v:int(v) if isinstance(v,Decimal) else str(v),separators=(',',':'))

def save(key,value,lifetime=3600):
    client('dynamodb').put_item(TableName=TABLE,Item={'id':{'S':key},'expires':{'N':str(int(time.time())+lifetime)},'body':{'S':stringify(value)}})

@contextmanager
def lease(key):
    db=client('dynamodb')
    owner=secrets.token_hex(12)
    try:
        db.put_item(TableName=TABLE,Item={'id':{'S':key},'owner':{'S':owner},'expires':{'N':str(int(time.time())+34)}},
            ConditionExpression='attribute_not_exists(id) OR expires < :now',
            ExpressionAttributeValues={':now':{'N':str(int(time.time()))}})
    except db.exceptions.ConditionalCheckFailedException:
        raise Problem('Başka bir işlem sürüyor. Birkaç saniye sonra tekrar dene.')
    try:yield
    finally:
        db.delete_item(TableName=TABLE,Key={'id':{'S':key}},ConditionExpression='#o = :o',
            ExpressionAttributeNames={'#o':'owner'},ExpressionAttributeValues={':o':{'S':owner}})

def scheduled(op):
    global window,last_status
    with lease('schedule-lock'):
        saved=load('timer') or {}
        window=saved.get('window')
        last_status=saved.get('status','')
        out=resources()
        if window:
            for k in ('end','prior'):
                if window.get(k):window[k]=datetime.fromisoformat(window[k])
            current=timer(out)
            if current['State']!='ENABLED' or not current.get('EndDate') or abs((current['EndDate']-window['end']).total_seconds())>=2:
                window=None
                last_status=''
            elif get_report(out).get('key')!=window['key']:stop_schedule('generated')
            elif datetime.now(timezone.utc)>=window['end']:stop_schedule('timeout')
        if op=='schedule_on':start_schedule(out)
        if op=='schedule_off':stop_schedule()
        save('timer',dict(window=window,status=last_status),86400*30)
        if op!='event':return schedule_info(out)

def dispatch(d):
    global runs
    runs={}
    op=d.get('op')
    if op in ('schedule_on','schedule_off','schedule'):return scheduled(op)
    if op not in ('start','progress','undo_race'):return api(d)
    with lease('job-lock'):
        if op=='undo_race':return api(d)
        token=d.get('requestId')
        if not isinstance(token,str) or not re.fullmatch('[a-f0-9]{32}',token):raise Problem('Geçersiz istek.')
        job=load('job-'+token)
        if job:runs[token]=job
        elif op=='start':
            active=load('active')
            if active and active!=token:
                previous=load('job-'+active)
                if previous and not previous['done']:raise Problem('Önceki AWS çalışması sürüyor.')
            save('active',token,150)
        try:return api(d)
        finally:
            if token in runs:save('job-'+token,runs[token])

def response(value,status=200,html=False,cookie=None):
    headers={'content-type':('text/html' if html else 'application/json')+'; charset=utf-8',
        'cache-control':'private, no-store','x-content-type-options':'nosniff','referrer-policy':'no-referrer',
        'x-frame-options':'DENY','strict-transport-security':'max-age=31536000',
        'content-security-policy':"default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}
    result=dict(statusCode=status,headers=headers,body=value if html else stringify(value))
    if cookie is not None:
        result['cookies']=[f'{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS if cookie else 0}']
    return result

def handle_http(e):
    ctx=e['requestContext']
    headers=e['headers']
    host=os.environ['WEB_HOST']
    if ctx.get('domainName')!=host or headers.get('host')!=host:return response({},403)
    method=ctx['http']['method']
    path=e['rawPath']
    if method=='POST':
        if headers.get('origin')!='https://'+host or headers.get('content-type','').split(';')[0]!='application/json':
            return response({},403)
        raw=e.get('body') or ''
        if e.get('isBase64Encoded') or len(raw)>1600:return response({},400)
        d=json.loads(raw)
        if not isinstance(d,dict):return response({},400)
        if path=='/login':
            password=d.get('password')
            if not isinstance(password,str) or not hmac.compare_digest(digest(password),PASSWORD):return response({},401)
            token=secrets.token_urlsafe(32)
            nonce=secrets.token_hex(24)
            save('session-'+digest(token),dict(nonce=nonce,version=PASSWORD),SESSION_SECONDS)
            return response(dict(nonce=nonce),cookie=token)
    cookies=SimpleCookie()
    for part in e.get('cookies',[]):cookies.load(part)
    token=cookies[COOKIE].value if COOKIE in cookies else ''
    key='session-'+digest(token)
    auth=load(key) if re.fullmatch('[a-zA-Z0-9_-]{43}',token) else None
    if not auth or auth.get('version')!=PASSWORD:
        if method=='GET':return response(LOGIN_HTML,html=True)
        return response(dict(error='Oturum kapandı. Sayfayı yenile.'),401)
    if method=='GET':
        row=client('dynamodb').get_item(TableName=TABLE,Key={'id':{'S':SITE}},ConsistentRead=True)['Item']
        html=gzip.decompress(row['page']['B']).decode()
        boot='const liveNonce='+json.dumps(auth['nonce'])
        if 'entered' in (e.get('queryStringParameters') or {}):
            boot+="\ntry{history.replaceState(null,'','/'+location.hash)}catch{}"
        return response(html.replace('const liveNonce=""',boot),html=True)
    if headers.get('x-demo')!=auth['nonce']:return response({},403)
    if path=='/logout':
        client('dynamodb').delete_item(TableName=TABLE,Key={'id':{'S':key}})
        return response({},cookie='')
    if path=='/api':return response(dispatch(d))
    return response({},404)

def handler(event,context):
    if context.invoked_function_arn.split(':')[4]!=ACCOUNT or os.environ['AWS_REGION']!=REGION:raise RuntimeError('Target mismatch')
    if event.get('source')=='aws.states' and event.get('detail',{}).get('stateMachineArn')==resources()['ReportFlow']:
        if load('timer') and load('timer').get('window'):scheduled('event')
        return {}
    try:return handle_http(event)
    except Problem as exc:return response(dict(error=str(exc)),400)
    except (ValueError,TypeError):return response(dict(error='Geçersiz istek.'),400)
    except ClientError as exc:
        info=exc.response['Error']
        print(exc.operation_name,info['Code'])
        return response(dict(error='AWS · '+info['Code']),503)
    except Exception as exc:
        print(type(exc).__name__)
        return response(dict(error='Sunum isteği tamamlanamadı.'),500)
