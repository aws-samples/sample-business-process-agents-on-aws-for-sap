# Business Process Agents on AWS for SAP

Sample AI agents that clear SAP exceptions, such as supplier invoices blocked for payment, by
following your team's written procedures. An agent posts the fix in SAP when the change is
under a limit you set, and asks a person to approve the exact change when it is over.

![An exception in SAP, such as a supplier invoice blocked for payment, goes to the business process agent, which follows your procedure and reads the invoice, purchase order and goods receipt in SAP. Under your limit, the agent posts the fix in SAP; over it, a person approves the exact change first. Every SAP read, decision and approval is recorded on the case](docs/diagrams/agent-overview.png)

Today a person clears each of these exceptions by hand, following a written procedure. The
agents follow the same procedures. For each case, the agent reads the evidence from SAP,
applies the procedure for that kind of exception, and records every SAP read, decision and
approval. The first process, SAP exception handling, comes with eight procedures for supplier
invoices. You add another SAP process as another pack.

## Platform

This repository is a use case of the
[Agentic Business Platform Accelerator for SAP on AWS](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap), and it deploys only from a
platform checkout. The platform provides sign-in, the Gateway that checks every tool call,
agent memory, alarms, and the SAP layer that connects to your SAP system. This repository adds
the business process agent, its procedures, the Business Operations app where people work cases and
approve changes, and the checks on every SAP write. In `platform.yaml` the use case is named
`business-operations`, and the platform deploys it only while `use_cases:` lists it.

[Quick start](#quick-start) · [Business Operations app](docs/app.md) · [Packs and SOPs](docs/packs.md) · [Other use cases](#other-use-cases)

## Features

It has the controls a finance team already expects of the people who clear these exceptions:

- **Procedures written in plain language.** Each kind of exception has a written procedure.
  Process owners edit it in the app, rehearse it against an example case, and publish it
  with no redeploy.
- **Every decision cites its source.** The agent names the procedure step it relied on, such as
  "Price variance 3.3", and shows each SAP record it read as evidence on the case.
- **A person approves the exact change.** Above your limit the run stops. The approver sees the
  change field by field, the procedure clause behind the stop and the limit it crossed. Above an
  optional second limit, two different approvers must agree.
- **It changes only the case's own document.** The agent writes only the case's own SAP
  document, and only with a grant for that run. Before each write, the pack's checks read SAP
  again.
- **It can search company documents.** With the platform's knowledge layer, the agent searches
  the policies and supplier contracts you connect, such as a SharePoint site, and records each
  hit on the case. The procedure's limits still decide. Off by default
  ([Configuration](docs/configuration.md#knowledge)).
- **It learns from good cases.** Closed cases that people rate well become examples for later
  runs of the same kind.
- **A full record for audit.** The case keeps every SAP read, every decision and approval, and
  the procedure version the agent followed.
- **You decide when it runs.** New cases wait for an operator until you set the trigger mode to
  `auto`. An alarm sets it back to `manual`, and one command stops every run.
- **Eight procedures for supplier invoices.** Price variance, quantity variance, missing goods
  receipt, missing purchase order, duplicate invoice, unit of measure mismatch, short payment
  and general invoice matching. Another SAP process is another pack.

## Example case

A supplier invoice for USD 25,000 is blocked for payment. The invoice becomes a case on the
next poll of SAP (every 15 minutes by default), or as soon as SAP sends an event. The agent
loads the procedure for invoice matching. It reads the invoice, the purchase order and the
goods receipt, and checks for a duplicate. Everything matches and the amount is under the
limit, so the agent releases the invoice and notifies the accounts payable team. This usually
takes one or two minutes.

The same invoice at USD 150,000 waits in the app for an approver:

![The Business Operations app: an invoice over the approval limit waits for a person, with what the agent read in SAP, the procedure clause and the limit behind the stop, the exact change it proposes, and a decision that requires a reason](docs/screenshots/app-approval.png)

## Case flow

![Case walkthrough on the platform: SAP sends an event or the use case finds the exception, a case is made per SAP document, the work queue starts the agent, the agent works through the Gateway and its run checks, a person approves a change over the limit in the Business Operations app, and the change posts in SAP](docs/diagrams/case-walkthrough.drawio.png)

1. SAP sends an event, or the use case finds the exception on its schedule.
2. It becomes a case, one per SAP document.
3. The case waits in the work queue, then starts the agent.
4. The agent reads its procedure and SAP, through the Gateway.
5. The run checks allow a change only to the case's own document, and only under the limit.
6. Over the limit, a person approves the exact change in the Business Operations app, and the run resumes.
7. The change is posted in SAP.

New cases wait for an operator until you set the trigger mode to `auto`, so a person decides when
the agent starts work. The case keeps every step, every decision, the SAP data the agent read and
the exact procedure version it followed.

To change what the agent does, edit the procedure in the app. No redeploy is needed.
The [architecture](#architecture) shows both ways a case arrives: the poller (the default) and
an optional event from SAP.

## Quick start

You need an AWS account with Amazon Bedrock AgentCore, and a sandbox SAP S/4HANA system with a
service user. The Accelerator's [prerequisites](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/README.md#prerequisites) give the full list.

Clone the platform, add this use case to it, and deploy both:

```bash
git clone --branch v0.3.0 https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap.git
cd sample-agentcore-enterprise-platform-on-aws-for-sap
python3.13 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
./scripts/deploy.sh usecase add https://github.com/aws-samples/sample-business-process-agents-on-aws-for-sap --ref v0.3.0
cp use-cases/business-operations/quickstart.platform.yaml platform.yaml  # then replace each CHANGE value
./scripts/deploy.sh layer run sap secrets s4   # stores the SAP user and password
./scripts/deploy.sh doctor                     # checks everything; changes nothing
./scripts/deploy.sh deploy                     # asks before it creates anything
./scripts/deploy.sh verify
```

After the `cd`, every command runs from the platform checkout's root. The
[Quickstart](docs/quickstart.md) explains each step, then signs you in to the app and takes
a first case through the agent. The [walkthrough](walkthrough.md) explains each setting, from an
empty configuration to a first case.

## Architecture

![SAP exception handling on the shared platform, with the rest of the platform faded. The function that finds new SAP exceptions reads SAP on a schedule, or on an event from the SAP layer's optional bus, and makes one case per SAP document. The work queue starts the agent on Runtime. Every tool call passes the Gateway's run checks and Policy, then the SAP access check, on its way to the AWS for SAP MCP Server and SAP. People work in the Business Operations app or an AI assistant](docs/diagrams/architecture.drawio.png)

The numbers in the diagram follow one case: the poller finds the exception in SAP and makes
one case per SAP document (1). The work queue starts one run per case (2). Each tool call the
agent makes passes the Gateway's checks (3) and the SAP layer's (4), and SAP reads and writes go
through the AWS for SAP MCP Server (5). A person starts a run by hand, or approves a change above
the limit (6). [Architecture](docs/architecture.md) describes each stack and component.

## Cost

The platform's [cost](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/docs/start/what-it-is.md#cost) applies too. For this use case:

- **Cost per case:** each agent run calls an Amazon Bedrock model. This is usually the largest
  cost. A run starts only when a person starts it, or when the trigger mode is `auto`. Each pack
  sets a maximum that one run may spend.
- **Running cost while idle:** the storage of the knowledge features, when they are on.

The [cost page](docs/operating/cost.md) lists what drives the bill and the settings that lower it.

## Documentation

| Page | Contents |
|---|---|
| [Quickstart](docs/quickstart.md) | Deploy, verify and run a first case, step by step |
| [Walkthrough](walkthrough.md) | Each setting, from an empty configuration to a first case |
| [Business Operations app](docs/app.md) | Each screen, with screenshots: the cases, a case, an approval, the packs |
| [Process owner guide](docs/for-process-owners.md) | What the procedures decide, who may change what, and how to change a procedure safely |
| [Roles](docs/roles.md) | Who does what, from the AI engineer to the approver, which group grants each role, and the pages each role reads |
| [Glossary](docs/glossary.md), [FAQ](docs/faq.md) | The terms of this use case, and short answers |
| [Architecture](docs/architecture.md) | Stacks, components and data flow |
| [Case lifecycle](docs/lifecycle.md) | What happens to one case, its statuses, and how case ids are built |
| [Configuration reference](docs/configuration.md) | Every setting under `use_cases.business-operations` |
| [Packs and SOPs](docs/packs.md) | A pack's five parts and their owners; author, rehearse and move a pack; add a Gateway tool. Topic pages: [pack import at deploy](docs/packs/deploy-import.md), [edit rights](docs/packs/edit-rights.md), [SOP-cited values](docs/packs/sop-values.md), [promotion](docs/packs/promotion.md), [status](docs/packs/status.md), [Gateway tools](docs/packs/gateway-tools.md) |
| [Security](docs/security.md) | What stops a bad write: the run checks, Cedar, input fencing, audit alerts |
| [Controls and evidence](docs/controls-and-evidence.md) | Every path that changes SAP, who decides, and where the record is kept |
| [Operations](docs/operating.md) | Operator commands, observability, cost, the production checklist, troubleshooting, removal. Topic pages: [observability](docs/operating/observability.md), [break glass](docs/operating/break-glass.md), [cost](docs/operating/cost.md), [evaluation runs](docs/operating/evals.md), [removal](docs/operating/removal.md) |
| [Design decisions](docs/decisions.md) | Why it is built this way |
| [Direct mode (Entra)](docs/direct-mode.md) | Running under `identity.mode: direct` |
| [Runtime reference](docs/reference/runtime.md), [threat model](docs/reference/threat-model.md) | Internals for whoever changes them |
| [Production checklist](docs/production-checklist.md) | What to complete before production |
| [Skills](skills/README.md) | Instructions for AI coding assistants |

Model Context Protocol (MCP) clients such as Kiro or Claude Code connect to the deployed Gateway
through the [MCP servers for desktop clients](tools/README.md). The app's source and build:
[Business Operations app](frontend/README.md).

## Other use cases

The platform's [use case catalog](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/use-cases/README.md#catalog)
table lists every sample tested against its release, with what each one does.
[Installing a sample use case](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/use-cases/README.md#installing-a-sample-use-case)
gives the command that installs each one.

## Development

Work on this repository inside a platform checkout, so its imports, symlinks and tests resolve:

```bash
git clone --branch v0.3.0 https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap.git platform
cd platform
git clone https://github.com/aws-samples/sample-business-process-agents-on-aws-for-sap.git use-cases/business-operations
python scripts/check_repository_structure.py --fix   # links its skills into .claude/, .agents/ and .kiro/
python -m pytest -q -n auto use-cases/business-operations/tests
```

The platform's `.gitignore` lists `use-cases/*`, so `use-cases/business-operations/` keeps its
own Git history, and you commit and push from inside it. `.github/workflows/ci.yml` installs this
repository into the platform at the `PLATFORM_REF` it names. It runs these tests, the synth
parity check, the platform's docs and structure checks, the agent's tests, and the app's
tests and build.

## Security and license

This is sample code, not for production use as is. Before you use it with real data, work
through the [production checklist](docs/production-checklist.md) with your security and legal
teams. The shipped pack runs on Claude Haiku (its `haiku` tier), which the platform's production
preset leaves out of `agents.allowed_models`. Add it there, as
[Runtime](docs/configuration.md#runtime) shows, or the synth fails; every tier a pack names must
be served. The checklist's model items cover this.

**SAP API Policy.** Use of SAP APIs is subject to the
[SAP API Policy](https://help.sap.com/doc/sap-api-policy/latest/en-US/API_Policy_latest.pdf)
and your agreements with SAP. Review both before connecting this sample to an SAP system.

Licensed under the Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
