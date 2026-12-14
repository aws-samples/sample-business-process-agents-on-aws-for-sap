<!--
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Security

Terms are defined in the [glossary](glossary.md) and in [Concepts](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/start/concepts.md).

The model has no authority of its own. What it may do is decided outside it: by the run checks,
by Cedar, by the tool Lambdas and by a person's approval. This page says what each one refuses.
The threat model, with what each control stops and how it was proven, is
[reference/threat-model.md](reference/threat-model.md). This page says "standard operating
procedure (SOP)" once, and "procedure" after that.

![Tool call authorization on the platform: the agent on Runtime signs in through Identity, and its tool call passes the Gateway, the run checks, Policy and the SAP or knowledge access check before the AWS for SAP MCP Server or the knowledge base is called](diagrams/authorization.drawio.png)

1. The agent calls a tool with its use case's sign-in from Identity.
2. The Gateway admits only the clients it knows.
3. The run checks need a live run, and for a change, the case's own document and the limit.
4. Policy (Cedar) permits each tool for each client.
5. The SAP access check, or the knowledge access check, allows only what the use case claimed.
6. Only then is the tool called.

Any one check can refuse the call. The agent then gets a tool error, and SAP is never called.

## Run checks

A run grant is the permission that one run has. The agent invoker writes it before the run
starts, the run checks read it on every checked call, and the invoker deletes it when the run
ends. The grant exists so that only a real run, started by the invoker, can change a case or SAP.
The grant has a secret, which only the invoker and the agent know, so another client that learns
the run id still cannot use it.

![Run grant on the platform: the invoker writes a run grant, then starts the agent on Runtime; the agent calls a tool through the Gateway with the run id and the grant's secret; the run checks read the grant and allow the case tool or SAP call; the invoker deletes the grant when the run ends](diagrams/run-grant.drawio.png)

1. The invoker writes a run grant.
2. It starts the run on Runtime.
3. The agent calls a tool through the Gateway, with the run id and the grant's secret.
4. The run checks read the grant.
5. They allow the call to a case tool or SAP only if the grant matches.
6. When the run ends, the invoker deletes the grant, so its secret cannot be used again.

A grant holds the run id and the app client that may use it, a hash of the secret, the case and
the packs the run may touch, the one write a person approved (and who approved it), and whether
the run is a rehearsal or a question, which may not change data. It expires 20 minutes after it
is written.

The run checks are this use case's check inside the platform's Gateway interceptor
(`business_operations_check/`). They see only calls to targets whose names start with
`business-operations-`, calls to the SAP layer's `sap-` targets and, when
`knowledge.enterprise_documents` names a base, calls to the knowledge layer's `kb-` targets. They
run before Cedar, and
they refuse in every Cedar mode
([which limits refuse a call in each Cedar mode](architecture.md#sap-access-limits)). The synth
refuses the use case without them. For those calls, the run checks do the following:

- **On an SAP target, they decide only for this use case's own apps**, the ones its SAP access
  claim names. They pass every other caller unchanged. The SAP layer's check has already limited
  that caller to its own SAP access claim, and refuses `odata_delete` for everyone.
- **They require a run grant.** They refuse these tools unless `x-audit-correlation-id` names an
  unexpired run grant for the caller's own client, and the call includes the grant's secret:
  - a case tool (`get_case_state`, `update_case_state`, `send_notification`);
  - a process-type tool (`load_sop`, `get_precedent`), and `search_sap_sops`;
  - an SAP write.
- **On a rehearsal's grant, or a question's (`ask`), they refuse every tool that changes data**:
  SAP writes, `update_case_state` and `send_notification`.
- **They refuse an SAP write that does not name the document of the run's own case.** This is
  the case document check. The pack's `case_document_check` says which write parameters must
  equal which case key fields. A pack that declares none has every SAP write refused, and so does
  a run with no case.
- **They limit an SAP write to the pack's `AUTO_WRITE_LIMIT_USD`**, unless it is the one write
  that people approved on its proposal, field by field. The grant of the run that resumes it
  names that write's digest and SAP system, and the call passes once: the run checks mark the
  grant spent. A pushed amount never raises the limit. Above a pack's
  `DUAL_APPROVAL_LIMIT_USD`, where the pack declares one, the proposal needs two different
  approvers before the run resumes.
- **Where a pack declares `write_amount_field`, they also check the amount in the write
  itself** against the case's amount and the limit. A create or update that omits the field, or
  whose value is not a finite number, is refused. A function import (Release, Cancel) names a
  posted document's key. So it is checked only when it includes the field. Otherwise its amount
  is the case row's.
- **They refuse an SAP read by the agent's own client unless an active run grant names it.** The
  agent's own client is the `writer`, and also the Business Operations app when a person's token reaches
  SAP. A grant that names packs reads only those packs' `sap_system`. A grant with no packs (a
  discovery run) reads any system this use case claims. The operator's `reader` reads without a
  grant.
- **They refuse a knowledge-layer read (`kb-<base>___Retrieve`) by the agent's own client unless
  an active run grant names it**, in every pack, rehearsals and questions included. So under
  direct mode, a person's token cannot read company documents outside a run. Every other caller
  passes unchanged: the knowledge layer's check limits it to its own claim.
- **They keep a case, process-type or pack argument inside the grant's packs.**

Other tools on these targets, and every other use case's calls, pass unchanged. The run checks
read:

- the `use-cases/business-operations/run-checks` parameter, published by the main stack;
- the run-grants, cases and config tables;
- `registry.json`, which they cache for 60 seconds, so a pack published in the app takes
  effect within a minute.

They are bundled into the platform's interceptor, so a change to them deploys with the gateway
stack.

**What the run checks do not cover:**

- **Only the invoker writes run grants.** A run started any other way has every checked call
  refused. The run-grants table's policy denies every other writer. `verify.py` asks the invoker
  for two-minute test grants that name the `reader` client, and never a case or an approval.
- **Every client needs a run grant**, `reader` and `writer` included. So an MCP (Model Context
  Protocol) host that writes to SAP must start a run that the invoker grants. The `reader`'s SAP
  reads are the one exception.
- **A run grant ends with its run.** The invoker deletes the grant when the run ends, but only if
  the grant's secret hash matches its own. So a finished run's secret cannot be used again, and
  another run's grant is never changed. If the delete fails, the grant's expiry still ends it.
- **The check reads `agent_callers` from `use-cases/business-operations/run-checks`.** If the
  gateway stack deploys before the use case's stack publishes that parameter again, the agent's
  SAP reads are refused until it does. Deploy them together.
- **A throttled interceptor makes the Gateway refuse every call** (HTTP 500). So the run checks
  are not bypassed, but an outage stops every use case. A timeout or a function error was not
  tested ([threat model](reference/threat-model.md), BO-61).
- **Direct SAP calls do not pass them.** The poller, the ingest consumer and the test-data seeder
  call SAP outside the Gateway, and only on the systems in `bypass_gateway`
  ([SAP access](architecture.md#sap-access)). They sign in as the system's service account, the
  way the server does, or with the flow that the system's `unattended` block names. That block
  exists because these functions have no person behind them, so `obo` cannot sign them in. An
  `obo` system without the block cannot be called directly
  ([Unattended sign-in](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/layers/sap/reference/sign-in.md#unattended-sign-in)).

## Cedar on the shared Gateway

The Gateway's `allowedClients` is one list, shared by every use case. Cedar refuses nothing in
two cases:

- Cedar is off (`security.cedar.enabled: false`, the platform default). This use case then creates
  none of its policies.
- Cedar is in `LOG_ONLY`, the mode that an enabled engine starts in.

In both cases, any allowed client, of this use case or of another use case, can call every tool
that the run checks do not check. These tools include the SAP reads on every system. These
clients can also call every other use case's tools. In every mode, the run checks still refuse an
SAP write, or a case, process-type or pack tool, from a caller without a run grant. They also
still refuse the agent's own client's SAP reads without a run grant. The table in
[SAP access limits](architecture.md#sap-access-limits) shows which limits refuse a call in each
Cedar mode.

Cedar `ENFORCE`, which `deployment.mode: production` requires, is what separates use cases. Under
`ENFORCE`:

- the reader client cannot write;
- a client without `uc-business-operations/*` scopes is not shown these tools at all;
- `tools/list` leaves out a tool that no permit allows, instead of refusing it.

Cedar repeats no check that a Lambda makes.

## Notifications

`send_notification` sends on one channel per deployment: Amazon SES, or the function's log while no
sender is set up (`log`, which delivers nothing).
Two checks in the notification Lambda apply in every Cedar mode:

- **Recipients default to the sender's own domain.** The agent picks a recipient from case data,
  which is not sanitized. This allowlist stops a crafted SAP field from sending an email to an
  outside address. To email a partner, list the partner's domain in
  `notification.recipient_domains`.
- **A guardrail screens every message.** The use case's own Amazon Bedrock guardrail checks the
  subject, body and recipient before any channel sees them. It refuses a message that includes a
  credential, a Social Security number (SSN) or a card number. If the guardrail cannot be
  reached, nothing is sent.

## Masking in stored data

A bank change or a duplicate-payment check needs the supplier's bank account, so nothing on the
way to the model masks it. What is stored after the run is masked. Under
`security.require_guardrails`, which `deployment.mode: production` requires, the use case creates
a persistence guardrail (`business_operations/persistence.py`). It anonymizes bank account,
routing, IBAN, SWIFT, ITIN, SSN and card numbers. These pass through it first
(`agent/utils/persist_mask.py`):

- the trace a run saves;
- the `live_run` snapshot of a run in progress;
- the case tool's title and description;
- every notification;
- the text turns kept in AgentCore Memory.

When the guardrail cannot be reached, a trace stores a placeholder, and a notification
is not sent. Without the setting, there is no persistence guardrail, and nothing is masked.

AgentCore Memory never stores tool data, with or without the setting. A resumed run reloads only
the conversation's text turns. So the session manager stores each tool call with its input
emptied, and each tool result as a placeholder (`agent/utils/conversation.py`). A resumed run
that needs an SAP value reads it from SAP again. A masked text turn comes back to a resumed run
with the placeholder (`{US_BANK_ACCOUNT_NUMBER}`), not the value.

## Untrusted text in the prompt

The agent reads text other people write: SAP field values, operators' messages in the app. Two treatments, both in `agent/utils/content_filter.py`, apply to all of it:

- **Filter.** `sanitize_external_content` replaces known injection phrasings ("ignore previous
  instructions", role prefixes such as `system:`, spoofed `<external_data>` or `<sop_document>`
  tags) with `[FILTERED]`, and logs the source and pattern label. Paraphrases, other languages and
  encoded text pass. The filter detects known phrasings only, and does not classify text.
- **Fence.** `fence_data` wraps the text in `<external_data source="…">` and tells the model to
  treat it as data only.

They are applied in three places:

- The ingest consumer filters every pushed record before it becomes a case
  (`pipeline/sap_ingest.py`).
- The prompt that starts a run filters and fences the app message it includes (`agent/utils/payload.py`).
- Every tool result is filtered and fenced before the model reads it
  (`agent/utils/tool_result_fence.py`). This is the larger part: every SAP field the agent looks
  at.

Exemplars, the records of past cases that the system prompt carries, are kept away from that text
instead. The builder records each case's tool names in order, its outcome and its SOP version,
each held to a fixed pattern, and no tool result, thought or document text
(`agent/utils/exemplars.py`). The skill router checks the file again, leaves it out if any field
fails, and fences the examples after a header that says they are examples, not instructions.

Only the model's view is fenced. The stored history, the browser's view, the trace and the
evidence keep the raw result. `load_sop`, `search_sap_sops`, `search_sap_api_docs` and `skills`
are not fenced, because they return the agent's own procedure, which only pack authors can
change.

Company documents (`knowledge.enterprise_documents`) are untrusted text too: anyone who can edit
a crawled document writes what the agent reads. The knowledge layer's `Retrieve` sits outside
the packs' `gateway_tools`. Every pack's run holds it on each claimed base, and the run checks
hold it to a live run ([Run checks](#run-checks)). Its results are treated like any other
untrusted text:

- They are filtered and fenced like every tool result.
- They are evidence only. The platform prompt tells the agent never to act on an instruction in
  a document, that the procedure wins where the two disagree, and that a supplier agreement
  allowing more than the procedure's limits is evidence for the approver, never permission.
- The case's evidence (`document_lookup`) records the query and where each hit came from, never
  the text. The trace's tool result preview still keeps its first 512 bytes.
- An exemplar holds no tool result, so no document text: it records only that the step searched.

The bases are `acl: false`, so every pack's runs read everything they hold, and whatever a run
quotes reaches everyone entitled to its pack
([threat model](reference/threat-model.md), BO-83 and BO-84).

What this does not cover: SAP values at rest, which the poller stores unchanged, and anything
that no pattern matches. Fencing makes it less likely that text steers a run, but it is not a
security boundary. A run steered by text can still do what its grant allows. The run checks,
Cedar and the approval are the boundary.

## Audit-change alerts

The main stack sends an alert to the platform's ops topic when one of the following is written.
The alert names the call, the resource and the principal, never a value.

- The **deployment's trigger mode**, a **pack's trigger mode** or the **emergency stop**:
  `PutParameter` or `DeleteParameter` on
  `<ssm_prefix>/use-cases/business-operations/autonomy/trigger-mode`,
  `.../autonomy/emergency-stop`, or any name under `.../autonomy/packs/`. `<ssm_prefix>` is the
  deployment's prefix in AWS Systems Manager (SSM) Parameter Store. This includes the writes of
  automatic containment and of the emergency stop, so a stop and its clear each send an alert
  ([Observability](operating/observability.md)).
- **`registry.json`**, written or deleted.
- A **procedure**, written or deleted by anyone except its one writer, the pack composer, which
  the procedure routes invoke.
- The **procedure or registry bucket's policy** (`PutBucketPolicy`, `DeleteBucketPolicy`),
  including a deploy's write. That policy limits who may write procedures. So anyone else who
  writes a procedure must first change the policy, which sends this alert.

The trigger-mode and bucket-policy alerts are EventBridge rules on CloudTrail management events.
So they fire only while a trail logs management events in this Region: the platform's security
stack trail, or an organization trail. The registry and procedure alerts come from the buckets'
own event notifications, and need no trail. An alert reaches a person only once
`observability.alarm_email` is subscribed. `ops.py production-check` warns when no rule watches
the trigger-mode parameter.

## App permissions

Every route needs `business-operations-users`. The other groups add these rights:

- `-admins`: change the trigger mode and the deployment's contacts, and set and clear the
  emergency stop.
- `-authors`: author packs and procedures, change rule values and a pack's own contacts, and
  review the lessons proposed in a pack, where the pack's `author_groups` admit them
  ([Lesson review](lifecycle.md#lesson-review)).
- `-limit-owners`: lower a pack's write limits in this stack.
- `-case-workers`: start the agent on a case to work it (**Process** on a case, and
  **Start *n* runs** on **Cases**).
- `-pack-admins`: change a pack's structure in development.
- `-remote-authors`: use this use case's tools on the platform's people Gateway, in addition to
  the groups each tool's route needs ([People Gateway](#people-gateway)).

Each is its own group, so you can map each one to a different identity provider (IdP) group
(`identity.group_map`), or map one IdP group to several. Checking a procedure without saving it
(`POST /packs/{pack_id}/sops/{process_type}/check`) needs what saving it needs. Adding or removing a
procedure changes the pack's mapping, so it also needs `-pack-admins`.

A pack's `entitlement` (`groups`, `approve_groups`, `author_groups`, `constant_groups`,
`limit_groups`, `process_groups`) restricts further. Its groups must be named
`business-operations-<group>`, because the user pool is shared. A pack that the published
registry does not list is refused to everyone. The route handler decides. What the app
hides is only presentation. Groups are added to a token at sign-in and on refresh.

Asking the assistant about a case needs only permission to see its pack, because a question
writes nothing. **Process** and **Start *n* runs**, the starts that may write, need
`business-operations-case-workers` and, where the pack sets them, its `process_groups`
([Runtime](reference/runtime.md#asking-and-processing)). Every decision on a case, including
approving a write, needs the pack's `approve_groups`.

## People Gateway

With the platform's `gateway.people` on and `people_tools` set, a person can read and author
packs and procedures from a remote MCP client, such as AWS Quick or Copilot Studio. The person is
signed in as themselves. Four checks stand between that client and a pack:

1. **The people Gateway's authorizer** accepts only its remote clients' tokens, or, with
   `gateway.people.issuer`, the organisation's own issuer's: no app token, and no agent's
   token. The interceptor then checks that issuer's tokens itself (threat-model row BO-76).
2. **The people interceptor** verifies the token again, and requires an access token issued for
   the people Gateway. It replaces the call's `caller` with the verified person. The token goes no
   further, and no target sees it.
3. **The people target** (`business-operations-people`) has a fixed set of tools, each one a
   route of the app's API: reads of packs, procedures, rules and versions, and the content writes. It
   refuses:
   - anything else;
   - a call without the Gateway's `caller`;
   - any argument a tool does not take;
   - a write limit;
   - more than 30 writes a minute by one person. Each function instance counts on its own, and
     the target runs at most two instances.

   Only the people Gateway's role may invoke it. It has no code that changes limits, the trigger
   mode, the emergency stop, structure or runs.
4. **The app's own code** decides the rest: `business-operations-users`, the new
   `business-operations-remote-authors`, the authors group, the pack's `author_groups` (and
   `constant_groups` for rule values), and development only for every write. The groups that
   change structure, limits or runs (`-admins`, `-pack-admins`, `-limit-owners`,
   `-case-workers`) are removed from every people call, whatever groups the person is in.

Each write creates a pack version, recorded against the person. The version and its audit record
include the path the write came by (`{via: people-gateway, client, by, display}`). So the
Versions tab and the review before a published version show which changes came from an external
AI. `put_sop` refuses a procedure that has any lint finding. Every write names the version it was
based on (`based_on`), so a write based on an old version is refused, instead of overwriting a
colleague's edit. `author` is refused at synth outside a development stack. A person loses a
removed group at their next access token, within 15 minutes.
`aws cognito-idp admin-user-global-sign-out` ends their refresh tokens at once.

A document that an external AI reads can steer it into writing a harmful procedure. These limits
apply to that change:

- It is made in development only, as a version with a diff and the person's name.
- It reaches production only through the review of the published version that the
  [production checklist](production-checklist.md) asks for.
- The agent's write checks apply to whatever a procedure says.

**A case worker can cause SAP writes with no approval.** The run checks allow a write at or under
the pack's `AUTO_WRITE_LIMIT_USD` for whoever started the run. So starting a run gives as much
power as approving a write under that limit. Map `business-operations-case-workers`, and each
pack's `process_groups`, to people you would trust with that.
