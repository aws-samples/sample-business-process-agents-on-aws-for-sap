// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useOutletContext } from "react-router"
import { useAuth } from "react-oidc-context"
import { useRunChat, type Subject } from "@sap-kit/app/chat/useRunChat"
import { useApiToken } from "@/hooks/useApi"
import { useRegistry } from "@/hooks/useRegistry"
import { buildPromptWithHistory } from "@/lib/run/prompt"
import { isLiveRunStale, liveTurn, storedTurns } from "@/lib/run/traces"
import { getConfig } from "@/lib/config"
import { deriveActivity, setAgentActivity } from "@/hooks/agentActivity"
import { getTranscript, setTranscript } from "@/hooks/transcript"
import { fetchCase } from "@/services/casesService"
import { caseAttributes } from "@/lib/caseAttributes"
import { describeCase, isCaseId, normalizeCaseId, toRuntimeSessionId } from "@/lib/caseKey"
import type { WorkItem } from "@/types/cases"
import { useCaseInContext } from "@/hooks/agentChat.utils"
import type { AgentChat } from "@/hooks/agentChat.types"

/** The case a run is about, as the app kit's subject. The API reads it as `case_id`. */
function caseSubject(caseId: string): Subject {
  return { kind: "case", id: caseId, label: "This case" }
}

/**
 * The interactive agent conversation, owned once by the layout route.
 *
 * It lives above the router's outlet rather than inside a page because the assistant
 * is ambient: the same run has to survive a move from the workspace to analytics, and
 * a page that owned it would tear the stream down on navigation.
 *
 * There is no context provider. The layout route already has one channel to its
 * children — `<Outlet context>` — so `useAssistant()` below reads it from there.
 *
 * The transcript is deliberately *not* part of that channel. State on a layout route
 * re-renders the outlet context, so holding messages here would re-render the routed
 * page and its case list on every streamed token. It lives in `hooks/transcript`
 * instead, which the assistant subscribes to directly.
 *
 * The turns, the run channels, the follower, stop and New conversation are the app
 * kit's `useRunChat`, with the case in the URL as its subject. What is left here is the
 * case's own: its record seeds the transcript, Process and rehearsal are turns with their
 * own body, and a run this tab did not start still shows through `live_run`.
 */
export function useAgentChat(): AgentChat {
  const caseId = useCaseInContext()
  const auth = useAuth()
  const getApiToken = useApiToken()
  const queryClient = useQueryClient()

  const [contextCases, setContextCasesState] = useState<WorkItem[]>([])
  // The pack being rehearsed, or null. State rather than a ref because the dock renders
  // from it: a rehearsal is a run the operator did not start from a case and whose writes
  // were withheld, and a transcript that does not say so reads exactly like a real one.
  const [rehearsal, setRehearsal] = useState<{ packId: string; processType: string } | null>(null)
  const [config, setConfig] = useState<{
    api?: string
    events?: { httpDomain: string; realtimeDomain: string }
  }>({})
  const [configError, setConfigError] = useState<string | null>(null)
  // The refusal Process or a rehearsal last handed back to its caller, which shows it beside
  // its own button. The kit's `error` carries the same words, and showing them in the dock's
  // banner too says one refusal twice.
  const [handedBack, setHandedBack] = useState<string | null>(null)

  // The most recent non-null caseId, kept while caseId is null.
  const lastCaseIdRef = useRef<typeof caseId>(null)
  if (caseId !== null) lastCaseIdRef.current = caseId
  const workspaceCaseId = caseId ?? lastCaseIdRef.current

  // Cases already seeded from their record, so a re-render — or a return trip — cannot
  // re-seed over a turn that is still streaming.
  // Seeded once per page session, so a run that happened elsewhere while you
  // were away only shows up on reload. The events channel does not change that, and is not
  // meant to: it renders a run that is still going, and its terminal branch leaves this
  // claim alone deliberately — dropping it re-arms the replay against a record that is
  // still a turn behind, which flickers the just-finished turn away.
  const seededRef = useRef(new Set<string>())

  // Every run starts through POST /runs, and renders from the run channel.
  useEffect(() => {
    getConfig()
      .then(c =>
        setConfig({
          api: c.apiUrl,
          // A deployment whose config carries no domains has no channel, so nothing starts.
          events:
            c.runEventsHttpDomain && c.runEventsRealtimeDomain
              ? { httpDomain: c.runEventsHttpDomain, realtimeDomain: c.runEventsRealtimeDomain }
              : undefined,
        })
      )
      .catch(e => setConfigError(`Config error: ${e}`))
  }, [])

  /**
   * Refetch a case after a turn has run against it.
   *
   * The trace is written server-side, so the case is refetched rather than patched.
   * Twice: once now, once after a beat, because the trace reaches DynamoDB after the
   * stream closes and the first read can still miss it.
   *
   * Every turn must do this, chat included. The replay effect seeds the transcript from
   * this query, so a case left holding its pre-turn record replays that record the next
   * time it is opened — which is how switching to another case and back silently
   * discarded everything the user had said.
   */
  const refreshCase = useCallback(
    (key: string) => {
      const refresh = () => {
        void queryClient.invalidateQueries({ queryKey: ["cases"] })
        void queryClient.invalidateQueries({ queryKey: ["case", key] })
      }
      refresh()
      setTimeout(refresh, 3000)
    },
    [queryClient]
  )

  // The channels this operator may follow: every case run in each pack they can see, by
  // the pack's short id. The channel refuses anything wider (`run_hooks.may_follow`),
  // `/runs/*` included, so the list is the scope. `useRunChat` adds this tab's session.
  const { packs } = useRegistry()
  const follow = useMemo(
    () => packs.filter(p => p.short_id).map(p => `/runs/${p.short_id}/*`),
    [packs]
  )
  const subject = useMemo(() => (caseId ? caseSubject(caseId) : null), [caseId])

  const chat = useRunChat({
    api: config.api,
    // Only while signed in: signing out closes every socket.
    events: auth.isAuthenticated ? config.events : undefined,
    // The id token, not the access token: `/runs` sits behind API Gateway, whose
    // COGNITO_USER_POOLS authorizer declares no `authorizationScopes` and so validates
    // the token as an identity — only an id token passes.
    getIdToken: async () => (await getApiToken()) || undefined,
    subject,
    follow,
    // Every run is a watched run, so this is the only place the rail is driven.
    onFrame: ({ turn }) => setAgentActivity(deriveActivity(turn)),
    onIdle: () => setAgentActivity({ kind: "idle" }),
    // seededRef is deliberately untouched: dropping a case's seed claim re-arms the
    // replay against a record that is still a turn behind, which flickers the finished
    // turn away.
    onRunEnd: slot => refreshCase(slot),
  })

  // The case's prior turns, for replay. Same query key the workspace's detail pane
  // uses, so React Query serves both observers from one request rather than two.
  const caseQuery = useQuery({
    queryKey: ["case", caseId],
    queryFn: async () => {
      const token = await getApiToken()
      if (!token) throw new Error("Not authenticated")
      return fetchCase(caseId!, token)
    },
    enabled: auth.isAuthenticated && !!caseId && isCaseId(caseId),
  })

  // Replay the case's decision chain as the conversation's history, so opening a case
  // continues its thread instead of presenting a blank assistant that has to be told
  // what has already happened. Once per case: the record is a turn behind a run that is
  // still streaming, and seeding from it again would drop the live turn and every
  // client-side notice with it.
  useEffect(() => {
    if (!caseId) return
    if (seededRef.current.has(caseId)) return
    const record = caseQuery.data
    if (!record) return
    // The record's own two halves: the turns already written, plus the snapshot of the
    // one still streaming. A case opened mid-run is otherwise a blank chat until the
    // first channel frame lands, which for a queued run can be a while.
    //
    // A stale snapshot is treated as absent, not as a run. Only the finished-trace write
    // removes `live_run`, so a container killed mid-run (recycle, OOM, timeout) leaves
    // one on the record forever, and its result-less tool segments render as a spinner
    // that nothing will ever settle.
    const fresh = record.live_run
    const live = fresh && !isLiveRunStale(fresh) ? fresh : undefined
    setTranscript(caseId, [
      ...storedTurns(record.agent_traces ?? [], live),
      ...(live ? liveTurn(live) : []),
    ])
    seededRef.current.add(caseId)
  }, [caseId, caseQuery.data])

  // A run interrupted by unmount would otherwise leave the rail reading "working".
  useEffect(() => () => setAgentActivity({ kind: "idle" }), [])

  /**
   * Cases a route has put in context beyond the focused one — the workspace's
   * multi-select. Returning `prev` bails out of the re-render, so a route may push
   * this from an effect on every render without looping.
   */
  const setContextCases = useCallback((next: WorkItem[]) => {
    setContextCasesState(prev =>
      prev.length === next.length && prev.every((c, i) => c === next[i]) ? prev : next
    )
  }, [])

  /** Cases a route has put in context, as a prompt preamble. */
  const contextPrefix = useCallback((): string => {
    if (contextCases.length === 0) return ""
    // Whatever the case's pack put in `attributes`, not a fixed AP triple.
    const items = contextCases.map(c => {
      const attrs = Object.entries(caseAttributes(c)).map(([k, v]) => `${k}=${v}`)
      return [`- ${describeCase(c.case_id, c.key)}: status=${c.status}`, ...attrs].join(", ")
    })
    return `[Context: The user has selected ${contextCases.length} case(s) for processing:\n${items.join("\n")}\n]\n\n`
  }, [contextCases])

  const { send: runTurn, slotKey, ready } = chat

  /** Append a system statement to the slot on screen. */
  const postNotice = useCallback(
    (content: string) =>
      setTranscript(slotKey, prev => [
        ...prev,
        { role: "assistant" as const, content, timestamp: new Date().toISOString() },
      ]),
    [slotKey]
  )

  /** Send a free-form message, with the case in context and any selection attached. */
  const send = useCallback(
    async (userMessage: string): Promise<void> => {
      if (!userMessage.trim() || !ready) return
      // This turn carries no `rehearse` flag, so the pack is not the rehearsal's. It is a
      // question (no `intent`), so it still writes nothing, but leaving the banner up would
      // say it is a rehearsal.
      setRehearsal(null)
      setHandedBack(null)
      // Read at send time rather than closing over the transcript: the store is not
      // React state, so a closure captured on the last render could be a turn behind.
      const prompt = contextPrefix() + buildPromptWithHistory(userMessage, getTranscript(slotKey))
      const refused = await runTurn(userMessage, { prompt })
      // The agent writes `live_run` from here; refetch so the case says so, and the list,
      // whose status and last update the turn can move too. The run's end refetches again.
      if (!refused && caseId) {
        await queryClient.invalidateQueries({ queryKey: ["case", caseId] })
        refreshCase(caseId)
      }
    },
    [ready, contextPrefix, slotKey, runTurn, caseId, queryClient, refreshCase]
  )

  /**
   * Process one case end to end, streaming into its transcript.
   *
   * The case is the turn's own subject rather than the URL's: the caller has usually just
   * pointed the URL at this case, and state written in the same tick is not visible here —
   * which used to send the run to the previous case's session.
   */
  const processCase = useCallback(
    async (id: string, processType?: string): Promise<string | null> => {
      const key = normalizeCaseId(id)
      // Claim the replay slot before streaming. The caller usually focuses the case in
      // the same click, so its record lands mid-run — and the replay effect would seed
      // traces that predate this turn straight over it, emptying the transcript.
      seededRef.current.add(key)
      // Snapshot before the turn's own line goes on screen, so the summary is the
      // conversation up to this turn and not "Process case" restated back to the agent.
      // The id alone: the agent's first act is to retrieve the case state, which carries
      // the natural key.
      const history = getTranscript(key)
      const refused = await runTurn(`Process case ${key}`, {
        prompt: buildPromptWithHistory(`Process ERP exception case: ${key}`, history),
        // The one turn that may write: the case's SOP, within the run checks.
        body: { intent: "process", ...(processType ? { process_type: processType } : {}) },
        subject: caseSubject(key),
        generated: true,
      })
      if (!refused) await queryClient.invalidateQueries({ queryKey: ["case", key] })
      refreshCase(key)
      setHandedBack(refused)
      return refused
    },
    [runTurn, queryClient, refreshCase]
  )

  /**
   * A run whose prompt the operator never typed: `shown`, when given, is the question on
   * screen in its place. Writes where the URL says; the only state that shows a narration
   * is the case-less one.
   */
  const narrate = useCallback(
    async (prompt: string, shown?: string): Promise<void> => {
      // History rather than the bare prompt, so an operator who has already been talking
      // gets a briefing that knows it. Read before the shown question goes on screen, so
      // the agent gets it once.
      const history = getTranscript(slotKey)
      setHandedBack(null)
      await runTurn(shown ?? "", {
        prompt: buildPromptWithHistory(prompt, history),
        silent: !shown,
        generated: true,
      })
    },
    [slotKey, runTurn]
  )

  /**
   * Rehearse a pack: run its prompt and its SOPs against a case the author made up.
   *
   * It carries **no case** — `POST /runs` refuses `case_id` beside `rehearse`, because a
   * case-less run is what makes the rehearsal claim no `live_run` and write nothing back to
   * a case row — and it names the `process_type` itself, since with no case there is
   * nothing for the server to resolve the pack from. Authorization is entirely the
   * route's: the author floor, then the pack's own `author_groups`.
   */
  const rehearse = useCallback(
    async (packId: string, processType: string, prompt: string): Promise<string | null> => {
      if (!prompt.trim() || !ready) return null
      setRehearsal({ packId, processType })
      // No `contextPrefix()`: a rehearsal is about this pack and nothing the operator
      // happens to have selected elsewhere.
      const refused = await runTurn(prompt, {
        body: { process_type: processType, rehearse: true },
        subject: null,
        generated: true,
      })
      setHandedBack(refused)
      return refused
    },
    [ready, runTurn]
  )

  /** Stop the run on the case in context, whoever started it. Runs on other cases are left
   *  alone — the button lives under that case's transcript and means that case.
   *
   *  A stopped run writes no trace, so its partial turn is lost on reload — as today. */
  const { stop: stopRun, clear: clearChat } = chat
  const stop = useCallback(async (): Promise<void> => {
    await stopRun()
    // The Stop button's own state reads the case record, so it is refetched either way.
    if (caseId) await queryClient.invalidateQueries({ queryKey: ["case", caseId] })
  }, [stopRun, caseId, queryClient])

  const clear = useCallback(() => {
    // The seed claim stays: un-marking the case would re-arm the replay effect, and the
    // next record to arrive — the workspace's poll mid-run, or the refetch after the next
    // turn — would seed stored traces over a live turn. Cleared until reload.
    clearChat()
    setRehearsal(null)
  }, [clearChat])

  const live = caseQuery.data?.live_run
  // Two sources, because a run this browser did not start is still a run: the turn covers
  // this tab's own, `live_run` everything from the agent's first write until its terminal —
  // including a run that started before this page loaded.
  const isLoading = chat.isLoading || (!!live && !isLiveRunStale(live))

  return {
    caseId,
    workspaceCaseId,
    input: chat.input,
    setInput: chat.setInput,
    isLoading,
    isRunning: chat.isRunning,
    error: (chat.error !== handedBack && chat.error) || configError,
    // The case's own Memory session when there is one; the tab's otherwise.
    sessionId: caseId ? toRuntimeSessionId(caseId) : chat.sessionId,
    slotKey,
    ready,
    contextCaseCount: contextCases.length,
    setContextCases,
    send,
    processCase,
    stop,
    clear,
    postNotice,
    narrate,
    rehearse,
    rehearsal,
  }
}

/**
 * The shell's chat, from inside a routed page. Throws rather than returning a stub:
 * a page that reads this outside the layout route is a routing mistake, and a silent
 * no-op assistant is harder to notice than a failure.
 */
export function useAssistant(): AgentChat {
  return useShell().chat
}

/** What the shell gives a routed page: the chat, and the two ways to bring the panel up. */
export interface ShellContext {
  chat: AgentChat
  /** Send a question to the assistant and open its panel. */
  ask: (question: string) => void
  /** Open the panel without sending anything, for a page that has just started a narration. */
  openAssistant: () => void
}

export function useShell(): ShellContext {
  const shell = useOutletContext<ShellContext | null>()
  if (!shell?.chat) throw new Error("useAssistant must be used inside the AppShell layout route")
  return shell
}
