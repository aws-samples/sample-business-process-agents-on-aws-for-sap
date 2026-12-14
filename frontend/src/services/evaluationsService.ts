// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { ExampleCaseSaved, PackEvaluations } from "@/types/generated-api"

export type ExampleCase = PackEvaluations["example_cases"][number]
export type ExpectedOutcome = ExampleCase["expected"]["outcome"]
export type CaseResult = NonNullable<NonNullable<PackEvaluations["last_run"]>["results"]>[string]

/**
 * `/packs/{pack_id}/evaluations`: the pack's example cases (`evals.json`) and the last run
 * published for it. An example case is content: a save is the pack's next version, in
 * development, for the pack's authors. Starting a run is not served yet; `run_refusal` names
 * the command that does.
 */

export async function fetchEvaluations(packId: string, token: string): Promise<PackEvaluations> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/evaluations`,
    { token },
    "Could not read the evaluations",
    readApiError
  )
}

export type ExampleCaseBody = Omit<ExampleCase, "test_id" | "group">

/** Add or replace one example case. `409` when the pack moved past `expectedVersion`. */
export async function saveExampleCase(
  packId: string,
  testId: string,
  body: ExampleCaseBody,
  token: string,
  expectedVersion?: number | null
): Promise<ExampleCaseSaved> {
  const { apiUrl } = await getConfig()
  const expected = expectedVersion == null ? {} : { expected_version: expectedVersion }
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/evaluations/${encodeURIComponent(testId)}`,
    { token, method: "PUT", body: { case: body, ...expected } },
    "Could not save the example case",
    readApiError
  )
}
