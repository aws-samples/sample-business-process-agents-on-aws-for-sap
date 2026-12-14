// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0
// GENERATED from use-cases/business-operations/openapi.yaml. Do not edit:
// change the schema, then run `deploy.sh usecase run business-operations types`.

export enum LessonStatus {
  Proposed = "proposed",
  Approved = "approved",
  Retired = "retired",
}

export interface LessonReason {
  /**
   * Why, for the record (`retired_note`). Required for `reject` and `retire`, where blank is
   * refused; `approve` takes no body.
   */
  reason: string
}

/**
 * The prompt-attack screen's verdict on a lesson's `text`.
 */
export interface LessonScreen {
  action: Action
  filters?: string[]
  [property: string]: any
}

export enum Action {
  None = "NONE",
  GuardrailIntervened = "GUARDRAIL_INTERVENED",
}

/**
 * A queue item, as the lesson routes return it. `excluded_approvers` (the source run's
 * participants) is never returned. The fields after `status` appear as the item moves through its
 * states.
 */
export interface LessonProposal {
  proposal_id: string
  /**
   * Decides who may review it, and the Memory namespace (`/lessons/<pack_id>/`).
   */
  pack_id: string
  process_type: string
  /**
   * The source case's `supplier_number`, or `all` for every supplier.
   */
  scope_vendor: string
  /**
   * The lesson as runs read it. Blank after `ops.py lessons remove`.
   */
  text: string
  screen: LessonScreen
  /**
   * The proposer's `sub`; `ops:<IAM ARN>` for `knowledge-load`; `migrated:<display name>` for
   * `lessons-migrate`.
   */
  proposed_by: string
  /**
   * The proposer's display claim (email first), to show.
   */
  proposed_by_name: string
  /**
   * The rating event it came from. Absent for a loaded or migrated lesson.
   */
  source_rating_id?: string
  /**
   * The case it came from. Absent for a loaded lesson.
   */
  source_case?: string
  status: LessonStatus
  /**
   * Epoch seconds.
   */
  created_at: number
  /**
   * Epoch seconds. A proposal expires 30 days after it is made, an approved lesson 90 days after
   * approval. Runs never read a lesson past it.
   */
  expires_at: number
  /**
   * `expires_at` has passed. An expired item keeps its status until `ops.py lessons reconcile`
   * retires it (`expired`).
   */
  expired?: boolean
  /**
   * The caller proposed it. The app shows "Needs another author".
   */
  mine?: boolean
  /**
   * Whether the item itself lets the caller approve it: proposed, not expired, not proposed by the
   * caller, and the caller not excluded. The approval still checks the case's current participants.
   */
  may_approve?: boolean
  /**
   * The approver's `sub`.
   */
  approved_by?: string
  approved_by_name?: string
  /**
   * Epoch seconds.
   */
  approved_at?: number
  /**
   * The Memory record. Absent on an approved item until it is written; runs do not read the lesson
   * until then.
   */
  memory_record_id?: string
  /**
   * A `sub`, `guardrail` (the screen refused it), or `ops:<IAM ARN>`.
   */
  retired_by?: string
  retired_by_name?: string
  /**
   * Epoch seconds.
   */
  retired_at?: number
  retired_reason?: RetiredReason
  /**
   * The reason an author or operator gave.
   */
  retired_note?: string
  /**
   * The source rating was overridden after approval. Runs keep reading the lesson until an author
   * retires it.
   */
  source_withdrawn?: boolean
  [property: string]: any
}

export enum RetiredReason {
  Rejected = "rejected",
  Expired = "expired",
  SourceWithdrawn = "source_withdrawn",
  Retired = "retired",
  RemovedByOperator = "removed_by_operator",
}

export interface LessonReviewed {
  lesson: LessonProposal
  /**
   * `approve` only: whether the Memory record exists, so runs read the lesson.
   */
  written?: boolean
  [property: string]: any
}

/**
 * On `PUT /cases/{case_id}/rating`, present only when the rating could teach: a negative rating,
 * with a comment, from a rater with `roles.author`, and lessons on. `proposed`: queued for a second
 * author. `refused`: the prompt-attack screen refused the comment; it is stored `retired` by
 * `guardrail` and no one can approve it. `not_proposed`: nothing was queued, because the screen
 * could not be reached (it fails closed) or the case's process type or supplier cannot be stored as
 * lesson metadata. The rating saves in every case.
 */
export interface LessonOutcome {
  status: Status
  /**
   * Absent for `not_proposed`.
   */
  proposal_id?: string
  /**
   * For `refused` and `not_proposed`, a sentence to show the rater.
   */
  reason?: string
  [property: string]: any
}

export enum Status {
  Proposed = "proposed",
  Refused = "refused",
  NotProposed = "not_proposed",
}
