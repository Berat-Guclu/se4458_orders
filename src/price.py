def handler(event, context):
    customer, lines = event.pop('checks')
    if not customer['eligible']:
        return dict(event, reason='CUSTOMER_INELIGIBLE')
    if not all(i['available'] for i in lines):
        return dict(event, reason='INSUFFICIENT_STOCK')
    subtotal = sum(i['unitPriceCents'] * i['quantity'] for i in lines)
    discount = (subtotal + 5) // 10 if subtotal > 50000 else 0
    fee = 1500 if event['deliveryType'] == 'EXPRESS' else 0
    return dict(event, items=lines, subtotalCents=subtotal, discountCents=discount,
                deliveryCents=fee, totalCents=subtotal - discount + fee)
