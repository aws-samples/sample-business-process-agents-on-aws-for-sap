// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useId, useState } from "react"
import { Link, Navigate, useSearchParams } from "react-router"
import { useAuth } from "react-oidc-context"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Tabs, TabsList, TabsTrigger } from "@sap-kit/app/ui/tabs"
import { Badge } from "@sap-kit/app/ui/badge"
import { Button } from "@sap-kit/app/ui/button"
import { Skeleton } from "@sap-kit/app/ui/skeleton"
import { Alert, AlertDescription, AlertTitle } from "@sap-kit/app/ui/alert"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@sap-kit/app/ui/empty"
import { Field, FieldDescription, FieldLabel } from "@sap-kit/app/ui/field"
import { NativeSelect, NativeSelectOption } from "@sap-kit/app/ui/native-select"
import { Textarea } from "@sap-kit/app/ui/textarea"
import { ReasonButton } from "@/components/ReasonButton"
import { When } from "@/components/When"
import { useApi } from "@/hooks/useApi"
import { useRegistry } from "@/hooks/useRegistry"
import { humanise, mayAuthor } from "@/lib/registry"
import { shortDate } from "@/lib/timeAgo"
import { fetchLessons, reviewLesson, type LessonAction } from "@/services/lessonsService"
import { LessonStatus, type LessonProposal } from "@/types/generated-lessons"

const TABS: { id: LessonStatus | "all"; label: string }[] = [
  { id: LessonStatus.Proposed, label: "Proposed" },
  { id: LessonStatus.Approved, label: "Approved" },
  { id: LessonStatus.Retired, label: "Retired" },
  { id: "all", label: "All" },
]
const isTab = (v: string | null): v is LessonStatus | "all" => TABS.some(t => t.id === v)

type Notice = { ok: boolean; text: string }

/** Epoch seconds, as the lesson routes send times, to the ISO string `When` takes. */
const iso = (s?: number) => (s ? new Date(s * 1000).toISOString() : undefined)

/** Why this caller may not approve, in the route's words; null when the route decides. */
function approveRefusal(l: LessonProposal): string | null {
  if (l.mine) return "You proposed this lesson, so another author must approve it"
  if (l.expired) return "This proposal expired unreviewed, so it cannot be approved"
  if (l.may_approve === false)
    return "You took part in a run on the case this lesson came from, so another author must approve it"
  return null
}

function outcome(action: LessonAction, written?: boolean): string {
  if (action === "approve")
    return written === false
      ? "Approved, but the lesson's Memory record could not be written, so runs do not read it yet. Approve it again, or an operator runs `ops.py lessons reconcile`."
      : "Approved. Runs read this lesson from now on."
  if (action === "reject") return "Rejected. No run reads this lesson."
  return "Retired. Runs no longer read this lesson; a run already under way keeps what it read."
}

/**
 * Lessons: the review queue of the packs the caller authors (`GET /lessons`). A lesson is an
 * author's thumbs-down comment, which runs read only after a second author approves it. Only a
 * pack author reaches this page; the routes decide every action again.
 */
export default function LessonsPage() {
  const [params, setParams] = useSearchParams()
  const auth = useAuth()
  const getToken = useApi()
  const queryClient = useQueryClient()
  const registry = useRegistry()
  const authored = registry.packs.filter(mayAuthor)
  const statusParam = params.get("status")
  // A proposed lesson is the one that needs a person, so the page opens there.
  const status = isTab(statusParam) ? statusParam : LessonStatus.Proposed
  const packId = params.get("pack") ?? ""
  const [notice, setNotice] = useState<Notice | null>(null)

  const lessons = useQuery({
    queryKey: ["lessons", status, packId],
    queryFn: async () =>
      fetchLessons(
        { status: status === "all" ? undefined : status, packId: packId || undefined },
        await getToken()
      ),
    enabled: auth.isAuthenticated && authored.length > 0,
  })

  if (registry.resolved && authored.length === 0) return <Navigate to="/cases" replace />

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }
  const items = lessons.data?.items ?? []

  return (
    <div className="flex h-full flex-col">
      <h1 className="sr-only">Lessons</h1>
      <div className="flex flex-none items-center gap-2 border-b px-6">
        <Tabs value={status} onValueChange={v => set("status", String(v))}>
          <TabsList variant="line" className="h-(--toolbar-height)">
            {TABS.map(t => (
              <TabsTrigger key={t.id} value={t.id}>
                {t.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <NativeSelect
          size="sm"
          className="ml-auto"
          aria-label="Pack"
          value={packId}
          onChange={e => set("pack", e.target.value)}
        >
          <NativeSelectOption value="">Every pack</NativeSelectOption>
          {authored.map(p => (
            <NativeSelectOption key={p.id} value={p.id}>
              {p.display_name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-6 pb-ask">
        {notice &&
          (notice.ok ? (
            <p role="status" className="text-sm">
              {notice.text}
            </p>
          ) : (
            <Alert variant="destructive">
              <AlertDescription>{notice.text}</AlertDescription>
            </Alert>
          ))}
        {lessons.isError ? (
          <Alert variant="destructive">
            <AlertTitle>Couldn&apos;t load the lessons</AlertTitle>
            <AlertDescription>{(lessons.error as Error).message}</AlertDescription>
          </Alert>
        ) : !lessons.data ? (
          <div className="flex flex-col gap-2" aria-busy="true">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-24 w-full" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>No lessons here</EmptyTitle>
              <EmptyDescription>
                A pack author&apos;s comment on a thumbs-down rating is proposed here as a lesson.
                Runs read it only after another author of the pack approves it.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <ul className="flex flex-col gap-3">
            {items.map(l => (
              <LessonItem
                key={l.proposal_id}
                lesson={l}
                packName={registry.byId[l.pack_id]?.display_name ?? l.pack_id}
                onNotice={setNotice}
                onChanged={() => queryClient.invalidateQueries({ queryKey: ["lessons"] })}
              />
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

function LessonItem({
  lesson: l,
  packName,
  onNotice,
  onChanged,
}: {
  lesson: LessonProposal
  packName: string
  onNotice: (n: Notice) => void
  onChanged: () => Promise<void>
}) {
  const id = useId()
  const getToken = useApi()
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<"reject" | "retire" | null>(null)
  const [reason, setReason] = useState("")

  const act = async (action: LessonAction, why?: string) => {
    setBusy(true)
    try {
      const out = await reviewLesson(l.proposal_id, action, why, await getToken())
      onNotice({ ok: true, text: outcome(action, out.written) })
      await onChanged()
    } catch (e) {
      onNotice({ ok: false, text: e instanceof Error ? e.message : `Failed to ${action}` })
    } finally {
      setBusy(false)
    }
  }

  const unwritten = l.status === LessonStatus.Approved && !l.memory_record_id
  return (
    <li className="flex flex-col gap-3 rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge variant="secondary">{humanise(l.status)}</Badge>
        {l.expired && <Badge variant="destructive">Expired</Badge>}
        {l.mine && l.status === LessonStatus.Proposed && (
          <Badge variant="outline">Needs another author</Badge>
        )}
        <span className="text-muted-foreground">
          {packName} · {humanise(l.process_type)} ·{" "}
          {l.scope_vendor === "all" ? "Every supplier" : `Supplier ${l.scope_vendor}`}
        </span>
      </div>
      {/* Plain text, never Markdown or HTML: a lesson is someone's words that runs will read. */}
      <p className="text-sm break-words whitespace-pre-wrap">
        {l.text || (
          <span className="text-muted-foreground italic">Text removed by an operator</span>
        )}
      </p>
      <p className="text-xs text-muted-foreground">
        Proposed by {l.proposed_by_name} <When at={iso(l.created_at)} />
        {l.source_case && (
          <>
            {" "}
            from case{" "}
            <Link
              className="font-mono underline"
              to={`/cases/${encodeURIComponent(l.source_case)}`}
            >
              {l.source_case}
            </Link>
          </>
        )}
        {" · "}
        {/* A date, not `When`: its relative form reads a future time as "just now". */}
        {l.expired ? "expired" : "expires"}{" "}
        <time dateTime={iso(l.expires_at)}>{shortDate(new Date(l.expires_at * 1000))}</time>
        {l.approved_by_name && (
          <>
            {" · approved by "}
            {l.approved_by_name} <When at={iso(l.approved_at)} />
          </>
        )}
        {l.retired_reason && (
          <>
            {` · ${humanise(l.retired_reason)}`}
            {l.retired_by === "guardrail"
              ? " by the screen"
              : l.retired_by_name
                ? ` by ${l.retired_by_name}`
                : ""}
            {l.retired_note ? `: ${l.retired_note}` : ""}
          </>
        )}
      </p>
      {unwritten && (
        <p className="text-xs text-muted-foreground">
          Runs do not read this lesson yet: its Memory record is not written. Approve it again to
          write it.
        </p>
      )}
      {l.source_withdrawn && (
        <p className="text-xs text-muted-foreground">
          The rating it came from was changed. Runs keep reading it until an author retires it.
        </p>
      )}

      {(l.status === LessonStatus.Proposed || l.status === LessonStatus.Approved) && (
        <div className="flex flex-wrap gap-2">
          {(l.status === LessonStatus.Proposed || unwritten) && (
            <ReasonButton
              size="sm"
              reason={l.status === LessonStatus.Proposed ? approveRefusal(l) : null}
              disabled={busy}
              onClick={() => void act("approve")}
            >
              {unwritten ? "Approve again" : "Approve"}
            </ReasonButton>
          )}
          {l.status === LessonStatus.Proposed ? (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsking("reject")}>
              Reject
            </Button>
          ) : (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsking("retire")}>
              Retire
            </Button>
          )}
        </div>
      )}
      {asking && (
        <form
          className="flex flex-col gap-2"
          onSubmit={e => {
            e.preventDefault()
            if (reason.trim()) void act(asking, reason.trim())
          }}
        >
          <Field>
            <FieldLabel htmlFor={`${id}-reason`}>
              Why {asking === "reject" ? "reject" : "retire"} it
            </FieldLabel>
            <Textarea
              id={`${id}-reason`}
              value={reason}
              maxLength={500}
              rows={2}
              required
              onChange={e => setReason(e.target.value)}
            />
            <FieldDescription>
              Kept on the lesson&apos;s record. Up to 500 characters.
            </FieldDescription>
          </Field>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={busy || !reason.trim()}>
              {asking === "reject" ? "Reject lesson" : "Retire lesson"}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setAsking(null)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </li>
  )
}
