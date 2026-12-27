# Test record

The local run used Python 3.12, pytest and Moto S3/DynamoDB. The test runner loads the exact Lambda sources embedded by the template builder and follows the ASL state transitions. Branches run serially, waits are skipped and business Fail states are inspected as rejection results. The local run does not contact AWS.

| Case | Input in samples/ or action | Expected | Observed locally |
|---|---|---|---|
| T01 | T01-valid.json | Persist confirmation | CONFIRMED, $250 |
| T02 | T02-invalid.json, zero units | Reject before authorization | INVALID_ORDER, no capture |
| T03 | T03-stock.json, 999 units | Reject without decrement | INSUFFICIENT_STOCK, P100 remained 100 |
| T04 | T04-blocked.json, CUST-102 | Reject blocked customer | CUSTOMER_INELIGIBLE, no capture |
| T05 | T05-multiple.json, two P100 and one P200 | Two lookups, 10% discount and express fee | $600 − $60 + $15 = $555, stock 98 and 99 in isolation |
| T06 | T06-retry.json | Retry a temporary failure | Two authorization attempts, one commit |
| T07 | T07-declined.json | No retry for a decline | PAYMENT_DECLINED, one authorization, zero captures |
| T08 | T08-duplicate.json after T01 | Ignore repeated orderId | DUPLICATE, P100 remained 99, one $250 capture |
| T09 | T09-inventory.json, two units | Decrement by two, no discount at $500 | P100 fell from 100 to 98 in isolation, zero discount |
| T10 | T10-history.json, then change P100 to $300 | Preserve checkout price | Order total and item price stayed $250 |
| T11 | Scheduler target, empty table then T01–T10 | Automatic JSON report in S3 | Local configuration and report logic passed. Zero on empty day, then 9 processed, 5 confirmed, 4 rejected, $1,805.00. See AWS evidence below. |

Additional checks covered a versioned S3 read, a missing order ID, two stale decisions for the last P300 unit, a repeated commit and a notification outage. The outage produced three notification attempts, one authorization and a confirmed order with DEFERRED notification.

## Reproduction

Run `python -m pytest -q` from the project root after installing requirements-dev.txt. Result from this build is **21 passed** (14 order and reporting checks, 6 account guard checks and 1 demo file check). cfn-lint checked the generated CloudFormation template for eu-central-1. asl-validator 4.0.0 accepted both ASL files with ARN checking disabled because CloudFormation substitutes the function ARNs on deployment.

## AWS evidence

AWS CloudFormation accepted the template in eu-central-1 and reported CAPABILITY_IAM. ValidateStateMachineDefinition returned OK with no diagnostics for each workflow after substitution of example Lambda ARNs.

CloudFormation reached CREATE_COMPLETE for se4458-orders. CloudWatch logs for Commit recorded ORD-1001 as CONFIRMED and ORD-1002 as REJECTED with INVALID_ORDER. The Payment log recorded TemporaryPayment before authorization. The Step Functions history check found a failed Lambda attempt in the T06 execution and the final decision was CONFIRMED. T08 returned DUPLICATE with the P100 quantity unchanged at 96.

All 11 scenarios passed in the Frankfurt deployment. See the [CloudShell results](aws-results.txt) and the [report content](s3-report.json). T01–T10 used S3 uploads. T11 was started by the enabled EventBridge schedule. The report workflow wrote its S3 JSON object at 09:54:27 UTC on 27 December 2026. A separate S3 read confirmed the totals and GetSchedule returned DISABLED after the run. The local copies of the two outputs were transcribed from CloudShell, omitting account identifiers.

### Persisted data after T01–T10

A consistent read found 9 order headers with notification status SENT, 6 receipt lines and 5 simulated captures. The successful totals were $250, $555, $250, $500 and $250. Their sum is $1,805. The four rejected orders had zero amounts and no capture. P100 finished at 93 units and its price was restored to $250 after T10. P200 finished at 99 units. P300 remained at one unit. The six demonstration files are separate inputs and are excluded from these counts.

### Running the suite again

On a fresh stack, `python3 tools/aws_demo.py test` uses actual S3 uploads and waits for Scheduler to initiate ReportFlow. It saves docs/aws-results.txt only when all checks have passed. Check the AWS console for execution history, timestamps, error causes, item snapshots and S3 report contents before recording the demo. Do not submit a local run as evidence of automatic cloud execution.
