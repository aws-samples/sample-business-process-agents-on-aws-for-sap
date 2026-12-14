// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

/**
 * The chat model belongs to the run protocol, not to these components: the reducer that
 * builds a `Message` is the app kit's (`@sap-kit/app/run/`), which has no React in
 * it and is what a non-browser client uses. Re-exported from here
 * so the components that render a message keep importing it from beside themselves.
 * Replay of a case's stored trace is the app's own, in `@/lib/run/traces`.
 */
export type {
  Message,
  MessageRole,
  MessageSegment,
  ToolCall,
  ToolCallStatus,
} from "@sap-kit/app/run/types.ts"
