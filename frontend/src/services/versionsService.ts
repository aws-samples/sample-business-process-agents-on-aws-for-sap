// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { PackVersion, PackVersionDocument, PackVersions } from "@/types/generated-api"

export type { PackVersion, PackVersionDocument }
export type VersionOrigin = NonNullable<PackVersion["origin"]>

/**
 * `GET /packs/{pack_id}/versions` and `/versions/{version}`: the versions this stack stores of
 * a pack, newest first, and one version's document. Read only, in every stack.
 */

export async function fetchPackVersions(
  packId: string,
  token: string,
  nextToken?: string | null
): Promise<PackVersions> {
  const { apiUrl } = await getConfig()
  const query = nextToken ? `?next_token=${encodeURIComponent(nextToken)}` : ""
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/versions` + query,
    { token },
    "Could not read the pack's versions",
    readApiError
  )
}

export async function fetchPackVersion(
  packId: string,
  version: number,
  token: string
): Promise<PackVersionDocument> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/versions/${version}`,
    { token },
    `Could not read version ${version}`,
    readApiError
  )
}
