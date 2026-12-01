# Changelog

All notable changes to Business Process Agents on AWS for SAP are recorded here. Versions stay
on 0.x while it is a sample in preview.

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
  [changelog](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap/blob/v0.2.0/CHANGELOG.md).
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
