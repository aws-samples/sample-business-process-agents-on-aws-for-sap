// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

/**
 * The record shapes a case's transcript is seeded from: a hand-written subset of
 * `types/cases.schema.json`, narrowed to the fields the replay reads. The generated
 * interfaces in `@/types/cases` are assignable to these. The chat model is the kit's.
 */

export type {
  Message,
  MessageRole,
  MessageSegment,
  ToolCall,
  ToolCallStatus,
} from "@sap-kit/app/run/types.ts"

/** One step of a stored or in-flight turn, as the record holds it. */
export interface TraceSegment {
  type: "text" | "tool"
  content?: string
  tool_call_id?: string
  tool_input?: string
  tool_name?: string
  tool_result?: string
}

/** A turn already written to the case record. */
export interface AgentTrace {
  trace_id: string
  timestamp: string
  segments: TraceSegment[]
  prompt?: string
  correlation_id?: string
}

/** The turn still in flight — a trace that has not been written yet. */
export interface LiveRun {
  run_id: string
  segments: TraceSegment[]
  started_at: string
  updated_at: string
  prompt?: string
  segments_dropped?: number
}
