# Quickstart

This page deploys the platform, the SAP layer and SAP exception handling into one AWS account,
connects one SAP system, and takes one exception through the business process agent. Each
step is one action, and each checkpoint says what you just proved. The
[platform quickstart](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/start/quickstart.md) is the same path for any use case.

> **Prefer to have an assistant do it?** Open the repository in an AI coding assistant that
> reads skills (such as Claude Code or Kiro) and ask it to "deploy this and connect it to SAP".
> The `cloud-deploy-and-wire` skill runs these same steps and asks you before it deploys. You
> type the SAP password yourself.

> **Before you connect to SAP**, review the
> [SAP API Policy](https://help.sap.com/doc/sap-api-policy/latest/en-US/API_Policy_latest.pdf) and
> your agreements with SAP. This is sample code. Use a sandbox SAP client, because the test data
> that it posts creates real SAP documents.

## Prerequisites

| | |
|---|---|
| **AWS account** | Credentials that can create AWS Identity and Access Management (IAM) roles, Amazon Cognito, AWS Lambda, Amazon DynamoDB, Amazon S3, Amazon CloudFront, Amazon API Gateway, AWS AppSync, Amazon SQS, Amazon EventBridge, Amazon ECR, AWS CodeBuild and Amazon Bedrock AgentCore resources |
| **Region** | One where Amazon Bedrock AgentCore and your models are available |
| **Lambda concurrency** | An account quota of more than 100 concurrent executions in the Region (the usual default is 1,000). The stack reserves concurrency for some functions, and Lambda refuses a reservation that leaves less than 100 unreserved. A new account can start with a quota of 10, and then the deploy fails. Check with `aws lambda get-account-settings --query AccountLimit.ConcurrentExecutions`, and request an increase in Service Quotas if it is lower |
| **Model access** | In the Amazon Bedrock console for that Region: the Anthropic Claude Sonnet and Haiku models the platform uses, and **Amazon Titan Text Embeddings V2** (search over the standard operating procedures, or SOPs). This `platform.yaml` sets no `agents.allowed_models`; if yours does (the platform's production preset does), it must also list the Haiku profile the shipped pack runs on ([Runtime](configuration.md#runtime)) |
| **Your machine** | Python 3.13 or newer, Node.js 20.19+, 22.12+ or 24 with npm, AWS CLI v2, bash 4.4 or newer (macOS ships 3.2: `brew install bash`), git |
| **SAP** | A **sandbox** client of SAP S/4HANA, with:<br>- SAP's S/4HANA sample data (company code `1710`; without it, step 8 says what to do)<br>- the four OData (Open Data Protocol) services that the shipped pack uses, active<br>- a System service user<br>- an HTTPS endpoint that AWS can reach, with a certificate from a publicly trusted certificate authority (CA)<br>- an open posting period (an accounting period in which SAP accepts postings).<br>Your SAP team's checklist: [SAP setup prerequisites](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/layers/sap/sap-setup.md#prerequisite-decisions) |
| **People** | Your email address for the first user of the Business Operations app, and someone in your SAP team on call |

Other setups work too: ECC, a service that is not published yet, SAP sending events, single
sign-on to SAP, and Microsoft Entra ID. Each of them needs work from someone in SAP or in your
identity provider. Start with this one.

## 1. Get the code

This use case installs into a checkout of the platform. Clone the platform, then add this
repository to it at a release tag:

```bash
git clone --branch v0.3.0 https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap.git
cd sample-agentcore-enterprise-platform-on-aws-for-sap
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./scripts/deploy.sh usecase add https://github.com/aws-samples/sample-business-process-agents-on-aws-for-sap --ref v0.3.0
```

`usecase add` copies this repository to `use-cases/business-operations/` and links its skills.
With no `platform.yaml` yet, it also says to merge `platform.example.yaml` into one later. Skip
that: step 3 copies a complete file. Run every later command from the platform checkout's root.

## 2. Check the API Gateway logging role

```bash
aws apigateway get-account --query cloudwatchRoleArn
```

If it prints `null` or `None`, Amazon API Gateway in this account and Region has no Amazon
CloudWatch role yet. In step 3, uncomment the `api:` line at the end of the file. Set it in only
one stack per account and Region.

## 3. Write `platform.yaml`

```bash
cp use-cases/business-operations/quickstart.platform.yaml platform.yaml
```

![Which part owns each block of platform.yaml: the platform's settings, the SAP layer's systems and access, and the use case's own block](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/raw/v0.3.0/docs/start/platform-yaml-map.drawio.png)

Open `platform.yaml` and replace each value marked `CHANGE`:

- the project name, environment and Region
- your AWS account id
- your SAP host and client

Leave the system key `s4` as it is.

```bash
./scripts/deploy.sh design     # checks the file and prints the stacks it will create
```

> **Checkpoint: the design is valid.** *You proved:* your configuration loads. *If not:* fix what
> `design` names, then run it again.

## 4. Store the SAP password

```bash
./scripts/deploy.sh layer run sap secrets s4
./scripts/deploy.sh doctor     # checks your tools, account, Region, model and the secret; changes nothing
```

Type the SAP user and password at the prompt. They go to AWS Secrets Manager and never into a
file. `doctor` runs after it because it also checks that each SAP system's secret exists.

> **Checkpoint: the SAP secret exists and doctor passes.** *You proved:* the credentials are
> stored where the SAP layer reads them, and your machine and account are ready. *Why it
> matters:* the AWS for SAP Model Context Protocol (MCP) Server checks the secret when it
> starts, and the deploy stops on the same checks as `doctor`, but later and more slowly. *If
> not:* fix every `[FAIL]` that `doctor` prints, then run it again. Running the secrets command
> again stores a new version.

## 5. Deploy

```bash
./scripts/deploy.sh deploy
```

It shows the account, Region and stacks, and asks before it creates anything. The first deploy
takes the longest. Its summary lists the outputs of each stack. Note `ConsoleUrl`, the address
of the app.

> **Checkpoint: the stacks are up.** *You proved:* the platform, the SAP layer and the use case
> deployed. *If not:* [Troubleshooting](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/TROUBLESHOOTING.md) is organized by symptom.

## 6. Verify

```bash
./scripts/deploy.sh verify
```

Each check prints `PASS:` or `OK:` lines. The use case's lines start with `OK: reader lists`.
The last line is `OK: all <n> checks passed for this footprint`. The footprint is the set of
stacks that this deployment contains.

> **Checkpoint: the controls refuse what they should.** *You proved:* the agent's tools are
> reachable, a call with no run grant is refused, Cedar refuses the read-only client's write,
> and the agent runtime is ready. *Why it matters:* it shows the guardrails acting on live calls, which a
> configuration file alone can't show. *If not:* the `FAIL:` line names the cause.

## 7. Create an app user and sign in

```bash
./scripts/deploy.sh usecase run business-operations add-user <your-email> --create --admin --author --case-worker --pack-admin --groups business-operations-ap-manager
```

Amazon Cognito emails you a temporary password. Open the `ConsoleUrl`, sign in, and set a new
password. `business-operations-ap-manager` lets you approve the shipped pack's writes.
`--case-worker` lets you start the agent on a case.

Then set the contacts that the shipped procedures send messages to. They live in the deployed
stack, not in `platform.yaml`. Until one is set, a case whose procedure cites it waits for a person
in **Manual review**. Open **Deployment settings** and set each one, or run:

```bash
./scripts/deploy.sh usecase run business-operations contacts set \
  ap_team=<email> finance_approvals=<email> procurement=<email> warehouse=<email>
```

> **Checkpoint: the agent answers.** On **Cases**, press **Briefing**. The agent summarizes the
> queue in the assistant panel.
> *You proved:* sign-in works and the app reaches the agent.

![The app after sign-in: the Cases views with their counts, and the agent's briefing in the assistant panel](screenshots/app-briefing.png)

## 8. Create a case

The seeder needs `use_cases.business-operations.test_data.enabled: true`, which
`quickstart.platform.yaml` sets. If you merged into a `platform.yaml` of your own instead, set
it (on a sandbox system only) and deploy again first.

```bash
./scripts/deploy.sh usecase run business-operations seed finance_ops --preset 1 --yes
./scripts/deploy.sh usecase run business-operations poll finance_ops
```

The first command posts a purchase order, a goods receipt and an invoice into the sandbox. The
invoice charges 20 units at 1.45 USD against an order price of 1.00 USD, a variance that SAP's
tolerance check blocks for payment. It prints the `SupplierInvoice` number and the `case_id`.
The second command asks SAP for exceptions now, instead of waiting for the schedule.

The poll makes a case for **every** open exception that the pack finds in SAP, not only yours.
In a sandbox that others have used, that can be thousands of cases. Nothing runs until someone
starts it, so these cases cost nothing. To find yours, search the **Not started** view for its
invoice number, or open `<ConsoleUrl>/cases/<case_id>`. Search looks in the view you are on, so
once the agent has run, the case is under **Done**.

If the seed fails with an error that names `posting_date`, the posting period is closed. Ask
your SAP team which period is open, and add `posting_date=<YYYY-MM-DD>` to the first command.

The seed posts on SAP's S/4HANA sample data:

- supplier `USSU-VSF04`
- material `MZ-RM-R300-01`
- plant, purchasing organization and company code `1710`
- purchasing group `002`

If your client has no sample data, SAP refuses the purchase order. In that case, skip the
seed. Ask your SAP team to post one supplier invoice with a payment block in the sandbox
(transaction MIRO), then run only the poll.

> **Checkpoint: SAP reaches the case store.** The case appears in the app as `detected`.
> *You proved:* the poller reads SAP and turns an exception into a case.

## 9. Run the agent

Open the case and press **Process**. The case page shows each step while the agent works,
usually for a minute or two. The agent loads the procedure, reads the invoice, order and
receipt from SAP, and decides. The seeded variance is 45%, but only 0.45 USD a unit and 9 USD in
all: within the pack's limits, which hold an invoice for approval only when it is over both 2% and
0.50 USD a unit. So the agent releases the block and closes the case as `complete`, with the
disposition `released`. If your SAP system's tolerances do not block that invoice, there is
nothing to release, and the agent closes the case as `already_released` instead. On a SAP
client that other deployments also poll, one of them may release the seeded invoice first,
with the same result. A change above the pack's limit would instead wait for an approver, who sees the exact difference. The case would then be in
`awaiting_human_input`.

![A done case: the Activity tab lists each SAP read, the release the Gateway permitted and the procedure the run followed; on the right, the rating](screenshots/app-case-run.png)

> **Checkpoint: one case, end to end.** *You proved:* the agent follows the procedure against
> real SAP data, and the controls decide whether its change posts. The case record shows each
> step, the SAP data the agent read and the procedure version it followed.

## 10. Edit and rehearse an SOP

On the **Packs** screen, open `finance_ops`, edit one of its procedures, and save it. Then press
**Rehearse** and describe a case. The agent works the case with the saved procedure and says
what it would post. A rehearsal changes nothing in SAP. The next real run also uses the saved
procedure.

> **Checkpoint: no redeploy.** *You proved:* a process owner changes the agent's behavior by
> editing its procedure. *Why it matters:* the rules live in a document that your team owns, so
> changing them needs no code change. Make such changes in a development deployment first
> ([Process owner guide](for-process-owners.md)).

New cases wait for you, because the trigger mode starts as `manual` for the deployment and for
each pack. If you switch both to `auto`, every open exception that SAP shows for that pack is
queued, and you pay for each run. Do that only when you trust the pack.

## Scripted run

For lab provisioning or a pipeline, run steps 3 to 7 with no prompts. With `NON_INTERACTIVE=1`,
`deploy.sh` and every `usecase run` verb that normally asks first continue without asking. This
is the same as passing `--yes` to each one. Set it only where those answers are already
decided.

1. **`platform.yaml`:** write it from the quickstart's file, with every value marked `CHANGE`
   taken from your variables, for example:

   ```bash
   python3 - <<'EOF'
   import os, yaml
   c = yaml.safe_load(open("use-cases/business-operations/quickstart.platform.yaml"))
   c.update(project=os.environ["PROJECT"], environment=os.environ["ENV"],
            region=os.environ["REGION"])
   c["deployment"]["platform_account"] = os.environ["ACCOUNT"]
   s4 = c["layers"]["sap"]["systems"]["s4"]
   s4.update(base_url=os.environ["SAP_BASE_URL"], client=os.environ["SAP_CLIENT"],
             secret_name=os.environ["SAP_SECRET_NAME"])
   yaml.safe_dump(c, open("platform.yaml", "w"), sort_keys=False)
   EOF
   ```

2. **The SAP secret:** `layer run sap secrets` reads only from a terminal, on purpose. Instead,
   point `secret_name` at a secret that already exists in the deployment's Region. The secret is
   a JSON object: `{"username": "...", "password": "..."}`. Several lab stacks in one account can
   name the same sandbox secret. If your provisioning creates the secret, take the value from the
   provisioning's own secret store. Never take it from a command-line argument or from a file
   that the provisioning leaves behind.
3. **Deploy:** `NON_INTERACTIVE=1 ./scripts/deploy.sh deploy > deploy.log 2>&1`, then check the
   log as step 5 says. If a deploy was stopped or lost its connection, it leaves a lock, and the
   next deploy refuses to start:
   [Another deployment holds the lock](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/TROUBLESHOOTING.md#another-deployment-holds-the-lock).
4. **Contacts:** the shipped procedures cite four. Until one is set, a case whose procedure
   cites it waits for a person:

   ```bash
   ./scripts/deploy.sh usecase run business-operations contacts set \
     ap_team="$CONTACT_EMAIL" finance_approvals="$CONTACT_EMAIL" \
     procurement="$CONTACT_EMAIL" warehouse="$CONTACT_EMAIL"
   ```

5. **Users:** `NON_INTERACTIVE=1 ./scripts/deploy.sh usecase run business-operations add-user
   <email> --create --admin --author --groups business-operations-ap-clerk` for each person.
   A user who is in none of a pack's groups cannot load the app. Use
   `business-operations-ap-manager` instead only for the people who approve the shipped pack's
   SAP writes. Under `NON_INTERACTIVE`, `--pack-admin` is granted without its usual question.
   Add it only for the people who should change the structure of every pack. Amazon Cognito
   emails each person a temporary password.
6. **Verify:** `./scripts/deploy.sh verify` exits non-zero on any failure.

For a lab on a shared sandbox, also set `use_cases.business-operations.pipeline.poll_created_since`
to the lab's first day. Each stack's first poll then makes cases only for documents posted from
that day on, not for the sandbox's whole backlog. On one shared SAP client, those documents
include the seeded documents of every participant, so each stack also sees the cases of the
others.

To remove a lab, run `NON_INTERACTIVE=1 ./scripts/deploy.sh destroy`. It removes the stacks. It
reports, but keeps, the log groups, the secrets that `deploy.sh` created itself, the SSM
parameters left under the deployment's path (the trigger mode, which `trigger-mode set` writes)
and any bucket that is not empty. `--yes` deletes those too. It never deletes the SAP secret, so a shared
secret stays in place.

## Clean up

```bash
./scripts/deploy.sh destroy
```

Close the app first. What to remove beyond the stacks (the SAP secret, retained data, the
SAP side), and what to do if the destroy stops on a bucket:
[Deployment removal](operating/removal.md#deployment-removal).

## Next steps

- [Pages by role](roles.md#pages-by-role) for this use case's roles, and
  [Next steps](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/start/next-steps.md) for the platform and SAP roles.
- Every setting on this page: the [SAP exception handling walkthrough](../walkthrough.md).
