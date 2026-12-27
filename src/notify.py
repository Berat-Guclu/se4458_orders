class NotificationUnavailable(Exception):
    pass


def handler(event, context):
    decision = event['decision']
    if event.get('simulate') == 'NOTIFICATION' and not event.get('defer'):
        raise NotificationUnavailable('Simulated outage')
    state = 'DEFERRED' if event.get('defer') else 'SENT'
    db.update_item(TableName=TABLE, Key=encode(key('ORDER#' + decision['orderId'])),
                   UpdateExpression='SET notification = :n, notificationAt = :t, messageText = :m',
                   ConditionExpression='attribute_exists(pk)',
                   ExpressionAttributeValues=encode({':n': state, ':t': now(),
                       ':m': "Order %s is %s. %s" % (decision['orderId'], decision['status'], decision['reason'])}))
    print(decision['orderId'], state)
    return dict(decision, notification=state)
