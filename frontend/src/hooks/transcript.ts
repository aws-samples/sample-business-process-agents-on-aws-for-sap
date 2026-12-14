// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

/**
 * The interactive conversation's messages, held outside React state and keyed by the
 * case they belong to.
 *
 * A module store rather than state in the shell because the shell is a layout route:
 * every navigation re-renders it, and state there would be a token behind whichever
 * run is streaming.
 *
 * Keyed because a run outlives the route that started it. With one shared array, a
 * case switch mid-run replaced the messages a still-streaming run was appending to,
 * so the turn vanished and then reappeared on the next token. Each case gets its own
 * slot, and a run writes to the slot it started in whatever the URL says by the time
 * it ends.
 *
 * Never persisted to storage: the transcript carries SAP tool results, and the
 * sign-in popup would otherwise leave them readable to the next operator on a shared
 * machine. See lib/signOut.
 */

// The app kit's store, so the kit's chat and this app's pages read one transcript.
export {
  clearAllTranscripts,
  clearTranscript,
  getTranscript,
  setTranscript,
  subscribeTranscript,
  useTranscript,
} from "@sap-kit/app/chat/transcript"
