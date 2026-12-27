def handler(event, context):
    customer = lookup('CUSTOMER#' + event['customerId'])
    return {'eligible': customer.get('eligible') is True}
