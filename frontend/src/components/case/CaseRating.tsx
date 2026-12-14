// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useId, useState } from "react"
import { ChevronRight, ThumbsDown, ThumbsUp } from "lucide-react"
import { fetchCaseRatings, submitCaseRating, type RatingEvent } from "@/services/casesService"
import { Button } from "@sap-kit/app/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@sap-kit/app/ui/collapsible"
import { Field, FieldDescription, FieldLabel } from "@sap-kit/app/ui/field"
import { Textarea } from "@sap-kit/app/ui/textarea"
import { Toggle } from "@sap-kit/app/ui/toggle"
import { Tooltip, TooltipContent, TooltipTrigger } from "@sap-kit/app/ui/tooltip"
import { TONE_TEXT } from "@/lib/statusTone"
import { UserRating, type ActionLogEntry, type CaseRating as Rating } from "@/types/cases"
import { Status as LessonStatus, type LessonOutcome } from "@/types/generated-lessons"

type Verdict = "positive" | "negative"

/** Who started, approved or answered a run on the case: they may not rate it. */
export function caseParticipants(c: {
  run_initiators?: string[]
  action_log?: ActionLogEntry[]
}): Set<string> {
  const found = new Set(c.run_initiators ?? [])
  for (const e of c.action_log ?? []) {
    if (e.action?.startsWith("human_") && e.actor) found.add(e.actor)
  }
  return found
}

/** A rating counts when its rater held a role in the pack and took no part in a run. */
function counts(sub: string, r: Rating, participants: Set<string>): boolean {
  const roles = r.roles ?? { author: r.author === true }
  return !participants.has(sub) && !!(roles.author || roles.approver || roles.case_worker)
}

/** Counted positive raters minus counted negative ones: the score the exemplar builder ranks on. */
export function ratingScore(
  ratings: Record<string, Rating> | undefined,
  participants: Set<string> = new Set()
): number {
  return Object.entries(ratings ?? {}).reduce(
    (n, [sub, r]) =>
      !counts(sub, r, participants)
        ? n
        : n + (r.rating === UserRating.Positive ? 1 : r.rating === UserRating.Negative ? -1 : 0),
    0
  )
}

const NO_ONE = new Set<string>()

/** What happened to the comment, from the rating response's `lesson`. */
function lessonNote(lesson: LessonOutcome): string {
  if (lesson.status === LessonStatus.Proposed)
    return "Your comment is proposed as a lesson. The agent reads it only after another author of the pack approves it on the Lessons page."
  if (lesson.status === LessonStatus.Refused)
    return `The screen refused your comment as a lesson, so no run will read it.${lesson.reason ? ` ${lesson.reason}` : ""}`
  return `Your rating is saved, but your comment was not proposed as a lesson: ${lesson.reason ?? "the screen could not be reached. Rate again later to propose it."}`
}

/**
 * Rate the agent's work on a case, and see who else did.
 *
 * A rating is a vote on whether this case should teach the agent: the exemplar builder
 * ranks completed cases by net rating and never uses one scored below zero. One current
 * vote per operator; pressing a thumb again records a new one, and the old one stays in
 * the history. Someone who took part in a run on the case is refused by the server.
 */
export function CaseRating({
  caseId,
  ratings,
  mySub,
  participants = NO_ONE,
  author = false,
  getToken,
  onSaved,
}: {
  caseId: string
  ratings?: Record<string, Rating>
  /** The signed-in operator's `sub`, to show which thumb is theirs. */
  mySub?: string
  /** `caseParticipants(case)`: their ratings do not count. */
  participants?: Set<string>
  /** `mayAuthor(pack)`: a thumbs-down comment of theirs is proposed as a lesson. */
  author?: boolean
  /** `useApi()`: the token the API takes, renewed when stale, read before each request. */
  getToken: () => Promise<string>
  onSaved: () => void
}) {
  const id = useId()
  const mine = mySub ? ratings?.[mySub] : undefined
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lesson, setLesson] = useState<LessonOutcome | null>(null)
  // Starts as the comment already saved, so a thumb press keeps it unless it is cleared.
  const [comment, setComment] = useState(mine?.comment ?? "")
  const [open, setOpen] = useState(false)
  const [history, setHistory] = useState<RatingEvent[] | null>(null)
  const raters = Object.entries(ratings ?? {}).sort(([, a], [, b]) => b.at.localeCompare(a.at))
  const counted = raters.filter(([sub, r]) => counts(sub, r, participants)).length
  const score = ratingScore(ratings, participants)

  // Read when opened, and again after each save refreshes the case's ratings.
  useEffect(() => {
    if (!open) return
    let live = true
    getToken()
      .then(token => fetchCaseRatings(caseId, token))
      .then(items => live && setHistory(items))
      .catch(() => live && setHistory([]))
    return () => {
      live = false
    }
  }, [open, caseId, getToken, ratings])

  const rate = async (verdict: Verdict) => {
    setBusy(true)
    setError(null)
    setLesson(null)
    try {
      const saved = await submitCaseRating(
        caseId,
        verdict,
        comment.trim() || undefined,
        await getToken()
      )
      setLesson(saved?.lesson ?? null)
      onSaved()
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to submit rating")
    } finally {
      setBusy(false)
    }
  }

  const thumb = (verdict: Verdict) => {
    const Icon = verdict === "positive" ? ThumbsUp : ThumbsDown
    const label = verdict === "positive" ? "Good precedent" : "Bad precedent"
    return (
      <Tooltip key={verdict}>
        <TooltipTrigger
          render={
            <Toggle
              size="sm"
              pressed={mine?.rating === verdict}
              onPressedChange={() => rate(verdict)}
              disabled={busy}
              aria-label={label}
            />
          }
        >
          <Icon />
        </TooltipTrigger>
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
    )
  }

  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">Rating</h3>
      <div className="flex items-center gap-1 text-sm">
        {thumb("positive")}
        {thumb("negative")}
        <span className="ml-2 tabular-nums text-muted-foreground">
          {raters.length
            ? `${score > 0 ? "+" : ""}${score} from ${counted}` +
              (counted < raters.length ? ` of ${raters.length}` : "")
            : "Not rated"}
        </span>
      </div>
      <Field>
        <FieldLabel htmlFor={`${id}-comment`}>
          Comment <span className="font-normal text-muted-foreground">optional</span>
        </FieldLabel>
        <Textarea
          id={`${id}-comment`}
          value={comment}
          disabled={busy}
          maxLength={5000}
          rows={2}
          onChange={e => setComment(e.target.value)}
          placeholder="Why this rating"
        />
        <FieldDescription>
          {author
            ? "Sent with your thumb. On a thumbs-down, your comment becomes a proposed lesson: the agent reads it only after another author of the pack approves it."
            : "Sent with your thumb."}
        </FieldDescription>
      </Field>
      {lesson && (
        <p role="status" className="text-xs text-muted-foreground">
          {lessonNote(lesson)}
        </p>
      )}
      {raters.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-xs text-muted-foreground">
          {raters.map(([sub, r]) => (
            <li key={sub}>
              {r.rating === UserRating.Positive ? "Up" : "Down"} · {r.name}
              {counts(sub, r, participants) ? "" : " (not counted)"}
              {r.comment ? `: ${r.comment}` : ""}
            </li>
          ))}
        </ul>
      )}
      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger
          render={<Button variant="ghost" size="sm" className="h-auto self-start px-1 py-0.5" />}
        >
          <ChevronRight className={open ? "rotate-90" : ""} />
          History
        </CollapsibleTrigger>
        <CollapsibleContent>
          {history === null ? (
            <p className="text-xs text-muted-foreground">Loading…</p>
          ) : history.length === 0 ? (
            <p className="text-xs text-muted-foreground">No rating history.</p>
          ) : (
            <ol className="flex flex-col gap-0.5 text-xs text-muted-foreground">
              {history.map(e => (
                <li key={e.rating_id} className={e.valid ? "" : "line-through"}>
                  {e.value === "positive" ? "Up" : "Down"} · {e.source.name} ·{" "}
                  {new Date(e.created_at).toLocaleString()}
                  {e.valid ? "" : " (overridden)"}
                  {e.rationale ? `: ${e.rationale}` : ""}
                </li>
              ))}
            </ol>
          )}
        </CollapsibleContent>
      </Collapsible>
      {error && (
        <p role="alert" className={`text-xs ${TONE_TEXT.danger}`}>
          {error}
        </p>
      )}
    </div>
  )
}
