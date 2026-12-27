# Interactive AWS presentation

[Open the live presentation](https://xatg8nyd1i.execute-api.eu-central-1.amazonaws.com/) · [Architecture](https://xatg8nyd1i.execute-api.eu-central-1.amazonaws.com/#1) · [Reports](https://xatg8nyd1i.execute-api.eu-central-1.amazonaws.com/#10) · [Last unit race](https://xatg8nyd1i.execute-api.eu-central-1.amazonaws.com/#12)

The slides offer Turkish and English text. Access to the hosted demo requires a separate presenter password. This repository contains the application source and deployment configuration. All coursework evidence is available in the [test record](../docs/tests.md) and [AWS results](../docs/aws-results.txt) without a password.

## Source files

- [index.html](Canli-Sunum/index.html) contains the self-contained, twelve-slide user interface, including styles, JavaScript and font licenses.
- [server.py](Canli-Sunum/server.py) implements the predefined AWS operations and a loopback-only HTTP server. The presentation reads the same DynamoDB table, S3 buckets and Step Functions executions as the order project.
- [cloud.py](AWS-Sunum/cloud.py) contains the hosted Lambda handler, session checks and persistent job state. [login.html](AWS-Sunum/login.html) provides the sign-in page.
- [publish.py](AWS-Sunum/publish.py) builds the presentation stack, including HTTP API routes, the Lambda function, a separate DynamoDB table and a report completion rule. Publishing combines the shared order demo functions with the cloud handler.

## Optional deployment in a dedicated AWS account

Deploy the [order stack](../README.md#deployment-and-configuration) first under the name `se4458-orders` in Frankfurt. The presentation uses the AWS CLI profile `se4458`. Configure that profile for the intended sandbox and verify its account ID in the AWS console. The publisher checks the authenticated account against the full ID supplied at runtime.

From the repository root, use Python 3.12 and AWS CLI v2.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r presentation/Canli-Sunum/requirements.txt
aws login --profile se4458 --region eu-central-1
aws sts get-caller-identity --profile se4458
printf 'Expected sandbox account ID > '
read -r EXPECTED_ACCOUNT_ID
export EXPECTED_ACCOUNT_ID
```

For the loopback interface run `python presentation/Canli-Sunum/server.py` and open [the local page](http://127.0.0.1:4468/). All actions still use actual AWS resources. Keep the server on the loopback interface.

For the HTTPS site run `python presentation/AWS-Sunum/publish.py`. This creates or updates the separate `se4458-present` stack and prints its URL. The publisher generates a private password file in the presentation directory. It is ignored by Git. Never include that file in a submission or screen recording. Access lasts up to 12 hours per session. Sign out using the top right button.

Requests can incur AWS charges. The order demos change inventory and create S3 and DynamoDB records. Payments and messages are simulated. The race demo uses P300. Undo the pair before the next run. Check that scheduling is disabled after a demonstration. To retire the site, remove the presentation stack before decommissioning the order stack.
