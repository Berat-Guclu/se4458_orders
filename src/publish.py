def handler(event, context):
    filename = 'reports/' + event['generatedAt'][:10] + '/' + event['generatedAt'].replace(':', '-') + '.json'
    s3.put_object(Bucket=os.environ['REPORT_BUCKET'], Key=filename,
                  Body=json.dumps(event, indent=2).encode(), ContentType='application/json')
    print(filename, event)
    return dict(event, key=filename)
