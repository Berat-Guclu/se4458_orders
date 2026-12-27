def handler(event, context):
    row = lookup('PRODUCT#' + event['productId'])
    return dict(event, available=row.get('stock', 0) >= event['quantity'],
                unitPriceCents=int(row.get('unitPriceCents', 0)))
