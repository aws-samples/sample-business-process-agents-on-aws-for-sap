// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { getConfig } from "@/lib/config"
import { apiFetch, readApiError } from "@/lib/apiFetch"
import type { LessonQueue } from "@/types/generated-api"
import type { LessonReviewed, LessonStatus } from "@/types/generated-lessons"

/** `GET /lessons`: the queue of the packs the caller authors, newest first. */
export async function fetchLessons(
  filter: { status?: LessonStatus; packId?: string },
  token: string
): Promise<LessonQueue> {
  const { apiUrl } = await getConfig()
  const params = new URLSearchParams()
  if (filter.status) params.set("status", filter.status)
  if (filter.packId) params.set("pack_id", filter.packId)
  return apiFetch(`${apiUrl}/lessons?${params}`, { token }, "Failed to load lessons", readApiError)
}

export type LessonAction = "approve" | "reject" | "retire"

/**
 * `POST /lessons/{proposal_id}/{action}`. `approve` takes no body; `reject` and `retire` need a
 * reason. A refusal (409 and the rest) throws the API's own sentence.
 */
export async function reviewLesson(
  proposalId: string,
  action: LessonAction,
  reason: string | undefined,
  token: string
): Promise<LessonReviewed> {
  const { apiUrl } = await getConfig()
  return apiFetch(
    `${apiUrl}/lessons/${encodeURIComponent(proposalId)}/${action}`,
    { token, method: "POST", ...(action === "approve" ? {} : { body: { reason } }) },
    `Failed to ${action} the lesson`,
    readApiError
  )
}
