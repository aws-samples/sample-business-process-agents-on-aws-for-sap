// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { PackSops, SopChecked, SopDocument, SopSaved } from "@/types/generated-api"

/**
 * `/packs/{pack_id}/sops`: a pack's SOPs, each addressed by the process type that maps to it.
 *
 * A save has the pack composer write the SOP, which the next run reads at once, and starts
 * the ingestion job that re-indexes SOP search. In a development stack each save is a new
 * version of the pack. An alias reads the file it aliases and refuses a write with a 409
 * naming that type, so one file never has two write paths.
 */

const id = encodeURIComponent

export async function fetchPackSops(packId: string, token: string): Promise<PackSops> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${id(packId)}/sops`,
    { token },
    "Could not list the SOPs",
    readApiError
  )
}

export async function fetchSop(
  packId: string,
  processType: string,
  token: string
): Promise<SopDocument> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${id(packId)}/sops/${id(processType)}`,
    { token },
    "Could not open the SOP",
    readApiError
  )
}

/**
 * `PUT /packs/{pack_id}/sops/{process_type}`. `expectedVersion` is the `pack_version` the
 * text was read at: the API answers 409, and writes nothing, when someone saved the pack since.
 */
export async function saveSop(
  packId: string,
  processType: string,
  content: string,
  token: string,
  expectedVersion?: number | null
): Promise<SopSaved> {
  const { apiUrl } = await getConfig()
  const expected = expectedVersion == null ? {} : { expected_version: expectedVersion }
  return apiFetch(
    `${apiUrl}/packs/${id(packId)}/sops/${id(processType)}`,
    { token, method: "PUT", body: { content, ...expected } },
    "Could not save the SOP",
    readApiError
  )
}

/**
 * `POST /packs/{pack_id}/sops/{process_type}/check`: every refusal a save would give comes
 * back the same way (thrown), then the check's findings. Nothing is written.
 */
export async function checkSop(
  packId: string,
  processType: string,
  content: string,
  token: string
): Promise<SopChecked> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${id(packId)}/sops/${id(processType)}/check`,
    { token, method: "POST", body: { content } },
    "Could not check the SOP",
    readApiError
  )
}
