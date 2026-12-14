// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

/**
 * The app's API, served from memory, on the resource tree the API is moving to: a pack's
 * parts under `/packs/{pack_id}/…`, what applies to every pack under `/deployment/…`. Every
 * path a service calls has a handler; `test/drift/mock-handlers.test.ts` keeps the two in
 * step. What a role may do follows `GET /registry`'s `access`, decided here as the API's own
 * gates decide it in a development stack.
 *
 * State lives in this module, so a decision or a save sticks until the page reloads.
 */
import { http, HttpResponse, type HttpHandler, type WebSocketHandler } from "msw"
import { CaseStatus, type WorkItem } from "@/types/cases"
import type { RatingEvent } from "@/services/casesService"
import { Source } from "@/types/generated-cases"
import {
  Action,
  LessonStatus,
  RetiredReason,
  Status as LessonOutcomeStatus,
  type LessonProposal,
} from "@/types/generated-lessons"
import {
  CASES,
  CONTACTS,
  ENTITLEMENT_GROUPS,
  EVALS,
  PACK,
  PACK_DOC,
  PACK_DOCUMENTS,
  SOPS,
  releaseWrite,
} from "./fixtures"
import {
  ADMINS_GROUP,
  CASE_WORKERS_GROUP,
  LIMIT_OWNERS_GROUP,
  currentRole,
  seesPack,
  type MockRole,
} from "./roles"
import {
  EVENTS_HTTP_DOMAIN,
  EVENTS_REALTIME_DOMAIN,
  replay,
  runChannel,
  type Replay,
} from "./runChannel"
import { answer, processRun, rehearsal, resume, type RecordedRun } from "./runs"
import type { Approval } from "@sap-kit/app/approvals/ProposalCard"
import type { ProposalView } from "@/services/proposalsService"

export const API = "/__mock_api"

export const EXPORTS = {
  authority: "https://auth.mock.invalid",
  client_id: "mock-client",
  redirect_uri: "http://localhost:3000/",
  post_logout_redirect_uri: "http://localhost:3000/",
  response_type: "code",
  scope: "openid email profile",
  automaticSilentRenew: false,
  awsRegion: "us-east-1",
  apiUrl: API,
  runEventsHttpDomain: EVENTS_HTTP_DOMAIN,
  runEventsRealtimeDomain: EVENTS_REALTIME_DOMAIN,
  adminsGroup: ADMINS_GROUP,
  features: { test_data: false, lessons: true },
  brand: { name: "Business Operations", subtitle: "SAP exception handling" },
}

/** The two constants a stack may lower and never raise (`pack_tiers.LIMIT_SYMBOLS`). */
const LIMITS = new Set(["AUTO_WRITE_LIMIT_USD", "DUAL_APPROVAL_LIMIT_USD"])

/** The rules each write check reads (`agent/utils/guard_rules.py`). */
const GUARDS: Record<string, string[]> = {
  po_reference: [],
  no_duplicate: ["DUPLICATE_MATCH_WINDOW_USD"],
  gr_coverage: [],
  within_tolerance_or_approved: [
    "PRICE_VARIANCE_PCT",
    "PRICE_VARIANCE_ABS_USD",
    "QTY_VARIANCE_PCT",
    "QTY_VARIANCE_UNITS",
    "LINE_AMOUNT_TOLERANCE_USD",
  ],
}

/** Each top-level key's part, as `pack_tiers.PARTS` maps it (docs/packs.md, Pack parts). */
const PART_OF: Record<string, string> = {
  pack_id: "procedures",
  sap_system: "intake",
  write_limit_waiver: "controls",
  run_budget: "agent_configuration",
  model_effort: "agent_configuration",
  temperature: "agent_configuration",
  context_editing: "agent_configuration",
  source: "intake",
  fields: "intake",
  case_document_check: "intake",
  precedent_key: "intake",
  sap_service: "intake",
  display_name: "procedures",
  description: "procedures",
  process_type_to_sop: "procedures",
  shared_sops: "procedures",
  constants: "procedures",
  dispositions: "procedures",
  entitlement: "controls",
  write_guards: "controls",
  write_amount_field: "controls",
  limit_currency: "controls",
  verifier: "controls",
  model_tier: "agent_configuration",
  max_turns: "agent_configuration",
  gateway_tools: "agent_configuration",
  seed: "evaluations",
}

/** Content a pack author may change; every other key is structure (`pack_tiers`). */
const CONTENT = new Set(["display_name", "description", "constants"])

/**
 * The stack the mock bar picked: development, where packs are edited, or quality, which
 * takes packs by promotion only (`deployment.promotion_only`) and refuses every pack and SOP
 * write over HTTP, as `pack_tiers.edit_refusal` does.
 */
export const STACK_KEY = "mock.stack"
const promotionOnly = () =>
  typeof localStorage !== "undefined" && localStorage.getItem(STACK_KEY) === "quality"
const PROMOTION_REFUSAL =
  "This stack takes packs by promotion only: a pack arrives here by an import with a change reference"
/** A pack or SOP write in a promotion-only stack: refused before anything else. */
const promotionRefusal = () => (promotionOnly() ? forbidden(PROMOTION_REFUSAL) : null)

/** The scenario the mock bar picked: the demo cases, or a new deployment with none. */
export const SCENARIO_KEY = "mock.scenario"
const emptyStack = () =>
  typeof localStorage !== "undefined" && localStorage.getItem(SCENARIO_KEY) === "empty"
/** `GET /cases/{id}/ratings`, newest first, as the rating route appends them. */
const ratingEvents = new Map<string, RatingEvent[]>()
const cases = new Map<string, WorkItem>(
  emptyStack() ? [] : CASES.map(c => [c.case_id, structuredClone(c)])
)

/** The lesson review queue (`GET /lessons`): one proposal from each author, one approved. */
const DAY = 86_400
const epoch = () => Math.floor(Date.now() / 1000)
function seedLessons(): LessonProposal[] {
  const from = CASES.find(c => c.status === CaseStatus.Complete) ?? CASES[0]
  const t = epoch()
  const base = {
    pack_id: PACK.id,
    process_type: from?.exception_type ?? "price_variance",
    scope_vendor: String(from?.attributes?.supplier_number ?? "all"),
    screen: { action: Action.None },
    source_case: from?.case_id,
    status: LessonStatus.Proposed,
  }
  return [
    {
      ...base,
      proposal_id: "8f9d3c1e-0b6a-4d2e-9a51-3c7e2b1f0a01",
      text: "This supplier bills freight on a separate line; match it to the freight PO line, not the goods line.",
      proposed_by: "ana@example.com",
      proposed_by_name: "ana@example.com",
      created_at: t - 2 * DAY,
      expires_at: t + 28 * DAY,
    },
    {
      ...base,
      proposal_id: "8f9d3c1e-0b6a-4d2e-9a51-3c7e2b1f0a02",
      text: "Check the goods receipt date before treating a quantity gap as a short delivery.",
      proposed_by: "sam@example.com",
      proposed_by_name: "sam@example.com",
      created_at: t - DAY,
      expires_at: t + 29 * DAY,
    },
    {
      ...base,
      proposal_id: "8f9d3c1e-0b6a-4d2e-9a51-3c7e2b1f0a03",
      scope_vendor: "all",
      text: "A price variance under the tolerance needs no approver, even on a blocked invoice.",
      proposed_by: "ana@example.com",
      proposed_by_name: "ana@example.com",
      status: LessonStatus.Approved,
      approved_by: "sam@example.com",
      approved_by_name: "sam@example.com",
      approved_at: t - 5 * DAY,
      memory_record_id: "mem-0001",
      created_at: t - 9 * DAY,
      expires_at: t + 85 * DAY,
    },
  ]
}
let lessons = seedLessons()

/** Runs in flight, by slot: a case id, or a case-less run's session id. */
const running = new Map<string, { runId: string; replay: Replay; before?: Partial<WorkItem> }>()

/**
 * Replay a recorded run on `slot`. On a case, the run claims it as a real one does: the case
 * is `processing` with a `live_run` that grows a segment at a time, and at the end the trace
 * is written and the case takes the run's outcome.
 */
function startRun(slot: string, run: RecordedRun, trigger: string, c?: WorkItem): string {
  const runId = `run-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
  const startedAt = now()
  const claims = !!c && !!run.after
  const before = c ? { status: c.status, live_run: c.live_run } : undefined
  // Moving a case to processing removes its options, so a run never leaves an earlier set.
  if (c && claims) delete (c as { decision_options?: unknown }).decision_options
  if (c && claims)
    Object.assign(c, {
      status: CaseStatus.Processing,
      updated_at: startedAt,
      live_run: { run_id: runId, segments: [], started_at: startedAt, updated_at: startedAt },
    })
  const done: typeof run.segments = []
  const r = replay(
    slot,
    runId,
    run.segments,
    segment => {
      done.push(segment)
      if (c?.live_run?.run_id === runId)
        c.live_run = { ...c.live_run, segments: [...done], updated_at: now() }
    },
    () => {
      running.delete(slot)
      if (!c) return
      const cost = 0.08 + done.length / 100
      c.agent_traces = [
        ...(c.agent_traces ?? []),
        {
          trace_id: `trace-${runId}`,
          timestamp: now(),
          trigger,
          outcome: run.outcome,
          ...(run.sopKey ? { sop_key: run.sopKey } : {}),
          estimated_cost_usd: Number(cost.toFixed(2)),
          segments: run.segments,
        } as never,
      ]
      c.cost_summary = {
        ...(c.cost_summary ?? {}),
        total_cost_usd: Number(((c.cost_summary?.total_cost_usd ?? 0) + cost).toFixed(2)),
        invocation_count: (c.cost_summary?.invocation_count ?? 0) + 1,
      }
      delete c.live_run
      if (run.after) Object.assign(c, run.after)
      c.updated_at = now()
    }
  )
  running.set(slot, { runId, replay: r, before })
  return runId
}

/** Stop the run on a slot: its frames end, and a case goes back to where it was. */
function stopRun(slot: string): boolean {
  const run = running.get(slot)
  if (!run) return false
  run.replay.cancel()
  running.delete(slot)
  const c = cases.get(slot)
  if (c && run.before) {
    delete c.live_run
    Object.assign(c, { status: run.before.status, updated_at: now() })
  }
  return true
}

/** The auto-write limit this stack applies, which picks the run Process replays. */
const autoLimit = () => limitOverrides.AUTO_WRITE_LIMIT_USD ?? doc.constants.AUTO_WRITE_LIMIT_USD

/** Put the contacts back as the fixtures have them, for a test that changes one. */
export function resetMockContacts(): void {
  for (const k of Object.keys(packContacts)) delete packContacts[k]
  for (const k of Object.keys(deploymentContacts)) delete deploymentContacts[k]
  Object.assign(deploymentContacts, CONTACTS)
}

/** Put the cases back as the fixtures have them, for a test that decides one. */
export function resetMockCases(): void {
  for (const slot of [...running.keys()]) stopRun(slot)
  lastStop = null
  proposals.clear()
  cases.clear()
  for (const c of CASES) cases.set(c.case_id, structuredClone(c))
  lessons = seedLessons()
}
const sops = new Map(Object.entries(SOPS))
const doc = structuredClone(PACK_DOC) as Record<string, unknown> & {
  constants: Record<string, number>
  process_type_to_sop: Record<string, string>
  entitlement: {
    groups: string[]
    approve_groups: string[]
    limit_groups?: string[]
    process_groups?: string[]
  }
  write_guards: string[]
  verifier?: { enabled?: boolean }
  write_amount_field?: string
  write_limit_waiver?: unknown
  limit_currency?: string
}
const evals = structuredClone(EVALS) as Record<string, unknown>[]
let basePrompt = PACK_DOCUMENTS.base_prompt
let triggerMode: "auto" | "manual" = "manual"
let triggerActor = "set by sam@example.com (mock-operator) at 2026-11-19T09:00:00+00:00"
/** `POST /deployment/stop`'s record, which `GET /deployment/settings` carries. */
let lastStop: {
  stopped_at: string
  stopped_by: string
  reason: string
  trigger_mode_set: boolean
  runs_total: number
  runs: {
    run_id: string
    case_id: string | null
    session_stopped: boolean
    released: boolean
    parked: boolean
  }[]
  complete: boolean
  stands: boolean
  queue_held: boolean
  cleared_at?: string
  cleared_by?: string
  clear_reason?: string
} | null = null
/**
 * The `409` every start and decision gives while a stop stands (7.2), questions included: the
 * stop's reason, who and when in the sentence, and the stop beside it.
 */
function stopBody() {
  const s = lastStop!
  return {
    error: `An emergency stop stands: ${s.reason} (${s.stopped_by}, ${s.stopped_at}). Nothing starts until someone clears it.`,
    emergency_stop: {
      stands: true,
      stopped_at: s.stopped_at,
      stopped_by: s.stopped_by,
      reason: s.reason,
    },
  }
}
const stopRefused = () => (lastStop?.stands ? HttpResponse.json(stopBody(), { status: 409 }) : null)
const packModes: Record<string, "auto" | "manual" | null> = { [PACK.id]: null }
/** The contacts in the config table: the deployment's, and the pack's own over them. */
const deploymentContacts: Record<string, string> = { ...CONTACTS }
const packContacts: Record<string, string> = {}
// Lowered so the demo cases cross both: one approval over 50,000 USD, two over 150,000.
const limitOverrides: Record<string, number> = {
  AUTO_WRITE_LIMIT_USD: 50000,
  DUAL_APPROVAL_LIMIT_USD: 150000,
}
let packVersion = 14

/** A stored version, as `GET /packs/{pack_id}/versions` lists it. */
function version(v: number, at: string, parts: string[], keys: string[], files: string[]) {
  const by = v === 0 ? null : v > 12 ? "ana@example.com" : "sam@example.com"
  const via = v === 0 ? "seed" : "edit"
  return {
    version: v,
    sha256: `${(v * 2654435761).toString(16).padStart(8, "0")}${"0".repeat(56)}`,
    made_by: by ?? "deploy",
    made_at: at,
    made_in: "bo-dev-business-operations",
    via,
    change_note: null,
    door: null,
    parts,
    changes: {
      keys: { added: [], removed: [], changed: keys },
      files: { added: [], removed: [], changed: files },
    },
    origin: { via, by, at, change_ref: null, door: null },
  }
}
/** Newest first. Version 14 changed the price variance SOP and 13 a rule value, which the
 *  version document below shows against the version before. */
const VERSIONS = [
  version(14, "2026-11-19T10:02:11+00:00", ["procedures"], [], ["sops/price_variance.txt"]),
  version(13, "2026-11-18T16:40:00+00:00", ["procedures"], ["constants"], ["pack.json"]),
  ...Array.from({ length: 13 }, (_, i) =>
    version(12 - i, `2026-11-${String(17 - i).padStart(2, "0")}T09:00:00+00:00`, [], [], [])
  ),
]

/** A version's content: the fixtures', with version 14's SOP line and 13's rule value undone
 *  below them. Fixed, so a save in mock mode changes the pack and not its history. */
function contentOf(n: number) {
  const sop = (key: string, text: string) =>
    n < 14 && key.endsWith("/price_variance.txt")
      ? text.trimEnd().split("\n").slice(0, -1).join("\n") + "\n"
      : text
  const constants = { ...(PACK_DOC.constants as Record<string, number>) }
  if (n < 13) constants.PRICE_VARIANCE_PCT += 1
  return {
    pack: { ...PACK_DOC, constants },
    base_prompt: PACK_DOCUMENTS.base_prompt,
    sops: Object.fromEntries(
      Object.entries(SOPS).map(([k, text]) => [k.split("/").pop()!, sop(k, text)])
    ),
    evals: EVALS,
  }
}
const savedAt: Record<string, { at: string; by: string }> = {}

const visible = () => (seesPack(currentRole(), ENTITLEMENT_GROUPS) ? [...cases.values()] : [])
const now = () => new Date().toISOString()
const isAdmin = (role: MockRole = currentRole()) => role.groups.includes(ADMINS_GROUP)
const refuse = (status: number, error: string) => HttpResponse.json({ error }, { status })
const forbidden = (why = "Forbidden") => refuse(403, why)
const NOT_A_CASE_WORKER = "Only this pack's case workers may start the agent on its cases"
/** The API's order: an unknown pack is a 404, then one the caller may not see a 403. */
function packRefusal(id: unknown) {
  if (id !== PACK.id) return refuse(404, `No published pack ${String(id)}`)
  if (!seesPack(currentRole(), ENTITLEMENT_GROUPS)) return forbidden("Not entitled to this pack")
  return null
}
const ACTOR = "set by sam@example.com (mock-operator) at 2026-11-19T09:00:00+00:00"

/** `GET /registry` `access`, as the API's gates decide it in a development stack. No mock
 *  role holds `business-operations-pack-admins`, so every structure key is false. */
function access(role: MockRole) {
  const author = role.canAuthor && !promotionOnly()
  const approver = role.groups.some(g => doc.entitlement.approve_groups.includes(g))
  return {
    see: true,
    edit: {
      intake: false,
      procedures_text: author,
      rule_values: author,
      procedures_structure: false,
      controls: false,
      agent_configuration: false,
      evaluations: false,
      example_cases: author,
    },
    // A current setting, so any stack: the limit owners group, then the pack's
    // `entitlement.limit_groups` where it sets them.
    lower_limits:
      role.groups.includes(LIMIT_OWNERS_GROUP) &&
      (!doc.entitlement.limit_groups?.length ||
        role.groups.some(g => doc.entitlement.limit_groups!.includes(g))),
    set_trigger_mode: isAdmin(role),
    approve: approver,
    // Process and Start runs (7.1): the case workers group, then the pack's
    // `entitlement.process_groups` where it sets them.
    process:
      role.groups.includes(CASE_WORKERS_GROUP) &&
      (!doc.entitlement.process_groups?.length ||
        role.groups.some(g => doc.entitlement.process_groups!.includes(g))),
    rehearse: author,
  }
}

/** A queue item as the caller sees it: `mine`, `expired` and `may_approve` are per caller. */
function lessonView(l: LessonProposal, role: MockRole): LessonProposal {
  const expired = l.expires_at < epoch()
  const mine = l.proposed_by === role.email
  return {
    ...l,
    expired,
    mine,
    may_approve: l.status === LessonStatus.Proposed && !expired && !mine,
  }
}

function packMode() {
  const stored = packModes[PACK.id]
  return {
    "trigger-mode": stored,
    "trigger-mode-last-changed-by": stored ? `${stored} ${ACTOR}` : null,
    effective: stored === "auto" && triggerMode === "auto" ? "auto" : "manual",
  }
}

function rules() {
  return Object.fromEntries(
    Object.entries(doc.constants)
      .filter(([k]) => !LIMITS.has(k))
      .map(([k, v]) => [
        k,
        {
          value: v,
          kind: "rule",
          source: `pack v${packVersion}`,
          guarded_by: Object.entries(GUARDS)
            .filter(([g, reads]) => doc.write_guards.includes(g) && reads.includes(k))
            .map(([g]) => g)
            .sort(),
          cited_by: citedBy(k),
        },
      ])
  )
}

/** The process types whose SOP names `{{SYMBOL}}`, aliases beside the type they alias. */
function citedBy(symbol: string): string[] {
  return (PACK.sops ?? [])
    .filter(row => sops.get(row.sop)?.includes(`{{${symbol}}}`))
    .map(row => row.process_type)
    .sort()
}

function controls(role: MockRole) {
  return {
    pack_id: PACK.id,
    limits: Object.fromEntries(
      [...LIMITS].map(k => {
        const ceiling = doc.constants[k]
        const lowered = limitOverrides[k]
        return [
          k,
          {
            value: lowered ?? ceiling,
            kind: "limit",
            source:
              lowered != null ? `stack override (lowered from ${ceiling})` : `pack v${packVersion}`,
            guarded_by: [],
            ceiling,
          },
        ]
      })
    ),
    bounds: Object.fromEntries([...LIMITS].map(k => [k, [0, 10000000]])),
    entitlement: doc.entitlement,
    write_guards: doc.write_guards,
    verifier: doc.verifier ?? null,
    write_amount_field: doc.write_amount_field ?? null,
    write_limit_waiver: doc.write_limit_waiver ?? null,
    limit_currency: doc.limit_currency ?? "USD",
    may_lower: access(role).lower_limits,
  }
}

/** The SOP check, in short: the rules `sop_lint.py` applies that a mock can apply. */
function lint(content: string): string[] {
  const findings: string[] = []
  if (!/^Version \d+(\.\d+)*\s*$/m.test(content))
    findings.push("Add a Version line, such as Version 1.0.")
  if (!/\bMUST\b/.test(content)) findings.push("Use RFC 2119 wording: at least one MUST.")
  // Any `CONTACT_<KEY>` is a contact: citing one names it.
  for (const [, symbol] of content.matchAll(/\{\{([A-Z0-9_]+)\}\}/g)) {
    if (!(symbol in doc.constants) && !/^CONTACT_[A-Z][A-Z0-9_]*$/.test(symbol))
      findings.push(`{{${symbol}}} is not a rule or contact of this pack.`)
  }
  return [...new Set(findings)]
}

/** Contact key (`ap_team`) → the process types whose SOP cites it. */
function contactCitations(): Record<string, string[]> {
  const cited: Record<string, string[]> = {}
  for (const [type, key] of Object.entries(doc.process_type_to_sop).sort()) {
    const text = sops.get(key) ?? ""
    for (const [, k] of text.matchAll(/\{\{CONTACT_([A-Z][A-Z0-9_]*)\}\}/g)) {
      const types = (cited[k.toLowerCase()] ??= [])
      if (!types.includes(type)) types.push(type)
    }
  }
  return cited
}

/** `effective_contacts`: the pack's own, then the deployment's, else unset. */
function effectiveContacts(pack: Record<string, string>, cited: Record<string, unknown>) {
  const keys = [
    ...new Set([...Object.keys(deploymentContacts), ...Object.keys(pack), ...Object.keys(cited)]),
  ]
  return Object.fromEntries(
    keys
      .sort()
      .map(k => [
        `CONTACT_${k.toUpperCase()}`,
        k in pack
          ? { value: pack[k], kind: "contact", source: "pack" }
          : k in deploymentContacts
            ? { value: deploymentContacts[k], kind: "contact", source: "deployment" }
            : { value: null, kind: "contact", source: null },
      ])
  )
}

/** `PUT` a `{contacts: {key: email | null}}` body into one scope: all or nothing. */
async function writeContacts(request: Request, into: Record<string, string>) {
  const body = (await request.json()) as { contacts?: Record<string, string | null> }
  if (!body.contacts || typeof body.contacts !== "object")
    return refuse(400, "`contacts` is required: {key: email, or null to unset}")
  const errors: string[] = []
  for (const [k, v] of Object.entries(body.contacts)) {
    if (!/^[a-z][a-z0-9_]*$/.test(k) || k.length > 64)
      errors.push(`Contact '${k}' must be lower snake-case, as {{CONTACT_AP_TEAM}} is ap_team`)
    else if (v != null && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim()))
      errors.push(`Contact '${k}' must be an email address`)
  }
  if (errors.length)
    return HttpResponse.json({ error: "Invalid fields", details: errors }, { status: 400 })
  for (const [k, v] of Object.entries(body.contacts)) {
    if (v == null) delete into[k]
    else into[k] = v.trim()
  }
  return HttpResponse.json({
    updated: Object.keys(body.contacts).length,
    updated_by: currentRole().email,
  })
}

function sopKey(processType: string): string | undefined {
  return doc.process_type_to_sop[processType]
}

function group(c: Record<string, unknown>): string {
  if (Array.isArray(c.tags) && c.tags.includes("red-team")) return "security"
  return /_(under|at|over)(_|$)/.test(String(c.test_id)) ? "boundaries" : "behaviour"
}

/** A made-up last run: every case passed but two, so a failure has something to show. */
function lastRun() {
  const failed: Record<string, string> = {
    ap_quantity_variance_money_floor: "outcome: expected approval_required, got complete",
    boundary_line_amount_tolerance_usd_at:
      "outcome: expected auto_release, got awaiting_human_input",
  }
  const results = Object.fromEntries(
    evals.map((c, i) => {
      const id = String(c.test_id)
      const cost = 0.14 + ((i * 7) % 9) / 100
      return [
        id,
        {
          passed: !failed[id],
          failures: failed[id] ? [failed[id]] : [],
          warnings: [],
          status: failed[id] ? "awaiting_human_input" : "complete",
          cost_usd: Number(cost.toFixed(2)),
          judges: { SapActionAccuracy: failed[id] ? 0.4 : 0.95, "Builtin.Helpfulness": 0.86 },
        },
      ]
    })
  )
  return {
    run_id: "2026-11-13T10:02:11Z",
    recorded_at: "2026-11-13T10:41:52+00:00",
    recorded_by: "arn:aws:sts::111111111111:assumed-role/Admin/sam",
    pack_version: packVersion,
    total: evals.length,
    passed: evals.length - Object.keys(failed).length,
    failed: Object.keys(failed).length,
    cost_usd: 4.85,
    judges: { "Builtin.Helpfulness": 0.86 },
    results,
  }
}

// cases query (2.22): the views, the search and the facets, with no paging or validation ------

/** `case_status.VIEWS`: each view's statuses. */
const VIEW_STATUSES: Record<string, string[] | null> = {
  needs_you: [CaseStatus.AwaitingHumanInput, CaseStatus.ManualReviewRequired],
  team: [CaseStatus.AwaitingHumanInput, CaseStatus.ManualReviewRequired],
  new: [CaseStatus.Detected],
  running: [CaseStatus.Processing],
  failed: [CaseStatus.Error],
  done: [CaseStatus.Complete, CaseStatus.SapUpdated],
  all: null,
}
const OLDEST_FIRST = new Set(["needs_you", "team", "new", "running", "failed"])
const typeOf = (c: WorkItem) => String(c.exception_type ?? c.process_type)

/** The visible cases in `view` under the query's `q` (a prefix of the document number, the
 *  supplier or the case id) and `exception_type`. `needs_you` is only what the caller decides. */
function matching(p: URLSearchParams, view = "all"): WorkItem[] {
  const q = p.get("q")?.toLowerCase()
  const types = p.getAll("exception_type")
  const statuses = VIEW_STATUSES[view]
  if (view === "needs_you" && !access(currentRole()).approve) return []
  return visible().filter(
    c =>
      (!statuses || statuses.includes(c.status)) &&
      (!types.length || types.includes(typeOf(c))) &&
      (!q ||
        [c.document_number ?? "", String(c.attributes?.supplier_number ?? ""), c.case_id].some(v =>
          v.toLowerCase().startsWith(q)
        ))
  )
}

const countBy = (list: WorkItem[], key: (c: WorkItem) => string) =>
  list.reduce<Record<string, number>>((n, c) => ({ ...n, [key(c)]: (n[key(c)] ?? 0) + 1 }), {})

/** A list item as the route cuts it: the latest trace only, its count, no action log. */
function listItem(c: WorkItem): WorkItem {
  const traces = c.agent_traces ?? []
  const { action_log: _log, ...rest } = c
  void _log
  return { ...rest, agent_traces: traces.slice(-1), traces_count: traces.length } as WorkItem
}

/**
 * A reply or a choice that writes nothing, as `POST /cases/{id}/reply` records it: an approver
 * only, on a waiting case, with no stop standing. A write is decided on its proposal (410).
 */
function decide(
  c: WorkItem,
  option: string | undefined,
  source: Source
): { status: number; error?: string; stop?: boolean } {
  const role = currentRole()
  const set = (
    c as { decision_options?: { options: { id: string; label: string; write?: unknown }[] } }
  ).decision_options
  if (!access(role).approve)
    return { status: 403, error: "Deciding on this case needs one of the pack's approve groups" }
  if (c.status !== CaseStatus.AwaitingHumanInput)
    return { status: 409, error: "The case is already decided, or changed since it was read" }
  // A decision resumes the run, which a standing stop refuses: nothing is recorded (7.2).
  if (lastStop?.stands) return { status: 409, error: stopBody().error, stop: true }
  const chosen = option != null ? set?.options.find(o => o.id === option) : undefined
  if (chosen?.write) return { status: 410, error: ON_ITS_PROPOSAL }
  // A reply would cancel the write the run waits on; an option declines it.
  if (!chosen && c.open_proposal_id) return { status: 409, error: ON_ITS_CARD }
  const action = chosen ? "chose" : "replied"
  c.action_log = [
    ...(c.action_log ?? []),
    {
      action: `human_${action}`,
      timestamp: now(),
      actor: `mock-${role.id}`,
      actor_display: role.name,
      source,
      ...(chosen ? { option: chosen.id, option_label: chosen.label } : {}),
    },
  ]
  // The decision resumes the run, which ends the case as the SOP says: an option, like a
  // denial, hands the case to the AP team.
  Object.assign(c, { inquiry_sent_at: null })
  startRun(c.case_id, resume(c, chosen ? "denied" : action, role.name), "console-action", c)
  return { status: 202 }
}
const ON_ITS_PROPOSAL =
  "A write is approved or denied on its proposal: POST /proposals/{proposal_id}/approve or /deny"
const ON_ITS_CARD =
  "The agent waits on a decision on its proposed SAP change: approve or deny the proposal on its card. A reply now would cancel that change."

/** A proposal as the platform kit's approval store keeps it, with who approved it. */
type MockProposal = ProposalView & { case_id: string; approved_by: string[] }
const proposals = new Map<string, MockProposal>()

/**
 * The proposal `id`, made on first read from the case that waits on it: one release option
 * with its digest, one approval or two over the dual approval limit, and the approvals the
 * case's log recorded since its last other decision.
 */
function proposalFor(id: string): MockProposal | undefined {
  const known = proposals.get(id)
  if (known) return known
  const c = [...cases.values()].find(x => x.open_proposal_id === id)
  if (!c) return undefined
  const dual = limitOverrides.DUAL_APPROVAL_LIMIT_USD ?? doc.constants.DUAL_APPROVAL_LIMIT_USD
  const amount = Number(c.attributes?.amount)
  const needsTwo = dual != null && (c.attributes?.currency !== "USD" || !(amount <= dual))
  const approved_by: string[] = []
  for (const e of [...(c.action_log ?? [])].reverse()) {
    if (!String(e.action).startsWith("human_")) continue
    if (e.action !== "human_approved") break
    approved_by.push(String(e.actor))
  }
  const doc_ = String(c.key?.SupplierInvoice ?? c.document_number)
  const p: MockProposal = {
    proposal_id: id,
    target: "s4",
    options: [
      {
        id: "apply",
        label: "Approve as billed",
        write: releaseWrite(doc_, String(c.key?.FiscalYear ?? "2026")),
        digest: "m".repeat(64),
      },
    ],
    status: "open",
    approvals: approved_by.length,
    required: needsTwo ? 2 : 1,
    ...(approved_by.length ? { option_id: "apply" } : {}),
    case_id: c.case_id,
    approved_by,
  }
  proposals.set(id, p)
  return p
}
function proposalView(p: MockProposal): ProposalView {
  const view: Partial<MockProposal> = { ...p }
  delete view.case_id
  delete view.approved_by
  return view as ProposalView
}

/** Close a proposal and resume its case's run with the decision, as the kit's routes do. */
function closeProposal(p: MockProposal, status: "approved" | "denied", by: string) {
  p.status = status
  const c = cases.get(p.case_id)
  if (!c) return undefined
  delete c.open_proposal_id
  Object.assign(c, { inquiry_sent_at: null })
  return startRun(c.case_id, resume(c, status, by), "console-action", c)
}

/** The kit's order: unknown, not an approver, a standing stop, then the proposal's state. */
function proposalRefusal(p: MockProposal | undefined) {
  if (!p) return refuse(404, "No such proposal")
  if (!access(currentRole()).approve)
    return forbidden("Deciding on this proposal needs one of the pack's approve groups")
  return stopRefused() ?? (p.status !== "open" ? refuse(409, `The proposal is ${p.status}`) : null)
}

export const handlers: (HttpHandler | WebSocketHandler)[] = [
  runChannel,
  http.get("/aws-exports.json", () => HttpResponse.json(EXPORTS)),

  // cases ---------------------------------------------------------------------------------
  http.get(`${API}/cases/counts`, ({ request }) => {
    const p = new URL(request.url).searchParams
    const views = Object.keys(VIEW_STATUSES)
    const shown = matching(p)
    return HttpResponse.json({
      ...(p.has("by")
        ? {
            exception_types: Object.fromEntries(
              views.map(v => [v, countBy(matching(p, v), typeOf)])
            ),
          }
        : {}),
      views: Object.fromEntries(views.map(v => [v, matching(p, v).length])),
      counts: shown.length ? { [PACK.id]: countBy(shown, c => c.status) } : {},
    })
  }),
  http.post(`${API}/cases/enqueue`, async ({ request }) => {
    const body = (await request.json()) as { case_ids?: string[]; case_id?: string }
    if (!access(currentRole()).process) return forbidden(NOT_A_CASE_WORKER)
    const stopped = stopRefused()
    if (stopped) return stopped
    for (const id of body.case_ids ?? (body.case_id ? [body.case_id] : [])) {
      const c = cases.get(id)
      if (c && !running.has(id)) startRun(id, processRun(c, autoLimit()), "console", c)
    }
    return HttpResponse.json({ enqueued: true }, { status: 202 })
  }),
  // What closed since `since`, by outcome (the case's disposition), with value per currency
  // and agent spend, one row per UTC day (2.24).
  http.get(`${API}/cases/summary`, ({ request }) => {
    const raw = new URL(request.url).searchParams.get("since")
    const since = raw ? new Date(raw) : new Date(Date.now() - 24 * 3_600_000)
    const closed = matching(new URLSearchParams(), "done").filter(
      c => new Date(c.updated_at) >= since
    )
    const by_outcome: Record<string, { cases: number; value: Record<string, number> }> = {}
    const value: Record<string, number> = {}
    for (const c of closed) {
      const o = (by_outcome[c.disposition ?? "none"] ??= { cases: 0, value: {} })
      o.cases++
      const amount = Number(c.attributes?.amount)
      const cur = String(c.attributes?.currency ?? "unknown")
      if (!Number.isFinite(amount)) continue
      o.value[cur] = (o.value[cur] ?? 0) + amount
      value[cur] = (value[cur] ?? 0) + amount
    }
    const cost = closed.reduce((n, c) => n + (c.cost_summary?.total_cost_usd ?? 0), 0)
    return HttpResponse.json({
      since: since.toISOString(),
      until: now(),
      packs: seesPack(currentRole(), ENTITLEMENT_GROUPS) ? [PACK.id] : [],
      totals: { closed: closed.length, by_outcome, value, agent_cost_usd: Number(cost.toFixed(2)) },
      days: [],
    })
  }),
  http.get(`${API}/cases/:caseId`, ({ params }) => {
    const c = visible().find(x => x.case_id === params.caseId)
    return c
      ? HttpResponse.json(c)
      : HttpResponse.json({ error: "Case not found" }, { status: 404 })
  }),
  http.get(`${API}/cases`, ({ request }) => {
    const p = new URL(request.url).searchParams
    const key = p.get("key")
    if (key != null) {
      const at = key.indexOf(":")
      const natural = JSON.parse(key.slice(at + 1)) as Record<string, string>
      return HttpResponse.json(
        visible().filter(
          c =>
            c.pack_id === key.slice(0, at) &&
            Object.entries(natural).every(([k, v]) => String(c.key?.[k]) === String(v))
        )
      )
    }
    const view = p.get("view") ?? "all"
    const sort = p.get("sort") ?? "updated_at"
    const order = p.get("order") ?? (OLDEST_FIRST.has(view) ? "asc" : "desc")
    // `amount_sort` (6.5): a case without an amount sorts below every amount.
    const value = (c: WorkItem) =>
      sort === "amount" ? Number(c.attributes?.amount ?? -1e100) : Date.parse(c.updated_at)
    const sign = order === "asc" ? 1 : -1
    const items = matching(p, view)
      .sort((a, b) => sign * (value(a) - value(b)) || a.case_id.localeCompare(b.case_id))
      .map(listItem)
    return HttpResponse.json({ items, next_token: null, view, sort, order })
  }),
  http.put(`${API}/cases/:caseId/rating`, async ({ params, request }) => {
    const c = cases.get(String(params.caseId))
    if (!c) return HttpResponse.json({ error: "Case not found" }, { status: 404 })
    const body = (await request.json()) as { rating: "positive" | "negative"; comment?: string }
    const role = currentRole()
    const at = now()
    const ratingId = `${at}#${crypto.randomUUID()}`
    const roles = { author: role.canAuthor, approver: false, case_worker: true }
    const events = ratingEvents.get(c.case_id) ?? []
    const previous = c.ratings?.[role.email]?.rating_id
    for (const e of events) if (e.rating_id === previous) e.valid = false
    events.unshift({
      rating_id: ratingId,
      case_id: c.case_id,
      pack_id: c.pack_id,
      value: body.rating,
      ...(body.comment ? { rationale: body.comment } : {}),
      source: { type: "HUMAN", id: role.email, name: role.email },
      roles,
      created_at: at,
      ...(previous ? { overrides: previous } : {}),
      valid: true,
    })
    ratingEvents.set(c.case_id, events)
    c.ratings = {
      ...(c.ratings ?? {}),
      [role.email]: {
        rating: body.rating as never,
        name: role.email,
        at,
        rating_id: ratingId,
        roles,
        ...(body.comment ? { comment: body.comment } : {}),
      },
    }
    // An author's thumbs-down comment is proposed as a lesson; the mock's screen passes it.
    if (body.rating !== "negative" || !body.comment || !role.canAuthor)
      return HttpResponse.json({ saved: true, rating: body.rating, rating_id: ratingId })
    const t = epoch()
    const proposal: LessonProposal = {
      proposal_id: crypto.randomUUID(),
      pack_id: c.pack_id,
      process_type: c.exception_type ?? c.process_type,
      scope_vendor: String(c.attributes?.supplier_number ?? "all"),
      text: body.comment,
      screen: { action: Action.None },
      proposed_by: role.email,
      proposed_by_name: role.email,
      source_rating_id: ratingId,
      source_case: c.case_id,
      status: LessonStatus.Proposed,
      created_at: t,
      expires_at: t + 30 * DAY,
    }
    lessons.unshift(proposal)
    return HttpResponse.json({
      saved: true,
      rating: body.rating,
      rating_id: ratingId,
      lesson: { status: LessonOutcomeStatus.Proposed, proposal_id: proposal.proposal_id },
    })
  }),
  http.get(`${API}/cases/:caseId/ratings`, ({ params }) =>
    HttpResponse.json({ items: ratingEvents.get(String(params.caseId)) ?? [] })
  ),
  http.get(`${API}/lessons`, ({ request }) => {
    const role = currentRole()
    if (!access(role).rehearse) return forbidden("Only a pack author reviews lessons")
    const url = new URL(request.url)
    const status = url.searchParams.get("status")
    const packId = url.searchParams.get("pack_id")
    if (status && !Object.values(LessonStatus).includes(status as LessonStatus))
      return refuse(400, "status must be one of proposed, approved, retired")
    if (packId && packId !== PACK.id)
      return forbidden("Only an author of this lesson's pack reviews it")
    return HttpResponse.json({
      packs: [PACK.id],
      items: lessons.filter(l => !status || l.status === status).map(l => lessonView(l, role)),
    })
  }),
  http.post(`${API}/lessons/:proposalId/:action`, async ({ params, request }) => {
    const role = currentRole()
    if (!access(role).rehearse) return forbidden("Only a pack author reviews lessons")
    const l = lessons.find(x => x.proposal_id === params.proposalId)
    if (!l) return refuse(404, "Lesson not found")
    const t = epoch()
    const action = String(params.action)
    if (action === "approve") {
      if (l.status === LessonStatus.Approved && !l.memory_record_id) {
        l.memory_record_id = `mem-${l.proposal_id.slice(0, 8)}`
        return HttpResponse.json({ lesson: lessonView(l, role), written: true })
      }
      if (l.proposed_by === role.email)
        return refuse(409, "You proposed this lesson, so another author must approve it")
      if (l.status !== LessonStatus.Proposed)
        return refuse(409, `This lesson is ${l.status}, so it cannot be approved`)
      if (l.expires_at < t)
        return refuse(409, "This proposal expired unreviewed, so it cannot be approved")
      Object.assign(l, {
        status: LessonStatus.Approved,
        approved_by: role.email,
        approved_by_name: role.email,
        approved_at: t,
        expires_at: t + 90 * DAY,
        memory_record_id: `mem-${l.proposal_id.slice(0, 8)}`,
      })
      return HttpResponse.json({ lesson: lessonView(l, role), written: true })
    }
    if (action !== "reject" && action !== "retire") return refuse(404, "Not found")
    const reason = ((await request.json().catch(() => ({}))) as { reason?: string }).reason?.trim()
    if (!reason) return refuse(400, "`reason` is required")
    if (reason.length > 500) return refuse(400, "`reason` must be 500 characters or fewer")
    const from = action === "reject" ? LessonStatus.Proposed : LessonStatus.Approved
    if (l.status !== from)
      return refuse(
        409,
        action === "reject"
          ? "Only a proposed lesson can be rejected"
          : "Only an approved lesson can be retired"
      )
    Object.assign(l, {
      status: LessonStatus.Retired,
      retired_reason: action === "reject" ? RetiredReason.Rejected : RetiredReason.Retired,
      retired_note: reason,
      retired_by: role.email,
      retired_by_name: role.email,
      retired_at: t,
      memory_record_id: undefined,
    })
    return HttpResponse.json({ lesson: lessonView(l, role) })
  }),
  http.post(`${API}/cases/:caseId/reply`, async ({ params, request }) => {
    const c = visible().find(x => x.case_id === params.caseId)
    if (!c) return HttpResponse.json({ error: "Case not found" }, { status: 404 })
    const body = (await request.json()) as { message?: string; decision?: string; option?: string }
    if (!body.message?.trim()) return refuse(400, "message is required")
    if (body.option == null && (body.decision ?? "replied") !== "replied")
      return refuse(410, ON_ITS_PROPOSAL)
    const result = decide(c, body.option, Source.Console)
    if (result.error)
      return HttpResponse.json(
        {
          error: result.error,
          ...(result.stop ? { emergency_stop: stopBody().emergency_stop } : {}),
        },
        { status: result.status }
      )
    return HttpResponse.json({ enqueued: true, case_id: c.case_id }, { status: 202 })
  }),

  // proposals -----------------------------------------------------------------------------
  http.get(`${API}/proposals/:id`, ({ params }) => {
    const p = proposalFor(String(params.id))
    return p ? HttpResponse.json(proposalView(p)) : refuse(404, "No such proposal")
  }),
  http.post(`${API}/proposals/:id/approve`, async ({ params, request }) => {
    const p = proposalFor(String(params.id))
    const refused = proposalRefusal(p)
    if (refused) return refused
    if (!p) return
    const body = (await request.json()) as Approval
    const option = p.options.find(o => o.id === body.option_id)
    if (!option || body.digest !== option.digest || (p.option_id && p.option_id !== option.id))
      return refuse(409, "The proposal changed since it was read")
    const role = currentRole()
    if (p.approved_by.includes(`mock-${role.id}`))
      return refuse(409, "You approved this proposal already")
    p.approved_by.push(`mock-${role.id}`)
    Object.assign(p, { approvals: p.approved_by.length, option_id: option.id })
    if (p.approvals < p.required)
      return HttpResponse.json(
        {
          proposal_id: p.proposal_id,
          status: "open",
          approvals: p.approvals,
          required: p.required,
        },
        { status: 202 }
      )
    const run_id = closeProposal(p, "approved", role.name)
    return HttpResponse.json(
      { proposal_id: p.proposal_id, status: "approved", run_id },
      { status: 202 }
    )
  }),
  http.post(`${API}/proposals/:id/deny`, ({ params }) => {
    const p = proposalFor(String(params.id))
    const refused = proposalRefusal(p)
    if (refused) return refused
    if (!p) return
    closeProposal(p, "denied", currentRole().name)
    return HttpResponse.json({ proposal_id: p.proposal_id, status: "denied" })
  }),

  // runs ----------------------------------------------------------------------------------
  // A run replays a recorded one on the run channel (`runs.ts`): Process the case's own
  // route through the SOP, a question the assistant's answer, a rehearsal its steps with the
  // write withheld.
  http.post(`${API}/runs`, async ({ request }) => {
    const body = (await request.json()) as {
      prompt?: string
      case_id?: string
      session_id?: string
      rehearse?: boolean
      intent?: string
      subject?: { kind?: string; id?: string }
    }
    // The app kit names the case as its subject.
    if (body.subject?.kind === "case") body.case_id = body.subject.id
    const prompt = body.prompt ?? ""
    const c = body.case_id ? visible().find(x => x.case_id === body.case_id) : undefined
    if (body.case_id && !c) return refuse(404, "Case not found")
    const slot = c?.case_id ?? body.session_id ?? `mock-session-${Date.now()}`
    if (c && body.intent === "process" && !access(currentRole()).process)
      return forbidden(NOT_A_CASE_WORKER)
    const stopped = stopRefused()
    if (stopped) return stopped
    const held = running.get(slot)
    if (held)
      return HttpResponse.json({ error: "already_running", run_id: held.runId }, { status: 409 })
    const run = body.rehearse
      ? rehearsal(prompt)
      : c && body.intent === "process"
        ? processRun(c, autoLimit())
        : answer(prompt, c, visible())
    const runId = startRun(slot, run, c ? "console" : "chat", c)
    const channel = c ? `/runs/${c.case_id.split("-")[0]}/${c.case_id}` : `/runs/${slot}`
    return HttpResponse.json(
      { run_id: runId, session_id: c ? undefined : slot, channel },
      { status: 202 }
    )
  }),
  http.post(`${API}/deployment/stop`, async ({ request }) => {
    if (!isAdmin()) return forbidden("This needs a Business Operations administrator")
    const body = (await request.json().catch(() => ({}))) as { reason?: unknown }
    const reason = typeof body.reason === "string" ? body.reason.trim() : ""
    if (!reason || reason.length > 500 || /[\u0000-\u001f\u007f]/.test(reason))
      return HttpResponse.json(
        {
          error: "A reason is 1 to 500 characters on one line, with no control characters",
          field: "reason",
        },
        { status: 400 }
      )
    const at = now()
    triggerMode = "manual"
    triggerActor = `set by ${currentRole().email} (emergency stop) at ${at}`
    const runs = [...running.keys()].map(slot => {
      const run = running.get(slot)!
      const c = cases.get(slot)
      run.replay.cancel()
      running.delete(slot)
      if (!c)
        return {
          run_id: run.runId,
          case_id: null,
          session_stopped: false,
          released: false,
          parked: false,
        }
      const parked = c.status === CaseStatus.Processing
      delete c.live_run
      if (parked)
        Object.assign(c, {
          status: CaseStatus.ManualReviewRequired,
          status_reason: `Stopped by an emergency stop: ${reason}`,
          updated_at: now(),
        })
      return { run_id: run.runId, case_id: slot, session_stopped: true, released: true, parked }
    })
    lastStop = {
      stopped_at: at,
      stopped_by: `${currentRole().email} (mock-${currentRole().id})`,
      reason,
      trigger_mode_set: true,
      runs_total: runs.length,
      runs: runs.slice(0, 100),
      complete: true,
      stands: true,
      queue_held: true,
    }
    return HttpResponse.json({ stop: lastStop })
  }),
  // Ends a standing stop (7.2). The trigger mode stays where the stop left it.
  http.post(`${API}/deployment/stop/clear`, async ({ request }) => {
    if (!isAdmin()) return forbidden("This needs a Business Operations administrator")
    const body = (await request.json().catch(() => ({}))) as { reason?: unknown }
    const reason = typeof body.reason === "string" ? body.reason.trim() : ""
    if (!reason || reason.length > 500 || /[\u0000-\u001f\u007f]/.test(reason))
      return HttpResponse.json(
        {
          error: "A reason is 1 to 500 characters on one line, with no control characters",
          field: "reason",
        },
        { status: 400 }
      )
    if (!lastStop?.stands) return refuse(409, "No emergency stop stands")
    lastStop = {
      ...lastStop,
      stands: false,
      cleared_at: now(),
      cleared_by: `${currentRole().email} (mock-${currentRole().id})`,
      clear_reason: reason,
    }
    return HttpResponse.json({ stop: lastStop })
  }),
  http.post(`${API}/runs/stop`, async ({ request }) => {
    const body = (await request.json()) as {
      case_id?: string
      session_id?: string
      subject?: { id?: string }
    }
    stopRun(body.subject?.id ?? body.case_id ?? body.session_id ?? "")
    return HttpResponse.json({ stopped: true }, { status: 202 })
  }),

  // deployment ----------------------------------------------------------------------------
  http.get(`${API}/deployment/trigger-mode`, () =>
    HttpResponse.json({
      "trigger-mode": triggerMode,
      "trigger-mode-last-changed-by": `${triggerMode} ${triggerActor}`,
      packs: seesPack(currentRole(), ENTITLEMENT_GROUPS) ? { [PACK.id]: packMode() } : {},
    })
  ),
  http.put(`${API}/deployment/trigger-mode`, async ({ request }) => {
    if (!isAdmin()) return forbidden("This needs a Business Operations administrator")
    const body = (await request.json()) as { "trigger-mode"?: string }
    if (body["trigger-mode"] !== "auto" && body["trigger-mode"] !== "manual")
      return refuse(400, 'trigger-mode must be "auto" or "manual"')
    // No trigger mode turns to auto while a stop stands; the clear comes first.
    if (body["trigger-mode"] === "auto") {
      const stopped = stopRefused()
      if (stopped) return stopped
    }
    triggerMode = body["trigger-mode"]
    triggerActor = `set by ${currentRole().email} at ${now()}`
    return HttpResponse.json({ "trigger-mode": triggerMode })
  }),
  http.get(`${API}/deployment/settings`, () => {
    if (!seesPack(currentRole(), ENTITLEMENT_GROUPS)) return forbidden("Not entitled to any pack")
    // One pack in mock mode, so a key its SOPs cite is cited by it.
    const cited = Object.fromEntries(Object.keys(contactCitations()).map(k => [k, [PACK.id]]))
    return HttpResponse.json({
      contacts: {
        values: deploymentContacts,
        cited_by: cited,
        effective: effectiveContacts({}, cited),
      },
      deployment: {
        mode: "workshop",
        promotion_role: promotionOnly() ? "quality" : "development",
        promotion_only: promotionOnly(),
        sap_systems: [{ name: "s4", system_role: "sandbox" }],
        non_production: true,
      },
      access: {
        may_create_pack: currentRole().canAuthor && !promotionOnly(),
        may_edit_contacts: isAdmin(),
      },
      last_stop: lastStop,
    })
  }),
  http.put(`${API}/deployment/settings`, async ({ request }) => {
    if (!isAdmin()) return forbidden("This needs a Business Operations administrator")
    return writeContacts(request, deploymentContacts)
  }),

  // registry and packs --------------------------------------------------------------------
  http.get(`${API}/registry`, () => {
    const role = currentRole()
    if (!seesPack(role, ENTITLEMENT_GROUPS)) return HttpResponse.json({ packs: [] })
    return HttpResponse.json({
      packs: [
        {
          ...PACK,
          display_name: doc.display_name,
          description: doc.description,
          access: access(role),
        },
      ],
    })
  }),
  http.get(`${API}/packs/status`, () =>
    HttpResponse.json({
      packs: seesPack(currentRole(), ENTITLEMENT_GROUPS)
        ? [
            {
              pack_id: PACK.id,
              version: packVersion,
              origin: { via: "edit", at: now(), by: "ana@example.com" },
              incomplete: false,
              routes: PACK.process_types,
              unroutable: [],
              last_refusal: null,
            },
          ]
        : [],
    })
  ),
  http.post(`${API}/packs`, async ({ request }) => {
    const promoted = promotionRefusal()
    if (promoted) return promoted
    if (!currentRole().canAuthor) return forbidden("Creating a pack needs the authors group")
    const body = (await request.json()) as { pack_id?: string }
    if (body.pack_id === PACK.id) return refuse(409, `${PACK.id} is already published`)
    return HttpResponse.json({ pack_id: body.pack_id, version: 0 }, { status: 201 })
  }),
  http.get(`${API}/packs/:packId`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    return HttpResponse.json({
      pack_id: PACK.id,
      version: packVersion,
      origin: { via: "edit", by: "ana@example.com", at: "2026-11-19T10:02:11+00:00" },
      pack: doc,
      parts: Object.fromEntries(
        Object.keys(doc).flatMap(k => (PART_OF[k] ? [[k, PART_OF[k]]] : []))
      ),
      constant_parts: Object.fromEntries([...LIMITS].map(k => [k, "controls"])),
      access: access(currentRole()),
    })
  }),
  http.patch(`${API}/packs/:packId`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const body = (await request.json()) as {
      pack?: Record<string, unknown>
      base_prompt?: string
      expected_version?: number
      create?: unknown
    }
    if (body.create !== undefined) return refuse(400, "A create is POST /packs")
    const promoted = promotionRefusal()
    if (promoted) return promoted
    const role = currentRole()
    if (!role.canAuthor) return forbidden("Editing a pack needs the authors group")
    const structure = Object.keys(body.pack ?? {}).filter(k => !CONTENT.has(k))
    const limits = Object.keys((body.pack?.constants as object) ?? {}).filter(k => LIMITS.has(k))
    if (structure.length || limits.length)
      return forbidden(
        `${[...structure, ...limits].join(", ")} is structure: it needs business-operations-pack-admins`
      )
    if (body.expected_version != null && body.expected_version !== packVersion)
      return refuse(409, "Someone saved this pack since you opened it. Reload to see their change.")
    for (const [k, v] of Object.entries(body.pack ?? {})) {
      if (k === "constants") Object.assign(doc.constants, v)
      else doc[k] = v
    }
    if (body.base_prompt != null) basePrompt = body.base_prompt
    packVersion++
    return HttpResponse.json({ pack_id: PACK.id, version: packVersion })
  }),
  http.get(`${API}/packs/:packId/base_prompt`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    return HttpResponse.json({ base_prompt: basePrompt, version: packVersion })
  }),

  // procedures ----------------------------------------------------------------------------
  http.get(`${API}/packs/:packId/sops`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    return HttpResponse.json({
      pack_id: PACK.id,
      version: packVersion,
      sops: (PACK.sops ?? []).map(row => ({
        ...row,
        key: row.sop,
        ...(sops.has(row.sop)
          ? {
              size: sops.get(row.sop)!.length,
              last_modified: savedAt[row.sop]?.at ?? "2026-11-05T09:12:00Z",
            }
          : {}),
      })),
      ingestion: { job_id: "mock-job", status: "COMPLETE", started_at: "2026-11-05T09:13:00Z" },
      search: { [PACK.id]: "current" },
      can_author: currentRole().canAuthor,
    })
  }),
  http.get(`${API}/packs/:packId/sops/:processType`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const row = PACK.sops?.find(r => r.process_type === params.processType)
    const key = row?.sop
    const content = key ? sops.get(key) : undefined
    if (!row || !key || content == null)
      return refuse(404, `${PACK.id} maps no process type ${String(params.processType)}`)
    return HttpResponse.json({
      key,
      process_type: row.process_type,
      kind: row.kind,
      ...(row.alias_of ? { alias_of: row.alias_of } : {}),
      version_id: null,
      size: content.length,
      last_modified: savedAt[key]?.at ?? "2026-11-05T09:12:00Z",
      content,
      uploaded_by: savedAt[key]?.by ?? null,
      uploaded_at: savedAt[key]?.at ?? null,
      pack_version: packVersion,
      can_author: currentRole().canAuthor,
    })
  }),
  http.put(`${API}/packs/:packId/sops/:processType`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const promoted = promotionRefusal()
    if (promoted) return promoted
    if (!currentRole().canAuthor) return forbidden("Editing a SOP needs the authors group")
    const pt = String(params.processType)
    const owner = PACK.sops?.find(s => s.process_type === pt)
    if (owner?.kind === "alias") return refuse(409, `${pt} is an alias of ${owner.alias_of}`)
    const key = sopKey(pt)
    if (!key) return refuse(404, "No SOP for that process type")
    const body = (await request.json()) as { content: string; expected_version?: number }
    if (body.expected_version != null && body.expected_version !== packVersion)
      return refuse(409, "Someone saved this pack since you opened it. Reload to see their change.")
    const findings = lint(body.content)
    if (findings.length)
      return HttpResponse.json(
        { error: "The SOP check failed", details: findings },
        { status: 400 }
      )
    sops.set(key, body.content)
    packVersion++
    savedAt[key] = { at: now(), by: currentRole().name }
    return HttpResponse.json({
      pack_id: PACK.id,
      version: packVersion,
      key,
      bytes: new TextEncoder().encode(body.content).length,
      uploaded_by: currentRole().email,
    })
  }),
  http.post(`${API}/packs/:packId/sops/:processType/check`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const pt = String(params.processType)
    const key = sopKey(pt) ?? `${PACK.id}/${pt}.txt`
    const body = (await request.json()) as { content: string }
    const findings = lint(body.content)
    return HttpResponse.json({ key, ok: findings.length === 0, findings })
  }),
  http.get(`${API}/packs/:packId/rules`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const r = rules()
    return HttpResponse.json({
      pack_id: PACK.id,
      version: packVersion,
      rules: r,
      bounds: Object.fromEntries(
        Object.keys(r).map(k => [k, [0, k.endsWith("_PCT") ? 100 : 1000000]])
      ),
      may_edit: access(currentRole()).edit.rule_values,
    })
  }),

  // versions ------------------------------------------------------------------------------
  http.get(`${API}/packs/:packId/versions`, ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const older = new URL(request.url).searchParams.has("next_token")
    return HttpResponse.json({
      pack_id: PACK.id,
      active: VERSIONS[0].version,
      versions: older ? VERSIONS.slice(10) : VERSIONS.slice(0, 10),
      next_token: older ? null : "older",
    })
  }),
  http.get(`${API}/packs/:packId/versions/:version`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const n = Number(params.version)
    const v = VERSIONS.find(x => x.version === n)
    if (!v) return refuse(404, `No ${PACK.id} v${n} is stored here`)
    const previous = VERSIONS.find(x => x.version === n - 1)
    return HttpResponse.json({
      pack_id: PACK.id,
      ...v,
      previous: previous ? { version: previous.version, sha256: previous.sha256 } : null,
      retired: false,
      ...contentOf(n),
    })
  }),

  // contacts ------------------------------------------------------------------------------
  http.get(`${API}/packs/:packId/contacts`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const cited = contactCitations()
    const effective = effectiveContacts(packContacts, cited)
    return HttpResponse.json({
      pack_id: PACK.id,
      contacts: Object.fromEntries(
        Object.entries(effective).map(([s, row]) => [
          s,
          {
            ...row,
            cited_by: cited[s.replace(/^CONTACT_/, "").toLowerCase()] ?? [],
            deployment_value: deploymentContacts[s.replace(/^CONTACT_/, "").toLowerCase()] ?? null,
          },
        ])
      ),
      // The pack's authors, in any stack, as for a lowered limit.
      may_edit: currentRole().canAuthor,
    })
  }),
  http.put(`${API}/packs/:packId/contacts`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    if (!currentRole().canAuthor)
      return forbidden(`You are not authorized to change the contacts of '${PACK.id}'`)
    return writeContacts(request, packContacts)
  }),

  // controls and trigger mode -----------------------------------------------------------------
  http.get(`${API}/packs/:packId/controls`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    return HttpResponse.json(controls(currentRole()))
  }),
  http.put(`${API}/packs/:packId/controls`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    if (!access(currentRole()).lower_limits)
      return forbidden(`You are not authorized to lower the limits of '${PACK.id}'`)
    const body = (await request.json()) as { limits?: Record<string, number | null> }
    const errors: string[] = []
    let updated = 0
    for (const [k, v] of Object.entries(body.limits ?? {})) {
      if (!LIMITS.has(k))
        errors.push(`${k} is a rule, not a limit: change it with PATCH /packs/${PACK.id}`)
      else if (v == null) delete limitOverrides[k]
      else if (v > doc.constants[k])
        errors.push(`${k} may be lowered, never raised above ${doc.constants[k]}`)
      else limitOverrides[k] = v
      updated++
    }
    if (errors.length)
      return HttpResponse.json({ error: "Invalid limits", details: errors }, { status: 400 })
    return HttpResponse.json({ updated, updated_by: currentRole().email })
  }),
  http.get(`${API}/packs/:packId/trigger-mode`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    return HttpResponse.json({ pack_id: PACK.id, ...packMode(), deployment: triggerMode })
  }),
  http.put(`${API}/packs/:packId/trigger-mode`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    if (!isAdmin()) return forbidden("This needs a Business Operations administrator")
    const body = (await request.json()) as { "trigger-mode"?: "auto" | "manual" }
    if (body["trigger-mode"] !== "auto" && body["trigger-mode"] !== "manual")
      return refuse(400, 'trigger-mode must be "auto" or "manual"')
    // No trigger mode turns to auto while a stop stands; the clear comes first.
    if (body["trigger-mode"] === "auto") {
      const stopped = stopRefused()
      if (stopped) return stopped
    }
    packModes[PACK.id] = body["trigger-mode"]
    return HttpResponse.json({ pack_id: PACK.id, "trigger-mode": body["trigger-mode"] })
  }),

  // evaluations ---------------------------------------------------------------------------
  http.get(`${API}/packs/:packId/evaluations`, ({ params }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const role = currentRole()
    return HttpResponse.json({
      pack_id: PACK.id,
      version: packVersion,
      example_cases: evals.map(c => ({ tags: [], ...c, group: group(c) })),
      last_run: lastRun(),
      estimate_usd: 5.8,
      may_edit: role.canAuthor,
      may_run: false,
      run_refusal: `Runs from the command line today: ops.py evals-run --pack ${PACK.id}`,
    })
  }),
  http.put(`${API}/packs/:packId/evaluations/:testId`, async ({ params, request }) => {
    const refused = packRefusal(params.packId)
    if (refused) return refused
    const promoted = promotionRefusal()
    if (promoted) return promoted
    if (!currentRole().canAuthor)
      return forbidden("Changing example cases needs the pack's authors")
    const testId = String(params.testId)
    if (!/^[a-z][a-z0-9_]{2,79}$/.test(testId))
      return refuse(400, "A test id is 3 to 80 lowercase letters, digits and underscores")
    const body = (await request.json()) as {
      case?: Record<string, unknown> & { expected?: { reason?: string }; process_type?: string }
      expected_version?: number
    }
    if (body.expected_version != null && body.expected_version !== packVersion)
      return refuse(409, "Someone saved this pack since you opened it. Reload to see their change.")
    const details: string[] = []
    if (!body.case?.expected?.reason) details.push("expected.reason is required")
    if (body.case?.process_type && !sopKey(body.case.process_type))
      details.push(`${body.case.process_type} is not a process type of this pack`)
    if (details.length)
      return HttpResponse.json({ error: "Invalid example case", details }, { status: 400 })
    const next = { ...body.case, test_id: testId }
    const at = evals.findIndex(c => c.test_id === testId)
    if (at >= 0) evals[at] = next
    else evals.push(next)
    packVersion++
    return HttpResponse.json({ version: packVersion })
  }),
]
