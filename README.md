# SE 4458 · Serverless order processing

**[Open the live AWS demo](https://xatg8nyd1i.execute-api.eu-central-1.amazonaws.com/)** · Frankfurt · Presentation password required

An S3 upload starts a Standard Step Functions execution. The workflow validates a cart, checks customer eligibility and inventory, prices the items, simulates a payment and records the decision in DynamoDB. A separate scheduled workflow writes a UTC day-to-date revenue report to a private S3 bucket. All amounts are in US dollars, stored as integer cents.

[Test record](docs/tests.md) · [Live AWS results](docs/aws-results.txt) · [S3 report](docs/s3-report.json) · [Türkçe anlatım ve demo planı](docs/demo-tr.md) · [Order ASL](workflows/order.json) · [Report ASL](workflows/report.json)

The Frankfurt run passed T01–T11. Ten S3 uploads yielded five confirmations, four rejections and one duplicate. The automatic report counted nine unique orders and $1,805.00 in simulated revenue. The schedule was disabled after verification.

## Repository guide

| Component | Source and configuration |
|---|---|
| Lambda functions | [Python handlers](src/) and [shared database helpers](src/common.py) |
| Order and reporting workflows | [Order ASL](workflows/order.json) and [Report ASL](workflows/report.json) |
| EventBridge and Scheduler | [UploadRule and Timer](build.py#L88-L95) in the [CloudFormation template](template.json) |
| DynamoDB | [Data model](#database-design-and-selection), [initialization function](src/seed.py) and [catalog](samples/catalog.json) |
| Verification | [Sample orders](samples/), [test code](tests/), [expected and observed results](docs/tests.md) |
| Presentation | [Web interface, hosted Lambda and deployment instructions](presentation/) |

## System architecture

```mermaid
flowchart TD
  A["S3 · orders/*.json"] -->|Object Created| B["EventBridge rule"]
  B --> C["Standard · Order"]
  C --> V["Validate · read exact S3 version"]
  V -->|Existing ID| D["Duplicate ignored"]
  V -->|Valid| P{"Parallel"}
  P --> E["Customer · eligibility"]
  P --> F["Map · Product per item"]
  E --> G["Price · discount and delivery"]
  F --> G
  G -->|Available and eligible| H["Payment · authorize with retry"]
  H --> I["Commit · atomic decision"]
  G -->|Unavailable or blocked| I
  V -->|Invalid| I
  I -->|New decision| J["Notify · retry or defer"]
  I -->|Duplicate| D
  I --> K[("DynamoDB · orders, stock, captures")]
  E -. read .-> K
  F -. read .-> K
  J --> K
  L["EventBridge Scheduler · 5 min"] --> M["Standard · Report"]
  M --> N["Report · scan UTC day"]
  N -. read .-> K
  N --> O["Publish · JSON"]
  O --> Q["S3 · reports/YYYY-MM-DD/"]
```

The ten Lambda deployments have separate handlers and roles by default. Seven implement the order path, two handle reporting and Seed initializes the database on stack creation. [build.py](build.py) packages the common DynamoDB helpers and individual handlers as inline Python 3.12 code. It embeds both ASL files, the EventBridge rule, schedule, log groups, IAM grants, S3 buckets, table and seed data into [template.json](template.json). Edit the sources and rebuild before using the console. The template is generated, so manual edits will be lost.

## Workflow descriptions

**Order processing.** An S3 object creation event for `orders/*.json` starts the workflow. Validate reads the uploaded version and checks for a previous decision. A Choice state stops duplicates. A Parallel state checks customer eligibility alongside a Map over the cart. Price combines the results. Payment retries temporary failures. Commit saves either a rejection or an atomic confirmation with its stock changes and simulated capture. Notify attempts delivery and records a deferred notification if retries run out.

**Scheduled reporting.** When enabled, EventBridge Scheduler starts the second workflow every five minutes. Report reads confirmed and rejected orders since UTC midnight and sums only confirmed revenue. Publish writes a timestamped JSON object to a separate S3 bucket, even when the count is zero. This keeps report files out of the order trigger.

## Live presentation cases

The web presentation submits real S3 files to the Frankfurt stack. The payment provider is simulated. For a pre-capture price conflict the server creates a one-use monitor keyed to the order. Commit conditionally changes only that owned demo SKU and then applies the normal transaction checks. Each concurrent pair uses the existing P300 mouse with one unit in stock. Undo the current pair before starting the next one. A separate compensating DynamoDB transaction can reverse this pair, preserving both records as REVERSED with the original values, restoring one unit and voiding the simulated capture. Subsequent reports exclude both records. Existing S3 snapshots remain unchanged.

Report accepts a historical trigger with a completed UTC day in the day field. The presentation uses it for a day without orders. Manual and scheduled reports retain their UTC day-to-date behavior. The report records periodStart, periodEnd and generatedAt.

## Deployment and configuration

Use a dedicated AWS sandbox. Provisioning and running services can incur charges. The commands below use Python 3.12 and authenticated AWS CLI v2. Local tests require no AWS account. Use short stack names (up to 50 characters) to keep Lambda names within limits. The example region is eu-central-1.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python build.py
python -m pytest -q
cfn-lint -r eu-central-1 -t template.json
```

To deploy with your own authorized CLI session, select the desired profile and region. In an already authenticated CloudShell session omit the login step and use python3. The cloud helper needs only the standard library and the AWS CLI. It validates the ASL definitions with Step Functions before submitting CloudFormation.

```sh
export AWS_REGION=eu-central-1
export STACK=se4458-orders
aws login
aws sts get-caller-identity
# Enter the intended account number from the console, independently of the CLI profile.
printf 'Expected account ID > '
read -r EXPECTED_ACCOUNT_ID
export EXPECTED_ACCOUNT_ID
python3 tools/aws_demo.py deploy
python3 tools/aws_demo.py info
```

If EXPECTED_ACCOUNT_ID is set, the helper checks the CLI identity before every command and stops on a mismatch. Keep the number in your session only. The stack creates scoped IAM roles with CAPABILITY_IAM. If your course provides a preconfigured role, set LAB_ROLE_ARN before deployment only if the role can be passed to and assumed by Lambda, Step Functions, EventBridge and Scheduler with the required permissions. A lab may restrict these services. An alternative is CloudFormation → Create stack → Upload a template file → template.json. Keep ScheduleState set to DISABLED until the demo. The console route needs the same permissions. Never put account credentials in the repository.

1. Check CREATE_COMPLETE, the five seed rows and the Outputs tab. Incoming, Reports, Data, OrderFlow, ReportFlow and Timer are the generated resource identifiers. Allow [about five minutes for S3 event delivery](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enable-event-notifications-eventbridge.html) before uploading test orders.
2. For a full automated demo on a **fresh, isolated stack**, run `python3 tools/aws_demo.py test`. Run once within a single UTC day without other uploads. It uploads T01–T10, checks the corresponding executions, verifies stock and capture rows, temporarily changes the P100 price under a condition and restores it. Finally it enables the scheduler, waits for a report execution and checks the resulting S3 object. It attempts to disable the scheduler in a finally block. The verified run writes docs/aws-results.txt. Confirm the schedule is DISABLED after interruptions.
3. For a manual demo use a separate fresh stack or new IDs. Upload a sample to the Incoming bucket at orders/example.json. Replace the object to test versioned reads, or upload T08 after T01. For a new business order change orderId. Upload extra-deferred.json to simulate a notification outage. This extra order changes the expected totals.
4. Run `python3 tools/aws_demo.py on` for the automatic five-minute report, then `python3 tools/aws_demo.py off`. The helper updates the live schedule directly. Returning it to DISABLED restores the template default. A production schedule could run daily with a previous-day window.

For a repeatable recording after the test suite, run `python3 tools/demo_files.py` locally. Each run produces six JSON files in a new demo-files subdirectory. Upload them individually in filename order and let the first execution finish before the second upload. The first two files intentionally share an order ID to demonstrate deduplication. No AWS API is called by this generator.

### Monitoring and cleanup

Find the execution in Step Functions → State machines → se4458-orders-Order → Executions. Inspect the failed or retried state, input, output and event history. A persisted rejection deliberately terminates with OrderRejected and a business cause. OperationalError signals exhausted infrastructure retries. For T06 find the TemporaryPayment exception followed by a successful attempt. For notifications look for DEFERRED. CloudWatch Logs groups use /aws/lambda/&lt;stack&gt;-&lt;function&gt; with seven-day retention. Check Lambda Errors and Throttles, Step Functions ExecutionsFailed and EventBridge FailedInvocations when troubleshooting. ReportFlow writes a dated JSON object even for an empty day.

After recording, disable the schedule. Preserve required evidence first. In S3, empty **only** this stack's two buckets, including all versions and delete markers. Delete the dedicated CloudFormation stack after confirming the table can be discarded. Verify DELETE_COMPLETE and confirm the schedule is gone. Deleting a stack destroys its data. Do not store demo videos, access keys or account screenshots containing secrets in Git.

## Database design and selection

One on-demand DynamoDB table uses string partition key pk and string sort key sk. [Catalog fixtures](samples/catalog.json) are inserted conditionally on creation. Business handlers read eligibility, price and quantity from the table on every new valid order.

| pk | sk | Attributes and access |
|---|---|---|
| CUSTOMER#id | META | customerId, name, eligible. Direct eligibility read |
| PRODUCT#id | META | productId, name, stock, unitPriceCents. Conditional decrement |
| ORDER#id | META | orderId, customerId, status, processedAt, totalCents, notification, messageText when generated, reason when rejected and pricing breakdown when confirmed |
| ORDER#id | ITEM#productId | orderId, productId, quantity and immutable unitPriceCents at checkout |
| ORDER#id | CAPTURE | orderId, authorization, amountCents. One simulated charge per confirmed order |

A query on an order partition retrieves the entire receipt. Direct reads suit concurrent short Lambda calls and avoid managing SQL connection pools. On-demand scaling helps with changing traffic, though a popular SKU remains a contention point. SQL joins and analytical reporting would be easier in RDS. Here a paginated scan prioritizes demo simplicity.

## Business Assumptions and Design Decisions

| Scenario | Decision and implementation | Reason and trade-off |
|---|---|---|
| Invalid or ambiguous input | Validate accepts UTF JSON up to 32 KiB, IDs of 1–64 ASCII letters, digits, hyphens or underscores, 1–20 distinct SKUs, integer quantities 1–1000, CREDIT_CARD or DEBIT_CARD and STANDARD or EXPRESS. Missing IDs use a synthetic digest of object identity and bounded bytes. | Bounds workflow payload and transaction size. Repeated products are rejected. Reuploading malformed data as a different version can create a new rejection. |
| Duplicate ID | First persisted decision wins, including a rejection. Validate reads the header and Commit uses conditional writes. | Duplicate events cannot create a second capture or decrement stock again. Corrections require a new ID. |
| Missing customer or SKU | Unknown customers are ineligible. Missing products count as unavailable. Eligibility takes precedence if both checks fail. | Conservative rejection avoids selling unknown items. A business rejection stores a zero amount and reason without receipt lines. |
| Pricing and history | Calculate 10% above $500 merchandise subtotal, round half up to cents, then add $15 express or $0 standard. No taxes. Store price snapshots and totals on approval. | The threshold excludes shipping. Repricing the catalog leaves receipts unchanged. |
| Changing stock or eligibility | Recheck eligibility, each unit price and stock in the same transaction as confirmation. Reject a stale quote or lost stock race. | Avoid negative stock and charging changed prices. Buyer must resubmit with a new ID after a price change. |
| Payment failure | Optional simulate value TEMPORARY fails attempt zero. Retry up to twice at 2 and 4 seconds. PERMANENT immediately returns PAYMENT_DECLINED. Exhausted temporary failures become rejections. | Deterministic demonstration without bank calls. Remove customer-controlled simulation flags in production. |
| Failure after authorization | Payment only authorizes. Commit atomically inserts the CAPTURE row, receipt lines and header with inventory updates. | There is no external charge before the local commit. A real provider needs idempotency keys, a durable reconciliation job and void or refund compensation. |
| Notification outage | Each new decision starts PENDING. Notify stores a simulated message. NOTIFICATION triggers two retries and a DEFERRED mark. | No path returns to payment. A crash after commit can leave PENDING. Retrying deferred messages requires a separate worker in production. |
| Reporting | Every five minutes when enabled, count finalized orders since 00:00 UTC through scan start. Sum only confirmed totals including delivery. Empty days return zeros. | Reports overlap and must not be added together. A consistent paginated scan is not an atomic snapshot. Late commits can appear next run. This demo has no midnight catch-up. |
| Unsupported event or service failure | The rule accepts only Object Created for orders/*.json in Incoming. Unexpected errors fail the execution after bounded retries where configured. | Reports use a separate bucket. Inaccessible S3 objects may have no database record. Inspect the failed execution before replay. |

## Architecture and scalability questions

1. **Why Standard?** Both flows keep execution history for diagnosis and can wait through retries. Standard charges per state transition and offers exactly-once workflow execution semantics subject to configured retries. Different S3 deliveries can still start separate runs. Express can cost less for high-volume short workloads, bills by requests and duration with memory usage, and has a five-minute execution limit. Asynchronous Express can deliver at least once. For this audited demo, Standard is worth the transition cost. At sustained scale, measure transitions and compare Express with the same conditional writes. [AWS workflow comparison](https://docs.aws.amazon.com/step-functions/latest/dg/choosing-workflow-type.html)
2. **Why DynamoDB?** Point lookups and conditional transactional writes match the order partition. Concurrent functions need no persistent relational connection pool. On-demand capacity still has ramp-up and partition limits. Throttle retries and hot SKU contention need monitoring. See the table above.
3. **What runs in parallel?** Validate must obtain the order first. Customer and stock checks do not depend on each other. The inline Map reads up to five products concurrently per execution. Price joins both branches. Payment depends on the final price and Commit on authorization. Notification requires a persisted decision. The report runs independently.
4. **What happens at 100,000 uploads per hour?** The average is about 27.8 starts per second. Five lines per valid order imply roughly 139 product reads per second before retries, in addition to customer checks, writes and state transitions. Bursts can throttle EventBridge targets, workflow starts, transitions, concurrent Lambdas or DynamoDB hot keys. Measure regional [Step Functions quotas](https://docs.aws.amazon.com/step-functions/latest/dg/service-quotas.html), latency and backlog. An SQS queue between the rule and a concurrency-limited starter can absorb bursts. Acknowledge only after starting the execution, retry failed starts and route poison messages to a dead-letter queue. Keep deduplication. Replace repeated scans with stream-fed daily aggregates at scale.
5. **Who gets the last unit?** Two buyers may read one available unit. Only a transaction satisfying stock ≥ quantity at commit can decrement it. A competing buyer gets a rejected decision when the condition fails. Transient transaction conflicts are retried. If the response is lost after commit, a replay finds the existing header. A notification failure cannot undo the sale. See [DynamoDB transaction guarantees](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis.html).

   **What if a later step fails after payment approval?** Payment authorizes the amount. Commit records the simulated charge together with the stock update. If the catalog price changes before Commit, the transaction fails and the buyer is charged $0. A notification failure after Commit leaves the confirmed order and charge intact. A real payment provider would need a separate reconciliation process to void or refund an external charge if the database write failed.

## Known limitations

Payment and delivery of messages are simulated. The local runner interprets only the ASL features used here and runs independent branches serially. It cannot validate live IAM, trigger propagation, timing, throughput or cloud quotas. The demo assumes trusted uploads, one region and an isolated test catalog. No customer-facing authentication, settlement provider, automatic deferred-message worker or large-scale load test is included.
