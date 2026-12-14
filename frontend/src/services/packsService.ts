// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { PackDocument, PackStatuses, PackWritten } from "@/types/generated-api"
import type { PackSpec } from "@/types/generated-pack-spec"

type PackStatus = PackStatuses["packs"][number]

/**
 * `/packs` and `/packs/{pack_id}`: the pack document itself, read whole and changed by part.
 *
 * Every write goes to the pack composer, the only writer, so each is a new version of the
 * pack in a development stack, and a quality or production stack refuses it. What a caller
 * may change is the server's decision (`pack_tiers.check_patch`); `GET /registry` `access`
 * says it in advance for badges and disabled controls.
 */

/** The five parts of a pack (docs/packs.md, Pack parts). */
export type PackPart = "intake" | "procedures" | "controls" | "agent_configuration" | "evaluations"

export const PACK_PARTS: readonly PackPart[] = [
  "intake",
  "procedures",
  "controls",
  "agent_configuration",
  "evaluations",
]

export async function fetchPack(packId: string, token: string): Promise<PackDocument> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}`,
    { token },
    "Could not read the pack",
    readApiError
  )
}

/** The keys of a pack document that belong to one part, in document order. */
export function keysOfPart(doc: Pick<PackDocument, "pack" | "parts">, part: PackPart): string[] {
  return Object.keys(doc.pack).filter(k => doc.parts[k] === part)
}

/** What the create form collects: `types/pack-spec.schema.json`, which the API enforces. */
export type { PackAttributeSpec, PackSpec } from "@/types/generated-pack-spec"

/**
 * `POST /packs`: mint a pack. It is born incomplete, every SAP value a survey marker, so
 * nothing polls it and no process type routes to it until someone completes it with SAP values. Its
 * rules are live and its content is editable at once. `pack_id` cannot change afterwards;
 * an id already published is a 409.
 */
export async function createPack(
  packId: string,
  spec: PackSpec,
  token: string
): Promise<PackWritten> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs`,
    { token, method: "POST", body: { pack_id: packId, create: spec } },
    "Could not create the pack",
    readApiError
  )
}

/** A patch: top-level keys of the document (rule values as `constants`), or the base prompt. */
export interface PackPatch {
  pack?: Record<string, unknown>
  base_prompt?: string
}

/**
 * `PATCH /packs/{pack_id}`. `expectedVersion` is the version the content was read at: the API
 * answers 409, and writes nothing, when someone else saved the pack since.
 */
export async function patchPack(
  packId: string,
  patch: PackPatch,
  token: string,
  expectedVersion?: number | null
): Promise<PackWritten> {
  const { apiUrl } = await getConfig()
  const expected = expectedVersion == null ? {} : { expected_version: expectedVersion }
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}`,
    { token, method: "PATCH", body: { ...patch, ...expected } },
    "Could not save the pack",
    readApiError
  )
}

/**
 * `GET /packs/{pack_id}/base_prompt`: the general instructions, with the version read. Not in
 * `GET /registry`, since a prompt is agent instructions rather than UI data.
 */
export async function fetchBasePrompt(
  packId: string,
  token: string
): Promise<{ text: string; version: number | null }> {
  const { apiUrl } = await getConfig()
  const body = await apiFetch<{ base_prompt?: string; version?: number | null }>(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/base_prompt`,
    { token },
    "Could not read the general instructions",
    readApiError
  )
  return { text: body.base_prompt ?? "", version: body.version ?? null }
}

export async function fetchPackStatus(token: string): Promise<PackStatus[]> {
  const { apiUrl } = await getConfig()
  const body = await apiFetch<PackStatuses>(
    `${apiUrl}/packs/status`,
    { token },
    "Could not read pack status",
    readApiError
  )
  return body.packs
}
