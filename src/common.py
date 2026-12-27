import json
import os
from datetime import datetime, timezone
from decimal import Decimal
import boto3
from boto3.dynamodb.types import TypeSerializer

TABLE = os.environ['TABLE']
db = boto3.client('dynamodb')
s3 = boto3.client('s3')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def encode(record):
    serializer = TypeSerializer()
    return {k: serializer.serialize(v) for k, v in record.items()}


def key(pk, sk='META'):
    return {'pk': pk, 'sk': sk}


def lookup(pk, sk='META'):
    from boto3.dynamodb.types import TypeDeserializer
    item = db.get_item(TableName=TABLE, Key=encode(key(pk, sk)), ConsistentRead=True)
    return {k: TypeDeserializer().deserialize(v) for k, v in item.get('Item', {}).items()}


def result(order_id, status, reason=''):
    print(json.dumps(dict(orderId=order_id, status=status, reason=reason)))
    return dict(orderId=order_id, status=status, reason=reason)
