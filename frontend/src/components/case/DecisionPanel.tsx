// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useId, useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router"
import { useQuery } from "@tanstack/react-query"
import { CircleAlert, CircleCheck, RefreshCw } from "lucide-react"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@sap-kit/app/ui/card"
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@sap-kit/app/ui/alert"
import { Button } from "@sap-kit/app/ui/button"
import { Textarea } from "@sap-kit/app/ui/textarea"
import { Spinner } from "@sap-kit/app/ui/spinner"
import { RadioGroup, RadioGroupItem } from "@sap-kit/app/ui/radio-group"
import { ProposalCard, type Approval } from "@sap-kit/app/approvals/ProposalCard"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  FieldTitle,
} from "@sap-kit/app/ui/field"
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@sap-kit/app/ui/hover-card"
import { ReasonButton } from "@/components/ReasonButton"
import { When } from "@/components/When"
import { systemRoleWords } from "@/components/SandboxMarker"
import { useRegistry } from "@/hooks/useRegistry"
import { useApi } from "@/hooks/useApi"
import { usePackControls } from "@/hooks/usePack"
import { replyToCase } from "@/services/casesService"
import { approveProposal, denyProposal, fetchProposal } from "@/services/proposalsService"
import { errorBody, errorStatus } from "@/lib/apiFetch"
import { isNonProduction, type UseCasePack } from "@/lib/registry"
import { groupLabel } from "@/lib/packParts"
import { segmentsOf } from "@/lib/caseTimeline"
import { timeAgo } from "@/lib/timeAgo"
import {
  checksPhrase,
  decisionMode,
  decisionReasons,
  needsTwoApprovers,
  outcomesFor,
  type Outcome,
} from "@/lib/decision"
import { EvidenceKind, type WorkItem } from "@/types/cases"

export interface Decided {
  outcome: Outcome
  /** The reason or answer the person gave, as sent. */
  reason: string
  /** When the API took it, as the browser saw it. */
  at: string
}

/**
 * The panel once you have decided: what you chose, your reason, where it went and when. It
 * offers nothing to submit, so a case cannot be decided twice from the same view; `children`
 * is what comes next, such as the Next case button.
 */
export function DecisionDone({ decided, children }: { decided: Decided; children?: ReactNode }) {
  const { outcome, reason, at } = decided
  const replied = outcome.decision === "replied"
  return (
    <Card role="status" aria-label="Your decision, sent">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <CircleCheck className="size-4 text-success-ink" aria-hidden="true" />
          {replied ? "Answer sent" : "Decision sent"}
        </CardTitle>
        <CardDescription>
          The agent picks the case up again with it. The case shows its run as it works.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="flex flex-col gap-3 text-sm">
          {!replied && (
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-muted-foreground">You chose</dt>
              <dd className="font-medium">{outcome.label}</dd>
            </div>
          )}
          {reason && (
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-muted-foreground">
                {replied ? "Your answer" : "Reason"}
              </dt>
              <dd className="whitespace-pre-wrap">{reason}</dd>
            </div>
          )}
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs text-muted-foreground">Sent</dt>
            <dd>
              <When at={at} />
            </dd>
          </div>
        </dl>
      </CardContent>
      {children && <CardFooter className="flex-col items-stretch gap-2">{children}</CardFooter>}
    </Card>
  )
}

/**
 * Your decision on a case (preview 1.4, frame 1): why a person decides, the SAP write the run
 * paused on, on the platform kit's proposal card (`GET /proposals/{id}`, approved or denied
 * there), and the outcomes the SOP allows with a required reason, which answer through the
 * case's reply route.
 *
 * The API decides who may decide and how many approvers a write needs; the panel only shows
 * its answer. Deciding is disabled for a person the pack does not let approve, with the reason.
 */
export function DecisionPanel({
  c,
  onDecided,
  onRefresh,
  after,
  working = false,
}: {
  c: WorkItem
  onDecided?: (decided: Decided) => void
  onRefresh: () => void | Promise<void>
  /** What happens after you decide, such as "the next case in Needs you opens". */
  after?: string
  /** The agent is running on the case, so there is nothing to decide until it stops. */
  working?: boolean
}) {
  const registry = useRegistry()
  const pack = registry.byId[c.pack_id]
  const controls = usePackControls(c.pack_id)
  const mode = working ? "idle" : decisionMode(c)

  if (mode === "idle")
    return (
      <Card>
        <CardHeader>
          <CardTitle>Your decision</CardTitle>
          <CardDescription>
            Nothing to decide yet. If the agent needs a person, it stops here and this panel shows
            what it proposes.
          </CardDescription>
        </CardHeader>
      </Card>
    )
  return (
    <DecisionForm
      key={`${c.case_id}:${c.updated_at}`}
      c={c}
      pack={pack}
      controls={controls.data}
      mode={mode}
      onDecided={onDecided}
      onRefresh={onRefresh}
      after={after}
    />
  )
}

function DecisionForm({
  c,
  pack,
  controls,
  mode,
  onDecided,
  onRefresh,
  after,
}: {
  c: WorkItem
  pack: UseCasePack | undefined
  controls: Parameters<typeof decisionReasons>[2]
  mode: "decide" | "reply"
  onDecided?: (decided: Decided) => void
  onRefresh: () => void | Promise<void>
  after?: string
}) {
  const getToken = useApi()
  const id = useId()
  const outcomes = useMemo(() => outcomesFor(c), [c])
  const [choice, setChoice] = useState(outcomes[0]?.id || "")
  const [text, setText] = useState("")
  const [sending, setSending] = useState(false)
  const [refusal, setRefusal] = useState<{ moved: boolean; message: string } | null>(null)
  useEffect(() => setRefusal(null), [text, choice])

  const outcome = mode === "reply" ? REPLY : (outcomes.find(o => o.id === choice) ?? outcomes[0])
  // A case whose run waits on its proposal, with no option of its own, is decided on the card.
  const form = !!outcome
  const reason = text.trim()
  const production = !isNonProduction(pack)
  const system = pack?.sap_system
  const systemWords = system
    ? `${system.name}, ${production ? "the production system" : systemRoleNoun(system.system_role)}`
    : "SAP"

  const reasons = decisionReasons(c, pack, controls)
  const two = needsTwoApprovers(c, pack, controls)
  if (two.needed && two.limit != null && mode === "decide")
    reasons.push({
      kind: "limit",
      text: `Above the two-approver limit of ${two.limit.toLocaleString("en-US")} USD, two different approvers must approve.`,
    })
  const checks = checksPhrase(controls)
  const approveGroups = controls?.entitlement?.approve_groups ?? []

  const notEntitled =
    pack?.access && !pack.access.approve
      ? `Only the pack's approvers decide${approveGroups.length ? `: ${approveGroups.map(groupLabel).join(", ")}` : ""}.`
      : null
  const blocked =
    notEntitled ??
    (!reason
      ? mode === "reply"
        ? "Write your answer first."
        : "Write the reason for your decision first."
      : null)

  const submit = async () => {
    if (blocked || sending) return
    setSending(true)
    setRefusal(null)
    try {
      const token = await getToken()
      if (!token) throw new Error("Your session has expired. Sign in again to send this decision.")
      // An option travels as its id, and the route records the choice.
      const result = await replyToCase(
        c.case_id,
        reason,
        outcome.decision === "chose" ? "approved" : "replied",
        token,
        outcome.optionId
      )
      if (!result.enqueued)
        throw new Error("Your decision was recorded, but the agent was not resumed.")
      onDecided?.({ outcome, reason, at: new Date().toISOString() })
    } catch (e) {
      setRefusal({
        // A standing emergency stop is a 409 too, but the case has not moved on: Refresh
        // would change nothing, so the panel shows the stop's own words only.
        moved: errorStatus(e) === 409 && !errorBody(e)?.emergency_stop,
        message: e instanceof Error ? e.message : "The decision was not sent.",
      })
    } finally {
      setSending(false)
    }
  }

  const proposalId = mode === "decide" ? c.open_proposal_id : undefined

  // Beside the case, the card is as tall as the page column at most: its title and the
  // reason with the button stay in view, and what the agent asks scrolls between them.
  return (
    <Card className="min-h-0">
      <CardHeader>
        <CardTitle>{mode === "reply" ? "The agent asks" : "Your decision"}</CardTitle>
        {mode === "decide" && reasons.length > 0 && (
          <CardDescription>
            {reasons.length === 1
              ? "Why a person decides"
              : `${reasons.length} reasons a person decides`}
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="flex min-h-0 flex-col gap-4 overflow-y-auto">
        {mode === "reply" ? (
          <Question c={c} />
        ) : (
          reasons.length > 0 && (
            <ul className="flex flex-col gap-2 text-sm">
              {reasons.map((r, i) => (
                <li key={i} className="flex gap-2">
                  <span
                    aria-hidden="true"
                    className="mt-2 size-1.5 flex-none rounded-full bg-attention"
                  />
                  {r.kind === "clause" ? <Clause reason={r} /> : <span>{r.text}</span>}
                </li>
              ))}
            </ul>
          )
        )}

        {proposalId && (
          <ProposalDecision
            proposalId={proposalId}
            disabledReason={notEntitled}
            onDecided={onDecided}
            onRefresh={onRefresh}
          >
            <p className="text-xs text-muted-foreground">
              If you approve, the agent makes this change in {systemWords}. Your approval covers
              exactly this change.
              {checks && ` Before it runs, the checks re-read SAP: ${checks}.`}
            </p>
          </ProposalDecision>
        )}

        {mode === "decide" && form && (
          <p className="text-sm font-medium">
            {outcome.decision === "chose"
              ? `${outcome.label} makes no change in SAP.`
              : "A reply approves no change. The agent resumes with your message."}
          </p>
        )}

        {mode === "decide" && outcomes.length > 1 && (
          <RadioGroup
            aria-label="Outcome"
            value={choice}
            onValueChange={v => setChoice(String(v))}
            disabled={sending}
          >
            {outcomes.map(o => (
              <FieldLabel key={o.id} htmlFor={`${id}-${o.id}`}>
                <Field orientation="horizontal">
                  <RadioGroupItem value={o.id} id={`${id}-${o.id}`} />
                  <FieldContent>
                    <FieldTitle>{o.label}</FieldTitle>
                    {o.summary && <FieldDescription>{o.summary}</FieldDescription>}
                  </FieldContent>
                </Field>
              </FieldLabel>
            ))}
          </RadioGroup>
        )}

        {after && <p className="text-xs text-muted-foreground">After you decide, {after}.</p>}
      </CardContent>

      {form && (
        <CardFooter className="flex-col items-stretch gap-3">
          <Field>
            <FieldLabel htmlFor={`${id}-reason`}>
              {mode === "reply" ? "Your answer" : "Reason"}
              <span className="font-normal text-muted-foreground">required</span>
            </FieldLabel>
            <Textarea
              id={`${id}-reason`}
              value={text}
              disabled={sending || !!notEntitled}
              onChange={e => setText(e.target.value)}
              rows={2}
              placeholder={mode === "reply" ? "Answer the agent's question" : "Why this outcome"}
            />
            <FieldDescription>
              {mode === "reply"
                ? "The agent resumes with your answer, whatever the trigger mode."
                : "Recorded with your name and the change."}
            </FieldDescription>
          </Field>

          {refusal && (
            <Alert variant="destructive">
              <CircleAlert />
              <AlertTitle>{refusal.moved ? "This case moved on" : "Not sent"}</AlertTitle>
              <AlertDescription>
                {refusal.message}
                {refusal.moved && ". Refresh to see where it is now."}
              </AlertDescription>
              {refusal.moved && (
                <AlertAction>
                  <Button size="sm" variant="outline" onClick={() => void onRefresh()}>
                    <RefreshCw />
                    Refresh
                  </Button>
                </AlertAction>
              )}
            </Alert>
          )}

          <ReasonButton
            reason={blocked}
            onClick={() => void submit()}
            aria-busy={sending || undefined}
          >
            {sending && <Spinner />}
            {sending ? "Sending…" : mode === "reply" ? "Send and resume" : outcome.action}
          </ReasonButton>
        </CardFooter>
      )}
    </Card>
  )
}

/** "a sandbox system", "a quality system": the system role as a noun for a system. */
function systemRoleNoun(role: string): string {
  const words = systemRoleWords(role)
  return words.endsWith("system") ? words : `${words} system`
}

/** Reply only, for a question with no decision. */
const REPLY: Outcome = {
  id: "replied",
  label: "Reply",
  summary: "",
  decision: "replied",
  action: "Send and resume",
}

/** A SOP clause behind the decision: the SOP's name, with the quote on hover and focus. */
function Clause({ reason }: { reason: ReturnType<typeof decisionReasons>[number] }) {
  const sop = reason.sop
    ? `${reason.sop}${reason.section ? ` ${reason.section}` : ""}`
    : reason.section
      ? `Clause ${reason.section}`
      : "The SOP"
  return (
    <span>
      The SOP says a person decides here:{" "}
      <HoverCard>
        <HoverCardTrigger
          render={
            reason.href ? (
              <Link to={reason.href} className="font-medium underline underline-offset-4" />
            ) : (
              <span className="font-medium underline decoration-dotted underline-offset-4" />
            )
          }
        >
          {sop}
        </HoverCardTrigger>
        <HoverCardContent className="flex flex-col gap-2 text-sm">
          <p>&ldquo;{reason.text}&rdquo;</p>
          <p className="text-xs text-muted-foreground">
            {reason.citation?.verified
              ? "Quoted from the SOP this run was given."
              : "Not found word for word in the SOP this run was given; it may be a paraphrase."}
          </p>
        </HoverCardContent>
      </HoverCard>
    </span>
  )
}

const APPROVED: Outcome = {
  id: "approved",
  label: "Approve",
  summary: "",
  decision: "approved",
  action: "Approve",
}
const DENIED: Outcome = {
  ...APPROVED,
  id: "denied",
  label: "Deny",
  decision: "denied",
  action: "Deny",
}

/**
 * The write the run paused on, on the platform kit's card: Approve posts the option and its
 * digest, Deny closes it, and the API answers who may and how many must. An approval short of
 * the count shows the count so far. A proposal decided meanwhile offers Refresh; a standing
 * stop shows its own words only.
 */
function ProposalDecision({
  proposalId,
  disabledReason,
  onDecided,
  onRefresh,
  children,
}: {
  proposalId: string
  disabledReason: string | null
  onDecided?: (decided: Decided) => void
  onRefresh: () => void | Promise<void>
  children?: ReactNode
}) {
  const getToken = useApi()
  const view = useQuery({
    queryKey: ["proposal", proposalId],
    queryFn: async () => fetchProposal(proposalId, await getToken()),
  })
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState<{ moved: boolean; message: string } | null>(null)

  const act = async (send: (token: string) => Promise<Outcome | null>) => {
    setBusy(true)
    setRefusal(null)
    try {
      const token = await getToken()
      if (!token) throw new Error("Your session has expired. Sign in again to send this decision.")
      const outcome = await send(token)
      if (outcome) onDecided?.({ outcome, reason: "", at: new Date().toISOString() })
      else await view.refetch()
    } catch (e) {
      setRefusal({
        moved: errorStatus(e) === 409 && !errorBody(e)?.emergency_stop,
        message: e instanceof Error ? e.message : "The decision was not sent.",
      })
    } finally {
      setBusy(false)
    }
  }
  const approve = (approval: Approval) =>
    void act(async token =>
      (await approveProposal(proposalId, approval, token)).status === "approved" ? APPROVED : null
    )
  const deny = () =>
    void act(async token => {
      await denyProposal(proposalId, token)
      return DENIED
    })

  if (view.isPending) return <Spinner />
  if (view.isError)
    return (
      <p role="alert" className="text-sm text-destructive">
        The proposal cannot be read: {view.error.message}
      </p>
    )
  const p = view.data
  return (
    <ProposalCard
      proposal={p}
      status={p.status}
      approvals={p.approvals}
      required={p.required}
      chosen={p.option_id}
      onApprove={approve}
      onDeny={deny}
      busy={busy}
      disabledReason={disabledReason}
    >
      {children}
      {refusal && (
        <Alert variant="destructive">
          <CircleAlert />
          <AlertTitle>{refusal.moved ? "This case moved on" : "Not sent"}</AlertTitle>
          <AlertDescription>
            {refusal.message}
            {refusal.moved && ". Refresh to see where it is now."}
          </AlertDescription>
          {refusal.moved && (
            <AlertAction>
              <Button
                size="sm"
                variant="outline"
                onClick={() => void Promise.all([view.refetch(), onRefresh()])}
              >
                <RefreshCw />
                Refresh
              </Button>
            </AlertAction>
          )}
        </Alert>
      )}
    </ProposalCard>
  )
}

/** The agent's question: its last notification. */
function Question({ c }: { c: WorkItem }) {
  const asked = lastNotification(c)
  const text = asked?.body || asked?.subject || c.status_reason
  const to = asked?.to
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="leading-relaxed">
        {text || "The agent asked for information before it goes on."}
      </p>
      {(to || c.inquiry_sent_at) && (
        <p className="text-xs text-muted-foreground">
          Asked{to ? ` ${to}` : ""}
          {c.inquiry_sent_at ? ` ${timeAgo(c.inquiry_sent_at)}` : ""}.
        </p>
      )}
    </div>
  )
}

function lastNotification(c: WorkItem): { to?: string; subject?: string; body?: string } | null {
  const traces = c.agent_traces ?? []
  for (let t = traces.length - 1; t >= 0; t--) {
    const steps = segmentsOf(traces[t])
    for (let i = steps.length - 1; i >= 0; i--) {
      if (steps[i]?.evidence?.kind !== EvidenceKind.Notification) continue
      try {
        const input = JSON.parse(steps[i].tool_input ?? "{}")
        return { to: input.to, subject: input.subject, body: input.body ?? input.message }
      } catch {
        return null
      }
    }
  }
  return null
}
