// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import type { RefObject } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { AskBar as KitAskBar } from "@sap-kit/app/chat/AskBar"
import { AssistantPanel as KitAssistantPanel } from "@sap-kit/app/chat/AssistantPanel"
import { Badge } from "@sap-kit/app/ui/badge"
import type { WorkItem } from "@/types/cases"
import type { AgentChat } from "@/hooks/agentChat.types"
import { useDeploymentSettings } from "@/hooks/usePack"
import { stopStands } from "@/components/EmergencyStop"
import { useRegistry } from "@/hooks/useRegistry"
import { awaitsDecision } from "@/lib/decision"

/**
 * The assistant (preview 1.10, decision 20): the app kit's ask bar and panel, with this
 * app's case badge, its rehearsal badge, its invitations and the stop's placeholder.
 */

/** What both inputs say while a stop stands, before a question is refused. */
const STOPPED_PLACEHOLDER = "Questions wait until an administrator clears the stop"

/** The case's document number, from the case page's own query, else its id. */
function useCaseLabel(caseId: string | null): string | null {
  const queryClient = useQueryClient()
  if (!caseId) return null
  return queryClient.getQueryData<WorkItem>(["case", caseId])?.document_number ?? caseId
}

/** What both inputs say on a case paused on its proposal, to someone who may not decide it. */
export const AWAITS_DECISION_PLACEHOLDER =
  "Only an approver can ask while its proposed SAP change waits on a decision"

/**
 * A standing stop refuses questions too (7.2), and so does a case paused on its proposal for
 * someone who may not decide it (the API's 409): both inputs say so before one is asked.
 */
function useRefusedPlaceholder(caseId: string | null): string | undefined {
  const stopped = stopStands(useDeploymentSettings().data?.last_stop)
  const { byId } = useRegistry()
  const queryClient = useQueryClient()
  if (stopped) return STOPPED_PLACEHOLDER
  const c = caseId ? queryClient.getQueryData<WorkItem>(["case", caseId]) : undefined
  return awaitsDecision(c, c && byId[c.pack_id]) ? AWAITS_DECISION_PLACEHOLDER : undefined
}

export function AskBar({
  chat,
  onOpen,
  inputRef,
}: {
  chat: AgentChat
  onOpen: () => void
  inputRef: RefObject<HTMLInputElement | null>
}) {
  const context = useCaseLabel(chat.caseId)
  return (
    <KitAskBar
      chat={chat}
      onOpen={onOpen}
      inputRef={inputRef}
      badge={
        context && (
          <Badge variant="secondary" className="flex-none font-mono">
            {context}
          </Badge>
        )
      }
      invitation={context ? "Ask about this case" : "Ask the agent"}
      placeholder={useRefusedPlaceholder(chat.caseId)}
    />
  )
}

export function AssistantPanel({ chat, onClose }: { chat: AgentChat; onClose: () => void }) {
  const caseLabel = useCaseLabel(chat.caseId)
  const count = chat.contextCaseCount
  return (
    <KitAssistantPanel
      chat={chat}
      onClose={onClose}
      badge={
        chat.rehearsal ? (
          <Badge variant="secondary">Rehearsing {chat.rehearsal.processType}</Badge>
        ) : chat.caseId ? (
          <Badge variant="secondary" className="max-w-36 truncate font-mono">
            {caseLabel}
          </Badge>
        ) : null
      }
      placeholder={useRefusedPlaceholder(chat.caseId)}
      inputNote={
        count > 0 ? (
          <span className="truncate rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
            {count} case{count > 1 ? "s" : ""} in context
          </span>
        ) : undefined
      }
      empty={
        <div className="flex max-w-xs flex-col items-center gap-2 text-center">
          <Sparkles className="size-5 text-progress" aria-hidden="true" />
          <p className="text-sm font-medium">Ask about what is on screen</p>
          <p className="text-xs text-muted-foreground">
            {chat.caseId
              ? "Why is this case waiting? What did the supplier bill last time?"
              : "What needs me today? Which cases have waited longest?"}
          </p>
        </div>
      }
    />
  )
}
