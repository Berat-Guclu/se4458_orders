import json
from tools.demo_files import create_demo


def test_demo_carts(tmp_path):
    group = tmp_path / 'example'
    create_demo(group, 'DEMO1')
    orders = [json.loads(f.read_text()) for f in sorted(group.glob('*.json'))]
    assert len(orders) == 6
    assert orders[0] == orders[1]
    assert len({o['orderId'] for o in orders}) == 5
    assert orders[0]['items'] == [{'productId':'P100','quantity':2}, {'productId':'P200','quantity':1}]
    assert orders[2]['customerId'] == 'CUST-102'
    assert [o['simulate'] for o in orders[3:]] == ['TEMPORARY','PERMANENT','NOTIFICATION']
