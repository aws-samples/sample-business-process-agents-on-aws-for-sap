# Changelog

All notable changes to Business Process Agents on AWS for SAP are recorded here. Versions stay
on 0.x while it is a sample in preview.

## [Unreleased]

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
  [changelog](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.2.1/CHANGELOG.md).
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
