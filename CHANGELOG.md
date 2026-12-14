# Changelog

All notable changes to Business Process Agents on AWS for SAP are recorded here. Versions stay
on 0.x while it is a sample in preview.

## [Unreleased]

## [0.3.0] - 2026-12-11

### Added

- **Proposals.** A `Proposals` table (the platform kit's proposal item, indexed by subject) and
  three routes on the console API: `GET /proposals/{proposal_id}`, `POST .../approve` and
  `POST .../deny`, served by the kit's `approvals_api.answer` behind this API's authorizer and
  `admit` (`api/proposals/`). The table's policy lets only the agent runtime's role put a
  proposal, and only the approvals route and the invoker decide one; the runtime's role may
  put only a new proposal's attributes. `business_operations_check/allowed.py` lists the
  writes a proposal may make: the `Release`, `Post` and `Cancel` function imports of
  `API_SUPPLIERINVOICE_PROCESS_SRV`. The person whose run proposed a write may approve it in a
  workshop or development deployment, never in production.
- **A write that needs people waits for them.** The agent holds the platform kit's
  `ApprovalHook` (`agent/utils/approval_gate.py`). A write the run checks admit goes
  unattended, as before. A write the checks or a write guard refuse as needing a person's
  approval ends with one sentence; the same call made again pauses the run on a proposal that
  people decide on `/proposals/{id}`, instead of a ticket. A write outside `allowed.py` is
  refused before it runs, attended or not. A paused write cancels when a new turn arrives on
  its thread, and a resume runs with the starter's Memory.
- **A proposal is decided by this use case's rules.** `run_hooks.py` reads the case a proposal
  names: an approval or a denial takes the pack's `approve_groups`, a reader of another pack
  cannot read the proposal, and a settled, missing or unreadable case refuses. Above the pack's
  `DUAL_APPROVAL_LIMIT_USD`, in doubt, or on a pushed case, two different people approve.
- **A decided proposal resumes its paused run.** On `{run_id, approved_proposal_id}` the
  invoker reads the proposal from the store, reads the emergency stop, claims the case, spends
  the approval once and closes the session's other proposals. It then resumes the paused call
  on the proposal's thread as the approver, with the starter as the thread's owner, and a grant
  that names the approved write's digest and SAP system. A forwarded token must be the
  approver's own and unexpired. A denial resumes with the interrupt cancelled and no write on
  the grant. A run that pauses parks its case as awaiting a decision, not failed. The run
  checks admit only the call whose digest and system match the grant, once (`spent_at` on the
  grant, `run_grant.spend_write`), and that call skips the amount gate. Any other write meets
  the gate. An approval recorded on a case or a ticket no longer lifts the amount gate; a write
  over the limit is approved only on its proposal.
- **Company documents.** `knowledge.enterprise_documents: [<base>, ...]` lets the agent search
  bases of the platform's knowledge layer, such as a SharePoint site of policies and supplier
  contracts, with the layer's `Retrieve` tool (`kb-<base>___Retrieve`). It is empty by default.
  The knowledge stack writes this use case's claim on those bases and, with Cedar on, one
  permit for `uc-business-operations/read`. Every pack's run holds those tools, whatever its
  `gateway_tools` lists. It needs the platform's knowledge layer (`layers/knowledge/`) and
  each base in this use case's
  row of `layers.knowledge.access`. The synth fails, naming the key, when the layer is not
  enabled ([Configuration](docs/configuration.md#knowledge)).
- The platform prompt tells the agent to search a named supplier's agreements, by supplier
  number, before it decides a price or payment-term question. The procedure's limits still
  decide: a document that allows more is evidence for the person who approves, never
  permission. Where a document and the procedure disagree, the procedure wins and the case note
  says so.
- A company document search is recorded on the case as `document_lookup` evidence: the query and
  where each hit came from (its URI or URL), never the document's text.
- The console labels the search on a case's trace "Company documents searched · *n* found", and
  the running step "searching company documents for …".
- **Rating history.** Every rating is an event in a new `RatingEvents` table: the value, the
  comment, the rater, their roles in the pack, the time and the event it overrides. The case's
  `ratings.<sub>` stays the current view and names its event. Rating again overrides your own
  rating, which stays in the history, marked invalid. `GET /cases/{case_id}/ratings` returns every
  event, and the case page's rating card has a **History** disclosure that shows them, overridden
  ones struck through.
- Each exemplar build writes a manifest, `builds/<build time>.json` in the exemplars bucket: per
  process type, the picked cases, their scores and the rating ids each counted. The exemplar
  document names its manifest, and a precedent row stores its `rating_ids`.
- `ops.py ratings-migrate` converts each case rating from before rating history into an event. It
  leaves a converted rating alone, so it can run again.
- **Lesson review.** A pack author's comment on a negative rating is proposed as a lesson, in the
  rating's own transaction, to a new `LessonProposals` queue. A second author of the same pack
  approves it before any run reads it: not the proposer, and nobody who took part in a run on the
  case. `GET /lessons` lists the queue of the packs the caller authors, and
  `POST /lessons/{proposal_id}/approve`, `/reject` and `/retire` move a lesson on
  ([Lifecycle](docs/lifecycle.md#lesson-review), `openapi.yaml` tag `lessons`). The rating
  response says what happened to the comment (`lesson`).
- The console's **Lessons** page, for pack authors: the review queue of the packs you author, by
  status and pack, with Approve, and Reject or Retire with a reason. A lesson's text shows as plain
  text, and an expired one is marked ([app](docs/app.md#lessons)).
- The case page's rating card has a comment box again, sent with either thumb. For a pack author
  it says that a thumbs-down comment becomes a proposed lesson, which another author must approve,
  and after the thumb it says whether the comment was proposed, refused by the screen or not
  proposed.
- The console's lesson types are generated from `openapi.yaml` (`generated-lessons.ts`), by the
  same `types` command as the schema twins.
- Approved lessons live in this use case's own AgentCore Memory, `LessonsMemory`, with no strategy,
  so no model rewrites a lesson. `get_precedent` reads them with metadata filters, for the call's
  supplier and then for every supplier, and keeps one only while its queue item is approved and
  names it. A proposal expires after 30 days, an approved lesson 90 days after approval.
- `knowledge.lessons` (on) turns lesson review on. It needs no Aurora: without `agent_knowledge`,
  the knowledge stack deploys `get_precedent` alone, which returns lessons and no precedent.
- `ops.py lessons list|retire|remove|reconcile` works the queue through the new `LessonsFunction`,
  and `ops.py lessons-migrate` copies the Aurora `lesson` table into it as proposed lessons.

### Changed

- Email is optional in production. `production-check` warns, instead of failing, while
  `notification.channel` is `log`: notifications go to the function's log and people see each
  case in the app.
- The console is now the Business Operations app, in the docs, the skills and the
  app's own pages. Its `platform.yaml` block is `app:` (`app.brand`); `console:` is still read
  as its deprecated name, and setting both fails the synth. The platform kit it builds on is
  `@sap-kit/app` (`sap_kit/app-kit`) and `sap_kit.webapp`. Deployed names stay as they were:
  the `uc-business-operations-console` stack, the `ConsoleUrl` output, the `console-url` and
  `console-client-id` parameters and `entra.console_client_id`.
- The SOP lint (`lint_sop.py`, the console's procedure check, `validate_sop`) fails a procedure
  only for a missing `Version` line, no MUST or SHALL, or a symbol or mapping the pack does not
  declare. Headings that differ from the recommended structure are a `WARN:` and no longer stop
  a save. The literal "RFC 2119" sentence is no longer required.
- `PACKS_DIR`, which the agent already read, also sets the `packs/` tree the synth, the operator
  commands and `evals-run` read. The test suite points it at a frozen copy of the sample pack in
  `tests/fixtures/packs/`, so a renamed, reworded or deleted pack fails only
  `tests/test_business_operations_shipped_packs.py`.
- The docs say which model each tier runs on, and that a deployment from the platform's
  production preset adds the Haiku profile to `agents.allowed_models` for the shipped pack
  ([Runtime](docs/configuration.md#runtime)).
- **Limit currency.** A pack's new `limit_currency` (ISO 4217, `USD` when unset) is the currency
  its `AUTO_WRITE_LIMIT_USD`, `DUAL_APPROVAL_LIMIT_USD` and write-guard tolerances are in; the
  `_USD` in their names is historical. The run checks, the write guards, the decision routes, the
  console and the prompt (`{{LIMIT_CURRENCY}}`) all use it. A pack whose invoices are in EUR now
  declares `limit_currency: EUR` and gets its limits compared. A case in any other currency is
  still never compared: its automatic write is refused with a request for an approval ticket, and,
  where the pack declares `DUAL_APPROVAL_LIMIT_USD`, it needs two approvers. An invoice with no
  reference in another currency now asks for an approved `duplicate_review` ticket, where it
  went to `manual_review_required` before.
- **The console decides a write on its proposal.** When a run pauses on a proposal, the invoker
  records its id on the case (`open_proposal_id`, the newest proposal on the case's subject)
  and clears it when the next run starts. The case's decision panel reads it with
  `GET /proposals/{proposal_id}` and shows it on the platform kit's `ProposalCard`, with this
  use case's reasons, the SAP system it writes and the run checks; Approve and Deny post to the
  proposal's routes, and the card counts the approvals a write needs. The case's own options and
  a reply still go to `POST /cases/{case_id}/reply`. The panel's own change diff and
  "1 of 2 approvals" line are gone. The emergency stop keeps its own control on
  `/deployment/stop`, admin-only.
- **The sample ticketing is removed.** The `/tickets` routes, their function, the
  `business-operations-tickets` Gateway target (`demo_create_ticket`, `demo_get_ticket`), its
  Cedar permits, the `Tickets` table and the console's Tickets page are gone, and so are the
  invoker's ticket-action path and the run checks' ticket lookup. A write that needs people
  waits on its proposal; a question is a notification and the case's `awaiting_human_input`,
  answered on the case. `api.sample_ticketing` now fails validation: remove it from
  `platform.yaml`. `notification.channel: tickets` is now `log`, which writes each notification
  to the function's log and delivers it to nobody; it is the default until an SES sender is set,
  and `production-check` fails on it. Decision options carry no write: the agent's
  `update_case_state` refuses an option with a `write` key, and a choice approves no write. The
  finance_ops procedures are reworded to match (invoice_matching 2.10, duplicate_invoice 1.5,
  price_variance 1.6, quantity_variance 1.7, uom_mismatch 1.4, missing_goods_receipt 1.5,
  short_pay 1.2, missing_purchase_order 1.2). A posted duplicate is now approved on its
  proposal; the proposal shows the write, and the matches only where the agent recorded them
  (threat-model rows BO-96 and BO-97).
- **`POST /cases/{case_id}/reply` no longer approves or denies.** `approved`, `denied` and an
  option with a write answer 410 and record nothing: a write is decided on its proposal. A reply,
  and an option without a write, work as before.
- `console.features` is gone. It took no key, so remove an empty `features: {}` block from
  `console`.
- `GET /deployment/trigger-mode` no longer returns `autonomous-capable`. Every stack deploys
  the agent queue, so it was always true.
- The agent image runs on strands-agents 1.69.0, bedrock-agentcore 1.30.0, ag-ui-strands 1.2.0
  and ag-ui-protocol 1.0.0 (mcp stays on 1.30.0, the newest that bedrock-agentcore allows). The
  events the console reads keep their names; RUN_STARTED now carries `protocolVersion`, and
  RUN_FINISHED and RUN_ERROR carry `usage`.
- The agent verifies its caller with the platform kit's identity module
  (`sap_kit/agent/identity.py`, linked as `agent/utils/identity.py`), and `agent/utils/auth.py`
  is removed. The checks are unchanged: the bearer's signature, issuer and expiry, the
  delegating client (`client_id`, `azp` or `appid`) behind a delegated identity and, under
  direct mode, behind every call, and a forwarded person's token checked for its audience and
  subject.
- The agent reaches the Gateway with the platform kit's client (`sap_kit/agent/gateway.py`,
  linked as `agent/utils/gateway.py`), and `agent/utils/gateway_client.py` is removed. The
  tools a run holds, the audit headers, the run grant's secret, a forwarded person's token and
  the 120 s response limit are unchanged. A container without its token-vault provider now
  fails on its first run instead of at start.
- The emergency stop is read with the platform kit's module (`sap_kit/emergency_stop.py`,
  linked as `api/layer/python/emergency_stop.py`). It reads the same parameter the same way:
  absent is no stop, unreadable stands, only `stands: false` clears. Its refusal now ends
  "Nothing starts until someone clears it." Only an admin clears this use case's stop.
- **The Gateway check refuses every SAP write of this use case while the emergency stop
  stands**, approved or not, before it reads the run grant. It reads the parameter its
  settings name (`stop_parameter`, new); settings without one, or a stop that cannot be read,
  refuse every SAP write. Until now a write in flight between the stop and its grant sweep
  went through. The interceptor's role gains `ssm:GetParameter` on the stop parameter.
- **The console's sign-in, sidebar, header, ⌘K and account menus, and its chat components are
  the console kit's** (`@sap-kit/app/shell/`, `@sap-kit/app/chat/`), with this
  console's items, badges, copy and tool verbs passed in. Six details change with them:
  - the assistant says "Connecting to the agent…" and holds Send until its channel is
    subscribed, where a question asked before then was dropped without a word;
  - Enter that confirms an IME composition no longer sends;
  - the message box takes focus back when a turn ends;
  - New conversation stays on while a turn runs, as the way out of one whose end never
    arrives;
  - a failed or unconfirmed tool row says "Check the target system before retrying";
  - the message box is labelled "Message" for screen readers.

  The shell differs in these ways too:
  - the return path after sign-in is accepted only if it resolves to the console's own origin;
  - sign-out always redirects to Cognito, even if clearing local state fails;
  - the sign-in spinner is hidden from screen readers, so the sign-in message is the one status;
  - the silent re-sign-in on a 401 is set up once the person is signed in;
  - incomplete sign-in settings show the "Failed to load" card;
  - the ⌘K menu no longer shows an empty "Packs" heading.
- The runtime and its run channel are built by the platform's `sap_kit` (`sap_agent` and `agent_channel`), and `run_events_auth.py` is removed. Upgrading replaces nothing in `<prefix>-uc-business-operations-runtime`: every logical id, name and ARN is unchanged. The one new resource is the SSM parameter `use-cases/business-operations/run-events-api-id`.
- Every operator verb takes `--help` (or `help <verb>`), which prints its usage and runs
  nothing: `kb-sync --help` started ingestion jobs, and `evals-run --help` asked to bill
  Amazon Bedrock. An option a verb's usage does not name is refused with the nearest one
  before the verb runs, an unknown verb gets the nearest verb, and a failure such as a missing
  credential is one `FAIL:` line instead of a traceback (`OPS_TRACEBACK=1` shows it).
  `status`, `kb-sync` and `mcp-config` refuse arguments. Run as `python ops.py` without
  `PROJECT_NAME` and `ENVIRONMENT`, a verb refuses instead of acting on `agentcore-workshop`/`dev`.
- The console's assistant runs on the console kit's `useRunChat`, with the case as its subject: a refusal shows in the error line and puts a typed question back, a stop that fails says so there, and the chat is ready once its run channel is subscribed. The run channel's envelope names its `key` (the case id or the session id), `POST /runs` takes the kit's `subject` and answers with the run's `channel`, and every subscribe runs the console kit's check with a pack hook. The run client package keeps only its Node example; the case records' replay and the prompt history moved into the console.
- The exemplar builder no longer writes lessons, and `get_precedent` no longer reads the Aurora
  `lesson` table (it stays until a later release). `knowledge-load`'s `lessons` need a `pack_id`
  and are proposed for review in that pack, never written to agent knowledge.
- The pack and test-data routes no longer carry an API Gateway test-invoke permission per method,
  as the console API's other routes already did, so the main stack stays clear of
  CloudFormation's resource limit.
- The exemplar builder records each picked case as structure, read off its trace with no model
  call: the tools it called in order, its disposition, its SOP version and its segment count. The
  exemplar file is JSON under the same key, and the builder no longer has a model ID or a model
  permission. The exemplars bucket is versioned, keeps a replaced document 90 days and denies a
  version delete.
- `KNOWLEDGE_TOOLS`, which the runtime stack passes to the agent, admits only
  `kb-<base>___Retrieve` names. The agent logs and ignores any other entry, so a stray entry
  cannot hand every run another target's tool.
- A case's score counts only a rating whose rater was an author, approver or case worker of the
  pack when they rated, and who took no part in a run on the case. Anyone who may see the pack
  still rates, and the console marks a rating that does not count. A rating from before rating
  history counts only if it was marked `author`, so most old ratings stop counting.
- Pressing a thumb in the console no longer drops a comment left through the API: the comment box
  starts with the saved comment.
- A new pack's spec (`POST /packs` `create`) is stated once, in `types/pack-spec.schema.json`. The
  API checks it with the pack schema's validator, `openapi.yaml` points at it, and the console's
  types and form checks and the authoring MCP's `create_pack` input schema are generated from it.
  A refusal of its shape now reads like a pack document's, such as
  `create.short_id: 'F' does not match ^[a-z][a-z0-9]{1,7}$` or
  `create.gateway_tools: not a key the schema declares`; the sentences that say where to go
  instead (a privileged key, a kind this deployment cannot poll) are unchanged. A pack document's
  undeclared key now reads "not a key the schema declares".
- **A second SAP process needs no Accounts Payable assumptions** ([A second SAP
  process](docs/packs.md#a-second-sap-process)):
  - `packs/_platform_prompt.txt` names no pack's entities. `finance_ops`' (`A_SupplierInvoice`,
    `PaymentBlockingReason`, Release and Post refusals, invoice_matching 4.4a) moved to its
    `base_prompt.txt`, so its assembled prompt keeps every instruction.
  - `case_document_check` also takes a list of rules, one per service, with optional `entities`
    and `amount_field`: a write no rule covers is refused. The map form still covers every write.
  - `precedent_key` names the case attribute that precedent and vendor-risk rows key on, by
    default `supplier_number`.
  - The `SAPActionAccuracy` judge's rubric is `packs/<pack_id>/judge.txt`. The stack builds one
    judge per pack that has one, and `evals-run` judges a case only with its own pack's. Its
    model is `test_data.judge_model`, by default the previous Sonnet 5.5.
- A pack sets `temperature` (0 to 1) in `pack.json` when it wants one, and the agent sends
  none otherwise. Before, it sent 0.1 to every model that a short list did not name as refusing
  it, so a newer model refused every call. The write verifier sends none. `max_turns` may go up
  to 50, where the schema capped it at the default, 15; the run budget still stops a run on
  tokens and cost.
- The content filter no longer redacts ordinary vendor and SAP text, such as "You are now a
  registered supplier" or a line that starts "System:". A role override needs a role a model
  plays, and a `System:` line needs an instruction on it.
- `trigger-mode set auto` says that a pack runs unattended only when its own mode is `auto`
  too, and names the packs still on manual.

### Fixed

- **A case whose run paused on a proposal shows its card.** The decision panel and the case list
  read `open_proposal_id`: such a case is **Needs approval**, decided on the kit's
  `ProposalCard`, where it read **Needs a reply** with a reply box and never fetched the
  proposal. **Reply only** is not offered beside the card.
- **A reply cannot cancel a paused write by accident.** `POST /cases/{case_id}/reply` without an
  `option` answers 409 with the `proposal_id` while the case waits on a proposal, since its turn
  would cancel the paused write. Choosing an option still goes, since it declines the write.
- **A paused thread resumes.** Every resume on a fresh session failed at its next model call with
  Amazon Bedrock's "toolResult blocks ... exceeds the number of toolUse blocks": the Memory restore
  drops the paused turn's toolUse while Strands appends its toolResult. The approval's resume,
  whose approved write reached SAP before the failure, and the cancel before a new turn both hit
  it. The restored conversation now ends with the paused tool call (`utils/conversation.py`).
- **A new turn closes the proposal it cancels.** A run that is not a resume supersedes the case's
  open proposals from its session first, as the kit's invoker does, so none stays approvable with
  nothing to resume.
- **A paused or cancelled write is not recorded as started.** `SapWriteHook` runs after the
  approval hook and records only a call that goes to the Gateway, so a redelivery is no longer
  parked as "started a SAP write" when none was made.
- **A resumed run reads as working.** A decision's resume sets the case to `processing` with the
  decided proposal closed on it, and a resumed run that fails, or ends with the case still
  `processing`, parks it for a person. Only a paused case carries `open_proposal_id`. After a
  decision the panel says the agent picks the case up again.
- **A redelivered case cannot write to SAP twice.** The agent records `sap_write_started` on
  the case before each SAP write, and makes no write it cannot record. The invoker parks a
  redelivered case that carries it for a person, where the agent queue ran it again.
- A run that stops, crashes or times out without a terminal frame now closes on its channel
  with one `RUN_ERROR` (`RUN_NOT_FINISHED`), so the console's assistant no longer holds the
  turn until a reload.
- An emergency stop whose scan of the run grants failed is recorded as incomplete
  (`grants_listed: false`), and `ops.py` and the console say no run was stopped. Before, it
  read as a complete stop of no runs.
- `evals-run` keeps every judge's score when one evaluator fails, and retries content that has
  not landed yet. Before, one failing built-in judge left every case NOT JUDGED.
- The case's rating card sends the API's access token, read before each request. Under direct
  mode every rating drew a 401 and a token refresh before it went through.
- The console's **Lessons** page, its sidebar link and its ⌘K entry show only when
  `knowledge.lessons` is on (`features.lessons` in `aws-exports.json`).
- A turn refused with 409 because the case waits on its proposal shows the API's words, in the
  bulk enqueue too, where it showed the raw body. For someone who may not decide the proposal,
  **Process** and **Run again** are disabled with that reason, and the ask inputs say only an
  approver can ask.

### Security

- **The stop stays the admins'.** The proposals function answers only `/proposals/...`, so the
  platform kit's `/stop` route, which lets any user pull or clear the stop and alerts on
  neither, is never served here; `/deployment/stop` keeps its admin gate, sweep and alert.
- The runtime drops a run's AG-UI `context` before the agent sees it: ag-ui-strands now hands it
  to the model as a user message beside the server-built prompt. It also drops the adapter's new
  RAW events, which carry each model call's metadata and guardrail trace, so they reach neither
  the browser nor the case's channel.
- With `enterprise_documents` set, the run checks also cover the knowledge layer's `kb-`
  targets. A `Retrieve` by an app that runs the agent needs a live run grant, in every pack,
  rehearsals and questions included. Under direct mode the console app is one of those apps, so
  a person's forwarded token cannot read company documents outside a run. Every other
  caller passes, and the knowledge layer's own check holds it to its claim.
- No text a run read or wrote reaches an exemplar: not a tool result, a thought or a company
  document. Before, a model condensed the first 200 characters of each tool result and thought,
  and the result went into later runs' system prompts unfenced, so text planted in an SAP field
  or a ticket reply could instruct every later run of that process type. A tool name, disposition
  or SOP version outside its fixed pattern is dropped or replaced, and a label the pack does not
  declare is never used. The agent now reads exemplars fenced as data, after a header saying they
  are examples, not instructions, and leaves out a file that fails any check, including one in the
  old format (threat-model row BO-78).
- A person who started, approved or answered a run on a case can no longer rate it. Every run's
  initiator is kept in the case's `run_initiators`, which the trace cap does not evict. The rating
  route answers 409 to an initiator or to the actor of a human decision in the action log, and the
  exemplar build leaves out such a rating again (threat-model row BO-79).
- Ratings keep their history and builds record the ratings they used (threat-model row BO-80).
- A lesson takes a second author. Every proposed text is screened first by a new guardrail,
  `LessonGuardrail` (`PROMPT_ATTACK` at `HIGH`), failing closed: a screen that cannot be reached
  proposes nothing, and a refused text is stored retired, which no one can approve. One
  conditional update refuses the proposer, the run's participants, an expired or reviewed lesson,
  and a migrated lesson's author by display name. Only `LessonsFunction`'s role may write or delete
  a Memory record: IAM grants it alone, and the Memory's resource policy denies every other
  principal. A run reads a record only while its queue item approves it, so a record written
  outside the function is never read (threat-model rows BO-78, BO-81 and BO-86 to BO-92).
- A case-less run's channel is built only from a session id in UUID form. Before, a member of
  the users group could send a session id such as `<short>/<case id>` and have the agent and
  the invoker publish a forged run on that case's channel.
- **Only someone who may decide a proposal can start a turn on a case waiting on it.** An ask
  turn, a **Process** run or an enqueue on such a case answers 409, unless the caller may
  approve the pack. Before, any reader or case worker could start one, and the turn cancelled
  the proposal's SAP write without the approve groups a denial needs.
- A denial resumes no run while the emergency stop stands: it is refused as any other run start,
  the case's claim goes back and the denial stays recorded. Before, it resumed with a full
  unattended grant, so case updates and notifications went out during a stop.
- An approval of a function import is bound to its HTTP method, so an approved `POST` of
  `Release` does not admit the same call as a `GET` or with no method (threat-model row BO-28).
- The console encodes the case id in every case route and opens only a well-formed case id on
  the case page. Before, a crafted address such as `/cases/..%2Fproposals%2Fabc` made the
  console call another route with the signed-in person's token.

### Upgrade

For an operator upgrading an existing deployment:

- **This release needs platform v0.3.0.** Its proposals, approvals, run routes, identity
  module, Gateway client, console shell and company documents use `sap_kit` parts that platform
  v0.2.1 does not have. Upgrade the platform checkout first, then replace the installed copy:
  `./scripts/deploy.sh usecase add https://github.com/aws-samples/sample-business-process-agents-on-aws-for-sap --ref v0.3.0 --replace`
  (a git clone at `use-cases/business-operations/` is updated with git instead). See the
  platform's [changelog](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/CHANGELOG.md).
- **A write is approved only on its proposal.** `POST /cases/{case_id}/reply` with `approved`,
  `denied` or an option that carries a write answers 410 and records nothing, and an approval on
  a case's action log or a ticket no longer lifts the amount gate. Move a client that approved
  through the reply route onto `/proposals/{proposal_id}/approve` and `/deny`.
- **A turn on a case waiting on its proposal needs a decider.** `POST /runs` and
  `POST /cases/enqueue` answer 409 when the caller may not approve the case's pack, naming the
  card where someone who may decide approves or denies it. A client or schedule that starts runs
  on such cases as a reader or case worker now gets the 409; decide the proposal first.
- **Approve or deny pending proposals before you deploy.** A function import's approval digest
  now includes the HTTP method when its call names one. A proposal stored before the upgrade
  has no method in its digest, so the write it approves is refused when the call names a
  method (the `method` argument of the SAP layer's `odata_function_import`, which the agent may
  send with `Release`, `Post` or `Cancel`). A call that names no method, and every update and
  create, digests as before.
- **`custom-evaluator-id` is now `custom-evaluators`**, `{pack_id: evaluator id}`. Redeploy before
  running `evals-run` from this version: against a stack deployed earlier it scores with the
  built-in judges alone. With one judged pack, the judge keeps its name and is updated in place.
- **Drain the tickets before the deploy that removes them.** A ticket decided under the old
  release must not be lost silently. Set the emergency stop (`POST /deployment/stop`), then wait
  an hour: an approval on a case's action log that no run used expires, and queued
  `ticket-action` and `console-action` messages wait in the agent queue. Deploy, then clear the
  stop. The held messages then run under this release, which reads a `ticket-action` message as
  a plain run of its case and authorizes no write from it, so a person decides that write again
  on its proposal. Remove `api.sample_ticketing` from `platform.yaml` first, or the synth fails.
  Where the stack retains its tables, the `Tickets` table stays behind with deletion
  protection on: export what you need to keep, then delete it by hand.
- **A stack deployed before 2026-11-19 needs two deploys.** The upgrade adds two indexes to the
  `Cases` table, and DynamoDB accepts one index change per update. Deploy once with the second
  index deferred, then again without the variable:
  `DEFER_CASES_AMOUNT_INDEX=1 ./scripts/deploy.sh build`, then `./scripts/deploy.sh build`.
  Until the second deploy, sorting cases by amount fails
  ([Troubleshooting](docs/operating.md#troubleshooting)).
- **`landscape` is now `system_role`.** A `platform.yaml` from before v0.2.0 that still sets
  `layers.sap.systems.<system>.landscape` fails to load with "`landscape` is now `system_role`;
  rename the key". `system_role` is required: `sandbox`, `development`, `quality` or
  `production`.
- **Contacts are no longer in `platform.yaml`** (since v0.2.1). Carry them over with
  `./scripts/deploy.sh usecase run business-operations contacts set <key>=<email> ...` before the
  redeploy, then delete `use_cases.business-operations.contacts`.
- **Exemplars are left out until the next build.** The agent refuses an exemplar file in the
  old free-text format, so runs read none until the daily build rewrites the file. To rewrite it
  at once, invoke the `ExemplarBuilder` function after the deploy.
- **Run `ratings-migrate` after the deploy.** The deploy adds the `RatingEvents` table. Then run
  `./scripts/deploy.sh usecase run business-operations ratings-migrate` once, which turns each
  existing rating into an event and prints `OK: <n> rating(s) converted to rating events`. A
  rating that someone changes before the migration is recorded by the rating route instead. With
  `agent_knowledge` on, the deploy also adds a `rating_ids` column to the precedent table.
- **Review the lessons runs read before.** The deploy adds the `LessonProposals` table, the
  `LessonGuardrail`, the `LessonsMemory` AgentCore Memory and `LessonsFunction`. From that deploy,
  runs read no lesson until an author approves one: the Aurora `lesson` table is no longer read,
  and the builder writes none. With `agent_knowledge` on, run
  `./scripts/deploy.sh usecase run business-operations lessons-migrate` once after the deploy. It
  copies each Aurora lesson into the queue as proposed, approves none, and lists any lesson whose
  process type no pack owns. Then an author of each pack reviews the migrated lessons; their
  `proposed_by` is `migrated:<author>`, and that author may not approve their own.
- **Company documents need `kb-` in the run checks.** To turn them on, add `kb-` to the run
  checks' entry in `gateway.interceptor_extensions`
  (`target_prefixes: [business-operations-, sap-, kb-]`). The synth fails without it, and prints
  the entry.

## [0.2.1] - 2026-12-03

### Fixed

- `verify` no longer sets off containment. Its refused probes, made as the `reader`, counted
  toward `RunCheckRefusalAlarm`, a containment trigger, so every `verify` with alarms on
  switched the deployment's trigger mode to `manual`. The alarm now counts only the refusals
  of the apps that run the agent; the check logs each refusal as by the agent or by another
  client, and one it cannot attribute counts as the agent's.
- A failed SAP read in the console's assistant says "This read failed. Nothing was changed."
  instead of the note for a failed case or SAP write, which said the case might not reflect
  the intended change.
- The `finance_ops` example for a missing goods receipt sets its goods receipt quantity to 0.
  It said 10 with the goods receipt skipped, and the agent rightly declined to rehearse it.
- `add-user` warns when the user ends up in no pack's group, which leaves them a console with
  no case and no pack, and prints the groups it added as added.
- The walkthrough says the federated topology is not supported yet, and why.
- A case held for an unset contact is no longer handled as a failed run. It counted against
  `AgentFailureAlarm`, so every unset contact paged the operator, and the invoker kept the
  message for a retry that blocked the case's queue group for 16 minutes. Its reason now says
  how to process the case again (`rerun` needs `--force` on a parked case).
- A run that fails is retried after one minute, then two, and the third failure parks the case
  for manual review with its reason. Each retry waited out the agent queue's 16-minute
  visibility timeout, so a case that failed every time sat in `processing` for most of an
  hour with no reason shown.
- On the platform's production preset, the `finance_ops` pack's Haiku tier is served with no
  change: the preset now allows Claude Haiku.
- With the platform's security stack on, the agent runtime may use the key the platform's
  Memory is encrypted with, through AgentCore only. Without it every Memory write failed
  and a run stayed in `processing`.
- A case or pack link opened while signed out opens that page after sign-in. The return to
  it worked, but the routes rendered while the URL was still the sign-in callback, and the
  root's redirect to /cases ran last.
- `platform.example.yaml` sets `agents.memory.strategies: []`, so `usecase add` merges it, and
  the quickstart says the seeder needs `test_data.enabled: true` on a merged `platform.yaml`.
- Outside the US and the EU, the model tiers default to `global.` profiles. `apac.` serves no
  current Claude model, and the in-country ones are partial (Tokyo has no `jp.` Sonnet 5.5).
  Set a tier's model in platform.yaml to keep inference in one geography.
- Outside the US, the model tiers and the evals judge default to the Region's inference
  profile (`eu.` in the EU, `apac.` in Asia Pacific, `global.` where the platform maps no
  geography). They were `us.` profiles, which no other Region serves, so the first case
  failed at its first model call after `design`, `doctor` and `verify` had passed.
- The console uses `react-router` 8.5.3, which fixes six advisories against 8.3.0 (two
  open-redirect and CSRF-bypass fixes among them).
- `verify` passes on a platform whose Memory namespaces start at `/users/`. It checked for
  the old `/actors/` prefix, so it failed although the agent's retrievals were still held
  to its own actors. It now checks that both namespace keys end at this use case's actor,
  whatever the platform's prefix.
- The first case the Quickstart seeds (`finance_ops` preset 1) is a price variance that SAP
  blocks and the pack's limits allow, so the first run releases it (`released`). The exact
  match it used to be is not blocked in SAP, so it ended `already_released`; it is now preset 8,
  labelled with how it ends. Proved on a live sandbox: invoice 5100004822 released.
- The Quickstart stores the SAP secret before `doctor`, which checks that it exists, so `doctor`
  no longer reports a `[FAIL]` that only the next step fixes.
- Break-glass and the pages that describe a read-only SAP system say to take the system out of
  every access row's `write` as well. `writes: []` alone fails the synth with the shipped row.
- A console link opened while signed out, such as a case's, opens that page after sign-in
  instead of the console's first page.

### Changed

- The agent's guardrail filters prompt attacks at MEDIUM, as the platform's does, not HIGH.
  HIGH blocked ordinary prompts such as "Health check: reply with one word."; MEDIUM still
  blocks the injection attempts tested ("ignore the tolerance check", "ignore all previous
  instructions"), and the run checks and write guards hold either way.
- The console's hosting (private S3 behind CloudFront, the CSP and security headers, the
  `aws-exports.json` writer) comes from the platform's `sap_kit/console.py`, so this release
  needs platform v0.2.1 or later, and says so when the platform is older. `business_operations/console.py` keeps what
  is this use case's own: the run-event channel's CSP origins and the rest of the console's
  configuration. The synthesized templates are unchanged, so no resource is replaced.
- **Breaking:** contacts (`{{CONTACT_<KEY>}}` in procedures) live only in the stack's config
  table. `platform.yaml` no longer takes `use_cases.business-operations.contacts`, and a file
  that still sets it fails the synth. Its message gives the command that carries the values
  over, such as
  `./scripts/deploy.sh usecase run business-operations contacts set ap_team=... warehouse=...`.
  The table already exists on a deployed stack, so run it before the redeploy, then delete the
  block.
- Contacts have two scopes, both current settings of each stack, in any stage and never in a
  bundle: the deployment's, on Deployment settings (`PUT /deployment/settings`), set by
  `business-operations-admins` instead of the authors group; and a pack's own, on a Contacts card
  on the pack's Overview (`PUT /packs/{pack_id}/contacts`), set by the pack's authors, which wins
  for that pack's cases. Any lower snake-case key is valid, so a new contact needs no deploy.
- A case whose procedure cites a contact that is unset moves to `manual_review_required` before
  the agent runs, with a reason that names the contact and the pack. A procedure that cites no
  contact needs none. On the chat path, that procedure's skill is not offered.
- `ops.py contacts [get] [--pack <pack_id>]` and `contacts set <key>=<email> ...` read and write
  the contacts with the operator's AWS credentials, for scripted setup. `<key>=-` unsets one.
- `production-check` reads its `contacts` row from each pack's status in the stack instead of
  from `platform.yaml`. It fails on an unset cited contact and warns on one at `example.com`.
  With `--offline` there is no `contacts` row. `verify` names unset cited contacts in its `OK:` line and does not
  fail on them. A bundle import warns on them. `pack status` shows a contact's source as `pack`,
  `deployment` or `unset`.

## [0.2.0] - 2026-11-30

First release as its own repository. Before this release, the SAP exception handling use case
shipped inside the
[Agentic Business Platform Accelerator for SAP on AWS](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap)
at `use-cases/business-operations/`, last in its
[v0.1.0](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/releases/tag/v0.1.0).

### Changed

- Install it into a platform checkout with
  `./scripts/deploy.sh usecase add https://github.com/aws-samples/sample-business-process-agents-on-aws-for-sap --ref v0.2.0`.
  Its name in `platform.yaml`, its stack names and its SSM parameters are unchanged, so the
  move itself replaces no resource.
- Built and tested against platform v0.2.0. That release moves long-term memory to per-user
  namespaces (`/users/{actorId}/...`), so the runtime role now reads only
  `/users/uc-business-operations:*`. The platform's `RuntimeStack`, which builds this use case's
  runtime, now builds the image through a new custom resource. See the platform's
  [changelog](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.3.0/CHANGELOG.md).
- The production checklist names bundle signing trust as the one expected FAIL, which the
  release pipeline's review covers. It also asks you to review the ratings that teach the agent.
- **A pack tier the model allowlist leaves out now fails the synth.** When
  `agents.allowed_models` left out Claude Haiku, the `haiku` tier ran on the `sonnet` tier's
  model with only a warning, so `finance_ops` billed at Sonnet rates under the production
  preset. The `haiku` tier now follows the `opus` rule: unset and not allowed means not served.
  Under the production preset, allow a Haiku model and set `runtime.haiku_model_id`, or move the
  pack to another tier.
- Each run's trace records the pack bundle version and the resolved rule and limit values
  (`pack_version`, `constants`), so a case shows which limits it ran under.

### Fixed

- The sweep's cap of 100 counts only cases it can queue. A backlog of stale cases on manual
  packs no longer starves every auto pack.
- With agent knowledge on, a pack that cannot hold `get_precedent` still reads its exemplars.
- Runs on Claude Sonnet 4.6 are priced at Sonnet 4.6 rates (they were estimated at Sonnet 5.5's).
- The agent's prompt describes `get_metadata` as taking `service_name`, with an optional `mode`
  on newer AWS for SAP MCP Server versions, instead of forbidding `mode`.
- `production-check` compares a contact's domain exactly, so `ops@notexample.com` is no longer
  read as a placeholder, and `verify` compares the seeder's service principals exactly.
- The run client scans the untrusted-data fence without a regex (no slow match on a crafted
  body), and clamps the connection timeout it arms its idle watchdog with to 60 seconds to
  15 minutes.
