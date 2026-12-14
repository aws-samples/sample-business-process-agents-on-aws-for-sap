// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

/**
 * What a trace tick on the spine says: a verb and the thing it acted on.
 *
 * Display-only, and deliberately a second source of labels rather than the one
 * `lib/caseTimeline.ts` uses. That one reads `Evidence.kind`, which exists so the UI
 * never pattern-matches tool names — but evidence is written server-side *after* the
 * turn, and `lib/run/traces.ts`'s `mapSegment` drops it on the way to the chat
 * stream. So a tick in the conversation has only the tool name and its arguments, live
 * or replayed, and this is the table that turns those into a sentence.
 *
 * The verbs and argument keys are copied from the backend's own mapping
 * (`agent/utils/evidence.py`) and from each Gateway target's tool schema,
 * so the two ends agree on what a call is called.
 *
 * Display-only table; if it drifts from the tool set, an endpoint that returns
 * labels is the upgrade, not a parser.
 */

import {
  SAP_TOOL_LABELS,
  bareToolName,
  toolTicker,
  type ToolTick,
  type ToolVerb,
} from "@sap-kit/app/chat/toolLabel"

export { bareToolName }
export type { ToolTick }

/**
 * `writes` marks the four calls that change SAP. Nothing else in the app treats a
 * DynamoDB case update or a ticket as a write, and neither should the spine: the
 * distinction the operator is scanning for is "did this touch the ERP".
 */
const VERBS: Record<string, ToolVerb> = {
  ...SAP_TOOL_LABELS.verbs,
  odata_delete: { present: "deleting", past: "deleted", writes: true },
  search_sap_sops: { present: "checking the SOP for", past: "checked the SOP for" },
  load_sop: { present: "loading the SOP for", past: "loaded the SOP for" },
  skills: { present: "loading the SOP for", past: "loaded the SOP for" },
  search_sap_api_docs: { present: "searching the API docs for", past: "searched the API docs for" },
  get_case_state: { present: "reading case", past: "read case" },
  update_case_state: { present: "updating case", past: "updated case" },
  send_notification: { present: "notifying", past: "notified" },
  demo_create_ticket: { present: "raising a ticket on", past: "raised a ticket on" },
  demo_get_ticket: { present: "reading ticket", past: "read ticket" },
  get_precedent: { present: "looking up precedent for", past: "looked up precedent for" },
  check_vendor_risk: { present: "checking vendor risk on", past: "checked vendor risk on" },
  calculator: { present: "calculating", past: "calculated" },
  current_time: { present: "reading the clock", past: "read the clock" },
}

/**
 * One ordered list rather than an extractor per tool: the first key present wins, and
 * every tool in the inventory above has exactly one of these as its subject. Order
 * matters where a call carries two — `odata_function_import` has both `function_name`
 * and a `service_name`, and the function is what the operator recognises.
 */
const SUBJECT_KEYS = [
  "entity_set",
  "function_name",
  "process_type",
  "recipient",
  "case_id",
  "ticket_id",
  "supplier_number",
  "query",
  "service_name",
  "title",
  // Retrieve's `retrievalQuery.text`: last, so no other tool's subject changes.
  "text",
] as const

/**
 * The calls that change nothing: not SAP, not the case, not a ticket or a notification.
 * A tool not listed is treated as one that may have changed something.
 */
const READ_ONLY = new Set([
  "odata_read",
  "odata_count",
  "find_sap_services",
  "get_metadata",
  "get_service_hints",
  "search_sap_sops",
  "load_sop",
  "skills",
  "search_sap_api_docs",
  "get_case_state",
  "demo_get_ticket",
  "get_precedent",
  "check_vendor_risk",
  "Retrieve",
  "calculator",
  "current_time",
])

/** Past tense only for `complete`: see the kit's `toolTicker`. */
export const toolTick = toolTicker({ verbs: VERBS, readOnly: READ_ONLY, subjectKeys: SUBJECT_KEYS })
