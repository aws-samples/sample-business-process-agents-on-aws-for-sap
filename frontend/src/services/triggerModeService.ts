// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type {
  DeploymentTriggerMode,
  DeploymentTriggerModeSaved,
  PackTriggerMode,
  PackTriggerModeSaved,
} from "@/types/generated-api"

/** The two the API accepts. `null` is "never set", which reads as manual. */
export type TriggerMode = PackTriggerMode["effective"]

/**
 * Trigger mode: whether a new case is queued for the agent without a person.
 *
 * Two trigger modes. `/deployment/trigger-mode` is the deployment's, which containment and break glass
 * turn to manual; `/packs/{pack_id}/trigger-mode` is one per pack. An unattended producer queues
 * a case only when both read `auto`, and an unset pack is `manual`. Admins only, and every
 * change alerts the operations topic.
 */

export async function fetchDeploymentTriggerMode(token: string): Promise<DeploymentTriggerMode> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/trigger-mode`,
    { token },
    "Could not read the trigger mode",
    readApiError
  )
}

export async function saveDeploymentTriggerMode(
  mode: TriggerMode,
  token: string
): Promise<DeploymentTriggerModeSaved> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/trigger-mode`,
    { token, method: "PUT", body: { "trigger-mode": mode } },
    "Could not change the trigger mode",
    readApiError
  )
}

export async function fetchPackTriggerMode(
  packId: string,
  token: string
): Promise<PackTriggerMode> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/trigger-mode`,
    { token },
    "Could not read the pack's trigger mode",
    readApiError
  )
}

export async function savePackTriggerMode(
  packId: string,
  mode: TriggerMode,
  token: string
): Promise<PackTriggerModeSaved> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/trigger-mode`,
    { token, method: "PUT", body: { "trigger-mode": mode } },
    "Could not change the pack's trigger mode",
    readApiError
  )
}
