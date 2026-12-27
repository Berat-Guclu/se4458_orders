"""Make fresh IDs for a live presentation without touching any cloud resources."""
import json
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def create_demo(directory, run):
    directory.mkdir(parents=True, exist_ok=False)
    cases = [
        ('01-cart', 'T05-multiple', 'CART'),
        ('02-duplicate', 'T05-multiple', 'CART'),
        ('03-blocked', 'T04-blocked', 'BLOCKED'),
        ('04-retry', 'T06-retry', 'RETRY'),
        ('05-declined', 'T07-declined', 'DECLINED'),
        ('06-notification', 'extra-deferred', 'NOTICE'),
    ]
    for name, source, suffix in cases:
        order = json.loads((ROOT / 'samples' / (source + '.json')).read_text())
        order['orderId'] = f'DEMO-{run}-{suffix}'
        (directory / (name + '.json')).write_text(json.dumps(order, indent=2) + '\n')


if __name__ == '__main__':
    run = uuid4().hex[:8].upper()
    destination = ROOT / 'demo-files' / run
    create_demo(destination, run)
    print(destination)
