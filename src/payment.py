class TemporaryPayment(Exception):
    pass


def handler(event, context):
    order = event['order']
    if order['simulate'] == 'TEMPORARY' and event['attempt'] == 0:
        raise TemporaryPayment('Simulated gateway timeout before authorization')
    if order['simulate'] == 'PERMANENT':
        return dict(order, reason='PAYMENT_DECLINED')
    # Only a simulated authorization. The unique CAPTURE row is the charge.
    return dict(order, authorization='AUTH-' + order['orderId'])
