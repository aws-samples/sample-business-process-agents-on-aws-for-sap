# Contributing Guidelines

Thank you for your interest in contributing to Business Process Agents on AWS for SAP. Whether
it's a bug report, new feature, correction, or additional documentation, we greatly value
feedback and contributions from our community.

This repository is a use case of the
[Agentic Business Platform Accelerator for SAP on AWS](https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap).
A change to the platform itself, its SAP layer or `sap_kit` belongs in that repository.

## Reporting Bugs/Feature Requests

When filing an issue, please check existing open and recently closed issues to make sure
somebody else hasn't already reported it. Please include as much information as you can:

- A reproducible test case or series of steps
- The version of this repository and of the platform (`PLATFORM_REF`) you used
- Any modifications you've made relevant to the bug
- Anything unusual about your environment or deployment

## Contributing via Pull Requests

Before sending a pull request, please ensure that:

1. You are working against the latest source on the `main` branch.
2. You check existing open and recently merged pull requests to make sure someone else hasn't
   addressed the problem already.
3. One pull request addresses one scoped task. Open a separate issue for anything else you
   notice.

To send a pull request:

1. Create a branch from `main` named for the change (`fix/...`, `feat/...`, `ci/...`,
   `chore/...`).
2. Install this repository into a platform checkout, as [Development](README.md#development)
   describes, and make the change there.
3. Run the checks CI runs (`.github/workflows/ci.yml`): the use case's tests, the synth parity
   check, the platform's docs and structure checks, the agent's tests, and the Business Operations app's tests
   and build.
4. Commit with a [Conventional Commits](https://www.conventionalcommits.org/) message: an
   imperative subject, and a body that explains what changed and why.
5. Push and open a pull request. Fix any CI failure and answer the review.

## Security

Do not commit account IDs, tenant or client IDs, endpoints, credentials, or any
customer-identifying values. Use documentation placeholders (`111122223333`,
`<your-tenant-id>`).

If you discover a potential security issue in this project, notify AWS/Amazon Security through
the [vulnerability reporting page](https://aws.amazon.com/security/vulnerability-reporting/).
Do **not** create a public GitHub issue. See [SECURITY.md](SECURITY.md).

## Licensing

See the [LICENSE](LICENSE) and [NOTICE](NOTICE) files for this project's licensing. We will ask
you to confirm the licensing of your contribution.
