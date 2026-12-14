// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type {
  ContactsSaved,
  DeploymentSettings,
  DeploymentStop,
  DeploymentStopped,
  PackContacts,
} from "@/types/generated-api"

export type { DeploymentStop }

/**
 * `/deployment/settings`: what applies to every pack in this stack. The contact addresses
 * the SOPs name by role (`{{CONTACT_<KEY>}}`), and the facts of the deployment: its mode and
 * each SAP system's role. Not in `aws-exports.json`, which anyone can fetch.
 *
 * Distinct from `lib/config`'s `getConfig()`, which reads the deploy-time app config.
 */

/** A contact's key as stored and saved (`ap_team`), from its placeholder (`CONTACT_AP_TEAM`). */
export const contactKey = (symbol: string) => symbol.replace(/^CONTACT_/, "").toLowerCase()

/** Any lower snake-case key is a contact: a procedure names one by citing it. */
export const CONTACT_KEY = /^[a-z][a-z0-9_]*$/

/** Ends a standing stop, with a reason. Admins only. The trigger mode stays manual. */
export async function clearStop(reason: string, token: string): Promise<DeploymentStopped> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/stop/clear`,
    { token, method: "POST", body: { reason } },
    "Could not clear the stop",
    readApiError
  )
}

export async function fetchDeploymentSettings(token: string): Promise<DeploymentSettings> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/settings`,
    { token },
    "Could not read the deployment settings",
    readApiError
  )
}

/** Saves the deployment's contacts, by key (`ap_team`). Admins only. `null` unsets one. */
export async function saveContacts(
  contacts: Record<string, string | null>,
  token: string
): Promise<ContactsSaved> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/settings`,
    { token, method: "PUT", body: { contacts } },
    "Could not save the contacts",
    readApiError
  )
}

/** The emergency stop. Gated as the deployment's trigger mode is: admins only. */
export async function stopDeployment(reason: string, token: string): Promise<DeploymentStopped> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/deployment/stop`,
    { token, method: "POST", body: { reason } },
    "Could not stop the deployment",
    readApiError
  )
}

export async function fetchPackContacts(packId: string, token: string): Promise<PackContacts> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/contacts`,
    { token },
    "Could not read the contacts",
    readApiError
  )
}

/** Saves the pack's own contacts, by key (`ap_team`). `null` drops one, so the deployment's applies. */
export async function savePackContacts(
  packId: string,
  contacts: Record<string, string | null>,
  token: string
): Promise<ContactsSaved> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/packs/${encodeURIComponent(packId)}/contacts`,
    { token, method: "PUT", body: { contacts } },
    "Could not save the contacts",
    readApiError
  )
}
