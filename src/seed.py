import urllib.request


def handler(event, context):
    status = 'SUCCESS'
    try:
        if event['RequestType'] == 'Create':
            for row in event['ResourceProperties']['Rows']:
                for column in ('stock', 'unitPriceCents'):
                    if column in row:
                        row[column] = int(row[column])
                if 'eligible' in row:
                    row['eligible'] = str(row['eligible']).lower() == 'true'
                try:
                    db.put_item(TableName=TABLE, Item=encode(row),
                                ConditionExpression='attribute_not_exists(pk)')
                except db.exceptions.ConditionalCheckFailedException:
                    pass
    except Exception as exc:
        status = 'FAILED'
        print(type(exc).__name__)
    response = dict(Status=status, Reason='See seed function logs', PhysicalResourceId=TABLE,
                    **{k: event[k] for k in ('StackId', 'RequestId', 'LogicalResourceId')})
    req = urllib.request.Request(event['ResponseURL'], data=json.dumps(response).encode(),
                                 headers={'Content-Type': ''}, method='PUT')
    urllib.request.urlopen(req, timeout=10).close()
