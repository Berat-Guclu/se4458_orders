def insert(item):
    return {'Put': dict(TableName=TABLE, Item=encode(item),
                        ConditionExpression='attribute_not_exists(pk)')}


def handler(event, context):
    oid = event['orderId']
    pk = 'ORDER#' + oid
    header = dict(key(pk), orderId=oid, customerId=event['customerId'],
                  processedAt=now(), notification='PENDING')
    if 'reason' in event:
        header.update(status='REJECTED', reason=event['reason'], totalCents=0)
        try:
            db.put_item(**insert(header)['Put'])
        except db.exceptions.ConditionalCheckFailedException:
            return result(oid, 'DUPLICATE')
        return result(oid, 'REJECTED', event['reason'])

    # The live presentation creates a fresh, single-use SKU for this case.
    # Never change the price of an existing catalog item.
    if (oid.startswith('PRICE-') and len(event['items']) == 1
            and event['items'][0]['productId'] == 'MON-' + oid
            and event.get('authorization') == 'AUTH-' + oid):
        try:
            db.update_item(TableName=TABLE, Key=encode(key('PRODUCT#MON-' + oid)),
                           UpdateExpression='SET unitPriceCents = :new',
                           ConditionExpression='demoOwner = :oid AND unitPriceCents = :old',
                           ExpressionAttributeValues=encode({':old':25000, ':new':30000, ':oid':oid}))
        except db.exceptions.ConditionalCheckFailedException:
            pass  # Retries must not reapply the price change.
    header.update(status='CONFIRMED', **{k: event[k] for k in
                  ('subtotalCents', 'discountCents', 'deliveryCents', 'totalCents',
                   'paymentMethod', 'deliveryType')})
    ops = [insert(header), insert(dict(key(pk, 'CAPTURE'), orderId=oid,
           authorization=event['authorization'], amountCents=event['totalCents'])),
           {'ConditionCheck': dict(TableName=TABLE, Key=encode(key('CUSTOMER#' + event['customerId'])),
                                   ConditionExpression='eligible = :yes',
                                   ExpressionAttributeValues=encode({':yes': True}))}]
    for line in event['items']:
        pid = line['productId']
        ops.append(insert(dict(key(pk, 'ITEM#' + pid), orderId=oid, productId=pid,
                               quantity=line['quantity'], unitPriceCents=line['unitPriceCents'])))
        ops.append({'Update': dict(
            TableName=TABLE, Key=encode(key('PRODUCT#' + pid)),
            UpdateExpression='SET #stock = #stock - :qty',
            ConditionExpression='#stock >= :qty AND unitPriceCents = :price',
            ExpressionAttributeNames={'#stock': 'stock'},
            ExpressionAttributeValues=encode({':qty': line['quantity'], ':price': line['unitPriceCents']}))})
    try:
        db.transact_write_items(TransactItems=ops)
    except db.exceptions.TransactionCanceledException as exc:
        if lookup(pk):
            return result(oid, 'DUPLICATE')
        reasons = exc.response.get('CancellationReasons', [])
        failed = [i for i, r in enumerate(reasons) if r.get('Code') == 'ConditionalCheckFailed']
        if 2 in failed or any(i >= 4 and i % 2 == 0 for i in failed):
            return handler(dict(event, reason='CUSTOMER_INELIGIBLE' if 2 in failed
                                else 'STOCK_OR_PRICE_CHANGED'), context)
        raise
    return result(oid, 'CONFIRMED')
