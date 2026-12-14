// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { PackRules } from "@/types/generated-api"

/**
 * `GET /packs/{pack_id}/rules`: the values the pack's SOPs cite by name, as this stack
 * resolves them. A rule is pack content: it changes with `PATCH /packs/{pack_id}` (`pack.constants`)
 * and reaches every stack the version does. The two write limits are Controls, not rules.
 */

export async function fetchRules(packId: string, token: string): Promise<PackRules> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/rules`,
    { token },
    "Could not read the rules",
    readApiError
  )
}
