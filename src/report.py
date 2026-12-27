def handler(event, context):
    timestamp = now()
    day = timestamp[:10]
    end = timestamp
    # Historical reports are opt-in. Scheduler always uses the current UTC day.
    if event.get('trigger') == 'historical':
        from datetime import date
        requested = date.fromisoformat(event['day']).isoformat()
        if requested >= day:
            raise ValueError('Expected a completed UTC day')
        day = requested
        end = day + 'T23:59:59.999+00:00'
    query = dict(TableName=TABLE, ConsistentRead=True,
                 FilterExpression='begins_with(pk, :prefix) AND sk = :meta AND begins_with(processedAt, :day) AND processedAt <= :end',
                 ExpressionAttributeValues=encode({':prefix': 'ORDER#', ':meta': 'META',
                                                   ':day': day, ':end': end}),
                 ProjectionExpression='#s, totalCents', ExpressionAttributeNames={'#s': 'status'})
    success = rejected = cents = 0
    while True:
        page = db.scan(**query)
        for item in page['Items']:
            if item['status']['S'] == 'CONFIRMED':
                success += 1
                cents += int(item['totalCents']['N'])
            elif item['status']['S'] == 'REJECTED':
                rejected += 1
        if 'LastEvaluatedKey' not in page:
            break
        query['ExclusiveStartKey'] = page['LastEvaluatedKey']
    return dict(generatedAt=timestamp, periodStart=day + 'T00:00:00Z', periodEnd=end,
                totalProcessed=success+rejected, successful=success, rejected=rejected,
                totalRevenueCents=cents, totalRevenueUSD=format(Decimal(cents)/100, '.2f'))
