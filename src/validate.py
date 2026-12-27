import hashlib
import re


def valid_id(v):
    return isinstance(v, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,64}', v))


def valid_order(o):
    lines = o.get('items')
    return (valid_id(o.get('orderId')) and valid_id(o.get('customerId'))
            and o.get('paymentMethod') in ('CREDIT_CARD', 'DEBIT_CARD')
            and o.get('deliveryType') in ('STANDARD', 'EXPRESS')
            and o.get('simulate') in (None, 'TEMPORARY', 'PERMANENT', 'NOTIFICATION')
            and isinstance(lines, list) and 1 <= len(lines) <= 20
            and all(isinstance(i, dict) and valid_id(i.get('productId'))
                    and type(i.get('quantity')) is int and 1 <= i['quantity'] <= 1000
                    for i in lines)
            and len({i['productId'] for i in lines}) == len(lines))


def handler(event, context):
    detail = event['detail']
    obj = detail['object']
    if detail['bucket']['name'] != os.environ['INPUT_BUCKET']:
        raise ValueError('Unexpected bucket')
    args = dict(Bucket=os.environ['INPUT_BUCKET'], Key=obj['key'])
    if obj.get('version-id'):
        args['VersionId'] = obj['version-id']
    data = s3.get_object(**args)['Body'].read(32769)
    try:
        order = json.loads(data) if len(data) <= 32768 else {}
    except (ValueError, RecursionError):
        order = {}
    if not isinstance(order, dict):
        order = {}
    oid = order.get('orderId')
    if not valid_id(oid):
        oid = 'INVALID#' + hashlib.sha256(json.dumps(args, sort_keys=True).encode() + data).hexdigest()
    if lookup('ORDER#' + oid):
        return result(oid, 'DUPLICATE')
    if not valid_order(order):
        cid = order.get('customerId')
        return dict(result(oid, 'INVALID', 'INVALID_ORDER'),
                    customerId=cid if valid_id(cid) else 'UNKNOWN')
    return dict(orderId=oid, customerId=order['customerId'], status='VALID',
                deliveryType=order['deliveryType'], paymentMethod=order['paymentMethod'],
                simulate=order.get('simulate'),
                items=[dict(productId=i['productId'], quantity=i['quantity']) for i in order['items']])
