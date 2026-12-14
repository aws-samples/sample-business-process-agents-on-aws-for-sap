<!-- Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# `@business-operations/run-client`

A Node example that starts a run of the business process agent and follows it to the end, with
no browser and no dependencies. The run protocol it uses is the app kit's
(`sap_kit/app-kit/run/`): `subscribeRunEvents` (the `aws-appsync-event-ws` handshake,
subscribe, keepalive watchdog and reconnect) and `RunFollower` (duplicate removal by `seq`,
buffering of frames that arrive out of order, one projection per key). The browser app uses the
same modules.

The REST side of the contract is deliberately not wrapped, because it is a few `fetch` calls.
They are described in the use case's `openapi.yaml` (`use-cases/business-operations/openapi.yaml`).

## Contents

| File | What it is |
|------|------------|
| `examples/follow-run.ts` | Starts a run over `POST /runs` and follows it on its channel. Imports the kit's `run/` source by a relative path, so bare Node runs it. |
| `examples/follow-run.test.ts` | Its test: the options parser and the frame rendering. |

## Usage

Each envelope on the channel is `{key, runId, seq, event}`. A **key** is what a run publishes
under: the case id, on `/runs/<short_id>/<case_id>`, or the run's session id, on
`/runs/<session_id>`, when there is no case. The subscribe check admits
`/runs/<short_id>/<case_id>` and `/runs/<short_id>/*` only for a pack the caller may see, and
refuses `/runs/*` and a bare `/runs/<case_id>`.

A run is a question unless it says otherwise. `--process` sends `intent: "process"`, which runs
the case's standard operating procedure (SOP) and may write to SAP. Without `--process`, the
agent reads and answers, and changes nothing:

```bash
node use-cases/business-operations/packages/run-client/examples/follow-run.ts --help
```

The example needs **Node 22.18 or later**, which runs TypeScript sources directly. Do not use
`enum` or constructor parameter properties in it, because Node's type stripping rejects both.
The Business Operations app needs Node 20.19+, 22.12+ or 24 ([frontend/README.md](../../frontend/README.md)).

## Tests

```bash
cd use-cases/business-operations/frontend && npx vitest --run ../packages
```

## Internals

The run-event channel, its delivery guarantees and the envelope format are in
[docs/reference/runtime.md](../../docs/reference/runtime.md).
