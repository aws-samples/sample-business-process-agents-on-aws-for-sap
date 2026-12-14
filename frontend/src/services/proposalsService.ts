// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import type {
  Approval,
  ProposalEvent,
  ProposalStatus,
} from "@sap-kit/app/approvals/ProposalCard"
import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"

/** `GET /proposals/{id}`: the proposal as stored (the platform kit's `approval_store.view`). */
export interface ProposalView extends ProposalEvent {
  status: ProposalStatus
  approvals: number
  required: number
  /** The option the approvers so far chose. */
  option_id?: string
}

/** `POST .../approve`: open with the count so far, or approved once enough agree. */
export interface ProposalApproved {
  proposal_id: string
  status: "open" | "approved"
  approvals?: number
  required?: number
}

const url = async (id: string, verb = "") =>
  `${(await getConfig()).apiUrl}/proposals/${encodeURIComponent(id)}${verb && `/${verb}`}`

export async function fetchProposal(id: string, token: string): Promise<ProposalView> {
  return apiFetch(await url(id), { token }, "Failed to read the proposal", readApiError)
}

export async function approveProposal(
  id: string,
  approval: Approval,
  token: string
): Promise<ProposalApproved> {
  return apiFetch(
    await url(id, "approve"),
    { token, method: "POST", body: approval },
    "Failed to approve",
    readApiError
  )
}

export async function denyProposal(id: string, token: string): Promise<void> {
  await apiFetch(
    await url(id, "deny"),
    { token, method: "POST", body: {} },
    "Failed to deny",
    readApiError
  )
}
