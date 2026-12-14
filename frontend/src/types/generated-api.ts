// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0
// GENERATED from use-cases/business-operations/openapi.yaml. Do not edit:
// change the contract, then run `deploy.sh usecase run business-operations types`.
import type { WorkItem } from "./generated-cases"
import type { LessonOutcome, LessonProposal } from "./generated-lessons"
import type { PackSpec } from "./generated-pack-spec"

/**
 * `GET /cases`.
 */
export interface CaseQueryPage {
  items: WorkItem[]
  next_token: string | null
  view: string
  sort: string
  order: string
}

/**
 * `GET /cases/counts`.
 */
export interface ViewCounts {
  /**
   * With `by=exception_type` only. `{view: {type: n}}`, a type with none omitted.
   */
  exception_types?: { [key: string]: { [key: string]: number } }
  /**
   * One count per view. `needs_you` sums only the packs whose `approve_groups` the caller is in;
   * every other view, and `counts`, every pack the caller sees.
   */
  views: { [key: string]: number }
  counts: { [key: string]: { [key: string]: number } }
}

/**
 * `GET /cases/summary`.
 */
export interface CaseSummary {
  since: string
  until: string
  packs: string[]
  totals: ClosedSummary
  days: (ClosedSummary & {
    date: string
  })[]
}

/**
 * `PUT /cases/{case_id}/rating`.
 */
export interface RatingSaved {
  saved: true
  /**
   * The new event's id, `<created_at>#<uuid>`.
   */
  rating_id: string
  rating: "positive" | "negative"
  /**
   * What was stored under `ratings.<sub>` on the case, plus the `sub`.
   */
  rater: {
    sub: string
    rating: "positive" | "negative"
    /**
     * The caller's display claim, email first.
     */
    name: string
    at: string
    comment?: string
    /**
     * Present beside a comment when the rater may author the case's pack, so a comment on a
     * negative rating is proposed as a lesson.
     */
    author?: boolean
    rating_id?: string
    roles?: RaterRoles
    /**
     * The lesson this rating proposed, when it proposed one.
     */
    proposal_id?: string
  }
  lesson?: LessonOutcome
}

/**
 * `GET /cases/{case_id}/ratings`.
 */
export interface CaseRatings {
  items: RatingEvent[]
}

/**
 * `POST /cases/{case_id}/reply body`.
 */
export interface CaseReplyBody {
  /**
   * The operator's own words, queued verbatim. Truncated to 5000 characters rather than rejected.
   */
  message: string
  /**
   * Only `replied` is taken; `approved` and `denied` answer 410, since a write is decided on its
   * proposal. A reply is gated on the pack's `approve_groups`, since it resumes a run the run
   * checks let write under the pack's limit.
   */
  decision?: "approved" | "denied" | "replied"
  /**
   * The id of one of the case's `decision_options`, in place of `decision`. It records
   * `human_chose` and approves no write, only while the case is parked on a person and still offers
   * the set read. An option an older release stored with a write answers 410.
   */
  option?: string
}

/**
 * `POST /cases/{case_id}/reply`.
 */
export interface CaseReplied {
  enqueued: true
  case_id: string
}

/**
 * `GET /lessons`.
 */
export interface LessonQueue {
  /**
   * The packs read, which the caller authors.
   */
  packs: string[]
  items: LessonProposal[]
}

/**
 * `GET /deployment/settings`.
 */
export interface DeploymentSettings {
  /**
   * The last `POST /deployment/stop`, or null before any.
   */
  last_stop?: DeploymentStop | null
  /**
   * What the caller may do across the deployment, from the rules the write routes decide with
   * (`pack_access.may_create_pack`, `pack_access.may_edit_contacts`).
   */
  access: {
    /**
     * `POST /packs` passes its gates: the author floor, in a development stack.
     */
    may_create_pack: boolean
    /**
     * `PUT /deployment/settings` takes this caller's contacts: the admins group, in any stack.
     */
    may_edit_contacts: boolean
  }
  contacts: {
    /**
     * Key (`ap_team`) to address.
     */
    values: { [key: string]: string }
    /**
     * Key to the pack ids that cite it.
     */
    cited_by: { [key: string]: string[] }
    /**
     * Keyed `CONTACT_<KEY>`, as a SOP cites it.
     */
    effective: { [key: string]: EffectiveValue }
  }
  deployment: {
    /**
     * The platform's `deployment.mode`.
     */
    mode: "workshop" | "production"
    promotion_role: "development" | "quality" | "production"
    /**
     * True outside development, where every pack and SOP write over HTTP is refused and a pack
     * arrives only by an import. Here, after sign-in, and not in `aws-exports.json`.
     */
    promotion_only: boolean
    /**
     * Every SAP system this use case reaches, sorted by name.
     */
    sap_systems: {
      name: string
      system_role: "sandbox" | "development" | "quality" | "production"
    }[]
    /**
     * True when there is a system and every one is known and not `production`.
     */
    non_production: boolean
  }
}

/**
 * `PUT /deployment/settings`.
 */
export interface ContactsSaved {
  updated?: number
  updated_by?: string
}

/**
 * `GET /deployment/trigger-mode`.
 */
export interface DeploymentTriggerMode {
  "trigger-mode"?: "auto" | "manual" | null
  /**
   * Who last flipped the mode, and when — `"<mode> set by <operator> at <ISO-8601>"`, resolved from
   * the authorizer context rather than the request body. Null when no flip has been attributed: the
   * mode was set by the deploy, or last changed before this field existed. Attribution only — any
   * authenticated caller may flip the mode.
   */
  "trigger-mode-last-changed-by"?: string | null
  /**
   * One entry per published pack the caller may see, as `GET /registry` scopes them. Null when the
   * registry or the parameters could not be read.
   */
  packs?: { [key: string]: {
    /**
     * The pack's stored mode; null when never set, which is `manual`.
     */
    "trigger-mode": "auto" | "manual" | null
    /**
     * `"<mode> set by <operator> at <ISO-8601>"`, as for the deployment's trigger mode.
     */
    "trigger-mode-last-changed-by": string | null
    /**
     * `auto` only when this pack and the deployment's trigger mode both read `auto`.
     */
    effective: "auto" | "manual"
  } } | null
}

/**
 * `PUT /deployment/trigger-mode`.
 */
export interface DeploymentTriggerModeSaved {
  "trigger-mode"?: "auto" | "manual"
}

/**
 * `POST /deployment/stop`.
 */
export interface DeploymentStopped {
  stop: DeploymentStop
}

/**
 * `GET /registry`.
 */
export interface Registry {
  packs: UseCasePack[]
}

/**
 * `POST /packs body`.
 */
export interface PackCreateBody {
  /**
   * The pack to write. For a patch it must already be published — an unknown one is a 404. For a
   * `create` it must **not** be: an id already taken is a 409, because overwriting would replace
   * the existing pack's `source`, `fields` and `gateway_tools` with markers and the read set.
   */
  pack_id: string
  create: PackSpec
}

/**
 * `PATCH /packs/{pack_id}`.
 */
export interface PackWritten {
  /**
   * The pack version the write made. Development only.
   */
  version?: number
  /**
   * The registry artifact's schema identifier — a string, not a number. A reader that does not
   * speak it treats the corpus as empty.
   */
  schema?: string
  /**
   * How many packs the republished corpus holds.
   */
  packs?: number
  /**
   * Size of the registry object written.
   */
  bytes?: number
  written?: string[]
  /**
   * Packs the rebuild could not load and therefore left out of the published corpus. Normally
   * empty; a name here is live for nobody until it is fixed and republished.
   */
  skipped?: string[]
}

/**
 * `GET /packs/status`.
 */
export interface PackStatuses {
  packs: {
    pack_id: string
    /**
     * The active version; null before the first verb stores version 0.
     */
    version: number | null
    /**
     * The audit record that activated the version.
     */
    origin: {
      /**
       * `seed`, `adopted`, `import`, `edit`, `create`, `export`, `rollback` or `retired`.
       */
      via?: string
      at?: string
      /**
       * Who the composer's invoker named: the author of an edit or a create, the IAM caller of an
       * import.
       */
      by?: string | null
      change_ref?: string | null
    } | null
    /**
     * Its source is still a survey marker, so nothing routes to it.
     */
    incomplete: boolean
    /**
     * The process types that route to this pack now.
     */
    routes: string[]
    /**
     * Why nothing routes to it, when the pack itself is the reason: each `source` field still
     * carrying a survey marker (`marked at source.key[0].field`) and the SAP tools it names that
     * this deployment does not serve (`tools unserved: odata_read`). Empty means it may route.
     */
    unroutable: string[]
    /**
     * The last write the composer refused for this pack: an applied import, rollback or retire, or
     * a publish. A refusal the route answers before reaching the composer is not recorded.
     */
    last_refusal: {
      at?: string
      verb?: string
      /**
       * The rule that refused it.
       */
      error?: string
      detail?: string | null
    } | null
  }[]
}

/**
 * `GET /packs/{pack_id}`.
 */
export interface PackDocument {
  pack_id: string
  version?: number | null
  origin?: { [key: string]: any } | null
  pack: { [key: string]: any }
  parts: { [key: string]: "intake" | "procedures" | "controls" | "agent_configuration" | "evaluations" }
  constant_parts: { [key: string]: "intake" | "procedures" | "controls" | "agent_configuration" | "evaluations" }
  /**
   * As `GET /registry`'s.
   */
  access: { [key: string]: any }
}

/**
 * `GET /packs/{pack_id}/sops`.
 */
export interface PackSops {
  pack_id: string
  version?: number | null
  sops: { [key: string]: any }[]
  ingestion?: SopIngestion
  search?: { [key: string]: string } | null
  can_author: boolean
}

/**
 * `GET /packs/{pack_id}/sops/{process_type}`.
 */
export interface SopDocument {
  key: string
  content: string
  size: number
  last_modified: string
  version_id: string | null
  pack_version: number | null
  uploaded_by: string | null
  uploaded_at: string | null
  process_type: string
  kind: "triage" | "exception" | "shared" | "alias"
  alias_of?: string
  can_author: boolean
}

/**
 * `PUT /packs/{pack_id}/sops/{process_type}`.
 */
export interface SopSaved {
  key?: string
  version?: number
  bytes?: number
  uploaded_by?: string
}

/**
 * `POST /packs/{pack_id}/sops/{process_type}/check`.
 */
export interface SopChecked {
  key: string
  ok: boolean
  findings: string[]
}

/**
 * `GET /packs/{pack_id}/rules`.
 */
export interface PackRules {
  pack_id: string
  version?: number | null
  rules: { [key: string]: EffectiveValue & {
    guarded_by: string[]
  } }
  bounds: { [key: string]: [number, number] }
  /**
   * `access.edit.rule_values`.
   */
  may_edit: boolean
}

/**
 * `GET /packs/{pack_id}/controls`.
 */
export interface PackControls {
  pack_id: string
  limits: { [key: string]: EffectiveValue & {
    value: number
    ceiling: number
    guarded_by: string[]
  } }
  bounds: { [key: string]: [number, number] }
  entitlement?: { [key: string]: any } | null
  write_guards?: any[] | null
  verifier?: { [key: string]: any } | null
  write_amount_field?: string | null
  write_limit_waiver?: any | null
  /**
   * The currency every limit is in: the pack's `limit_currency`, `USD` when it declares none.
   */
  limit_currency?: string
  /**
   * `access.lower_limits`.
   */
  may_lower: boolean
}

/**
 * `PUT /packs/{pack_id}/controls`.
 */
export interface LimitsSaved {
  updated?: number
  updated_by?: string
}

/**
 * `GET /packs/{pack_id}/contacts`.
 */
export interface PackContacts {
  pack_id: string
  /**
   * Keyed `CONTACT_<KEY>`; `cited_by` is the process types whose procedure cites it.
   */
  contacts: { [key: string]: EffectiveValue & {
    value?: string | null
    source?: "pack" | "deployment" | null
    cited_by: string[] | null
    /**
     * The deployment's address, which clearing the pack's own value falls back to.
     */
    deployment_value: string | null
  } }
  /**
   * `PUT` takes this caller: the author floor and the pack's authors.
   */
  may_edit: boolean
}

/**
 * `GET /packs/{pack_id}/trigger-mode`.
 */
export interface PackTriggerMode {
  pack_id: string
  "trigger-mode": "auto" | "manual" | null
  "trigger-mode-last-changed-by"?: string | null
  effective: "auto" | "manual"
  /**
   * The deployment's trigger mode.
   */
  deployment?: "auto" | "manual" | null
}

/**
 * `PUT /packs/{pack_id}/trigger-mode`.
 */
export interface PackTriggerModeSaved {
  pack_id?: string
  "trigger-mode"?: "auto" | "manual"
}

/**
 * `GET /packs/{pack_id}/base_prompt`.
 */
export interface BasePrompt {
  pack_id: string
  /**
   * The pack's active version as read: send it back as a patch's `expected_version`.
   */
  version?: number | null
  /**
   * Verbatim `base_prompt.txt`, placeholders unexpanded — `{SOP_CONTENT}` and
   * `{PLATFORM_MECHANICS}` are still literal, and a replacement must keep both.
   */
  base_prompt: string
}

/**
 * `GET /packs/{pack_id}/versions`.
 */
export interface PackVersions {
  pack_id: string
  active: number | null
  versions: PackVersion[]
  next_token: string | null
}

/**
 * `GET /packs/{pack_id}/versions/{version}`.
 */
export type PackVersionDocument = PackVersion & {
  pack_id: string
  previous: {
    version: number
    sha256: string
  } | null
  retired: boolean
  pack: { [key: string]: any }
  base_prompt: string
  sops: { [key: string]: string }
  evals: { [key: string]: any }[]
}

/**
 * `GET /packs/{pack_id}/evaluations`.
 */
export interface PackEvaluations {
  pack_id: string
  version?: number | null
  example_cases: (ExampleCase & {
    test_id: string
    group: "behaviour" | "boundaries" | "security"
  })[]
  last_run?: {
    run_id: string
    recorded_at: string
    recorded_by: string
    pack_version?: number | null
    total: number
    passed: number
    failed: number
    cost_usd?: number
    /**
     * Each judge's mean over the run.
     */
    judges?: { [key: string]: number }
    /**
     * Keyed by `test_id`.
     */
    results: { [key: string]: {
      passed?: boolean
      failures?: string[]
      warnings?: string[]
      status?: string | null
      cost_usd?: number | null
      judges?: { [key: string]: number }
    } }
  } | null
  estimate_usd: number
  /**
   * `access.edit.example_cases`.
   */
  may_edit: boolean
  may_run: boolean
  run_refusal?: string
}

/**
 * `PUT /packs/{pack_id}/evaluations/{test_id}`.
 */
export interface ExampleCaseSaved {
  version?: number
}

export interface ClosedSummary {
  closed: number
  by_outcome: { [key: string]: {
    cases: number
    value: { [key: string]: number }
  } }
  /**
   * The amount closed, per currency.
   */
  value: { [key: string]: number }
  agent_cost_usd: number
}

/**
 * The rater's roles in the case's pack when they rated, from their token. A rating counts toward
 * the case's score only with one of them.
 */
export interface RaterRoles {
  author?: boolean
  approver?: boolean
  case_worker?: boolean
}

export interface RatingEvent {
  /**
   * `<created_at>#<uuid>`, so a case's events sort by time.
   */
  rating_id: string
  case_id: string
  pack_id: string
  value: "positive" | "negative"
  /**
   * The rater's comment, at most 5000 characters.
   */
  rationale?: string
  source: {
    type: "HUMAN"
    /**
     * The rater's `sub`.
     */
    id: string
    name: string
  }
  roles: RaterRoles
  created_at: string
  /**
   * The `rating_id` this event overrode.
   */
  overrides?: string
  /**
   * Written by `ratings-migrate` from a rating saved before rating history.
   */
  migrated?: boolean
  /**
   * The lesson this rating proposed (`/lessons`), when it proposed one.
   */
  proposal_id?: string
  /**
   * False once a newer rating from the same rater overrode this one.
   */
  valid: boolean
  invalidated_at?: string
}

export interface DeploymentStop {
  /**
   * From the stop's own parameter, which every gate reads: true until cleared.
   */
  stands: boolean
  /**
   * The agent queue's consumer was paused.
   */
  queue_held: boolean
  /**
   * The clear resumed the consumer.
   */
  queue_resumed?: boolean
  /**
   * Absent while the stop stands.
   */
  cleared_at?: string
  cleared_by?: string
  clear_reason?: string
  stopped_at: string
  /**
   * `<display> (<sub>)`, from the authorizer.
   */
  stopped_by: string
  reason: string
  /**
   * The deployment's trigger mode was written `manual`.
   */
  trigger_mode_set: boolean
  /**
   * Every run whose grant was unexpired.
   */
  runs_total: number
  runs: {
    run_id: string
    /**
     * Null for a run with no case.
     */
    case_id: string | null
    session_stopped: boolean
    /**
     * `live_run` was still this run's and is released.
     */
    released: boolean
    /**
     * The case read `processing` and now reads `manual_review_required`.
     */
    parked: boolean
  }[]
  /**
   * The run grants could be listed. False means runs may still hold grants, `runs` is empty and
   * `complete` is false.
   */
  grants_listed?: boolean
  /**
   * The run grants were listed and every session stop was asked within the time budget.
   */
  complete: boolean
}

/**
 * What a case resolves one `{{SYMBOL}}` to in this stack, and where it comes from.
 */
export interface EffectiveValue {
  value: number | string | null
  /**
   * `rule`: the pack's alone. `limit`: the pack's ceiling, which a stack may only lower. `contact`:
   * the stack's alone.
   */
  kind: "rule" | "limit" | "contact"
  /**
   * `pack v7` (`pack` before the pack has a version) or `stack override (lowered from <ceiling>)`
   * for a constant; `pack`, `deployment` or null (unset) for a contact.
   */
  source: string | null
  /**
   * On a rule in `GET /packs/{pack_id}/rules` and a contact in `GET /packs/{pack_id}/contacts`: the
   * process types whose SOP in the active version names the symbol, sorted, an alias beside the
   * type it aliases. Empty when none does; null when the stack stores no active version yet. Read
   * from the stored version, once per version per function instance.
   */
  cited_by?: string[] | null
  /**
   * On a constant only, never a contact: the write guards the pack enables that read this symbol
   * before a payment-releasing SAP write, sorted. Empty when none does. A rule with any is a
   * control as well as a SOP value: changing it changes what the agent may post without an
   * approval.
   */
  guarded_by?: ("po_reference" | "no_duplicate" | "gr_coverage" | "within_tolerance_or_approved")[]
}

/**
 * One use case, as `GET /registry` resolves it. The pack declares its identity and its process
 * types; its source declares where its cases come from and which SAP path each attribute was read
 * out of. Those are separate files in the repo, so that renaming a field in SAP is one edit — this
 * response is the join, done once server-side.
 */
export interface UseCasePack {
  /**
   * The pack's directory name, and the `pack_id` its cases carry.
   */
  id: string
  display_name: string
  description?: string
  /**
   * What to call this pack's queue of cases, e.g. "Invoice Exceptions".
   */
  label: string
  /**
   * The prefix every `case_id` from this pack starts with. Empty if it has no source.
   */
  short_id: string
  /**
   * The classifications this pack has a SOP for, sorted.
   */
  process_types: string[]
  /**
   * One row per `process_type_to_sop` entry, in declaration order, with the part its SOP plays.
   * Only `shared` is declared (the pack's `shared_sops`); the rest follow from the files: `triage`
   * is `source.process_type.default`, an `alias` maps to the same file as `alias_of`, and every
   * other entry is an `exception` SOP.
   */
  sops?: {
    process_type: string
    kind: "triage" | "exception" | "shared" | "alias"
    /**
     * The SOP's key, `<pack_id>/<file>`.
     */
    sop: string
    /**
     * Present only on an `alias`, naming the entry it stands for.
     */
    alias_of?: string
  }[]
  /**
   * What the signed-in caller may do in this pack, in this stack, computed by the functions that
   * gate each write (`api/layer/python/pack_access.py`). For badging and disabling controls only:
   * every route still decides for itself. Outside development every `edit` key is false.
   */
  access?: {
    see: boolean
    /**
     * One answer per pack part, as `PATCH /packs/{pack_id}` and `PUT
     * /packs/{pack_id}/sops/{process_type}` decide it.
     */
    edit: {
      /**
       * `source`, `fields`, `case_document_check`, `sap_service`.
       */
      intake: boolean
      /**
       * SOP text, the general instructions, the name and the description.
       */
      procedures_text: boolean
      /**
       * The values of the pack's declared rules; false when it declares none.
       */
      rule_values: boolean
      /**
       * `process_type_to_sop`, `shared_sops`, `dispositions`.
       */
      procedures_structure: boolean
      /**
       * `entitlement`, `write_guards`, `verifier`.
       */
      controls: boolean
      /**
       * `model_tier`, `max_turns`, `gateway_tools`.
       */
      agent_configuration: boolean
      /**
       * `seed`, the test data recipe.
       */
      evaluations: boolean
      /**
       * The example cases (`evals.json`), through `PUT`/`DELETE
       * /packs/{pack_id}/evaluations/{test_id}`: content, so the pack's author grant.
       */
      example_cases: boolean
    }
    /**
     * `PUT /packs/{pack_id}/controls` with a write limit; false when the pack declares none.
     */
    lower_limits: boolean
    /**
     * `PUT /deployment/trigger-mode` or `PUT /packs/{pack_id}/trigger-mode`.
     */
    set_trigger_mode: boolean
    approve: boolean
    /**
     * Process one of this pack's cases (`POST /runs` with `intent` `process`) or queue it (`POST
     * /cases/enqueue`): `business-operations-case-workers`, then the pack's `process_groups`.
     * Asking about one needs only `see`.
     */
    process: boolean
    rehearse: boolean
  }
  /**
   * The SAP system the pack reads from and writes to, by the poller's rule (its `sap_system`, or
   * the only system this use case reaches), with its `layers.sap.systems.<s>.system_role`. Null
   * when it names a system this use case does not reach, or names none and there are several.
   */
  sap_system?: {
    name: string
    system_role: "sandbox" | "development" | "quality" | "production"
  } | null
  /**
   * Its `source` still carries a survey marker, so nothing polls it and no case routes to it. The
   * registry decides this once; a reader never scans for the marker.
   */
  incomplete?: boolean
  /**
   * Where the cases come from. All three are empty for a pack with no source, which is legitimate —
   * nothing polls or pushes for it.
   */
  source: {
    /**
     * What makes a record an exception, and so which executor produces it: `filter`, `absence`,
     * `aging`, or `event` for a pushed one.
     */
    kind?: string
    /**
     * The SAP OData service, if any.
     */
    service?: string
    /**
     * The entity set within it.
     */
    entity?: string
    /**
     * The natural key's field names, in the order the source declares them. A case carries them as
     * a map, which keeps no order, so this says which value comes first.
     */
    key?: string[]
  }
  /**
   * This pack's own case attributes, in declaration order — which is the column order a case table
   * should render.
   */
  fields: {
    /**
     * The key inside a case's `attributes` map.
     */
    attribute: string
    /**
     * The column heading.
     */
    label: string
    /**
     * What picks the renderer.
     */
    type: "string" | "date" | "amount" | "decimal"
    /**
     * The SAP path this was read from. Blank for an attribute the poller derives rather than reads,
     * which is the honest answer rather than a guess.
     */
    sap_field: string
    /**
     * Present only on an `amount`: the attribute holding the currency to render it in. A figure
     * without its currency is a number, not money.
     */
    currency_field?: string
    /**
     * What this attribute means beyond its label, where no label or type can say it. Only `reason`
     * is defined: the field holding why the case is an exception, which a digest quotes per row. At
     * most one field per pack carries it; a pack that declares none falls back to `process_type`.
     */
    role?: "reason"
    /**
     * Present, and false, when this field should stay out of the detail panel.
     */
    panel?: boolean
  }[]
}

/**
 * An Amazon Bedrock ingestion job. `POST /sops/sync` returns the first two fields; `GET /sops` adds
 * the rest for the most recent job.
 */
export interface SopIngestion {
  job_id: string
  /**
   * Amazon Bedrock's own, `STARTING`, `IN_PROGRESS`, `COMPLETE` or `FAILED`.
   */
  status: string
  started_at?: string
  /**
   * Documents scanned. Null until Amazon Bedrock reports statistics.
   */
  documents?: number | null
}

export interface PackVersion {
  version: number
  sha256: string
  made_by: string | null
  made_at: string | null
  /**
   * The stack that minted it.
   */
  made_in: string | null
  /**
   * The verb that minted it: edit or create, else export (seed, import and adopt mint as an
   * export).
   */
  via: string
  change_note: string | null
  /**
   * The people Gateway, when the edit came from a remote MCP client; null for the app or an import.
   */
  door: {
    via?: "people-gateway"
    /**
     * The remote client: quick or copilot-studio.
     */
    client?: string
    /**
     * The person's sub.
     */
    by?: string
    /**
     * The person's username.
     */
    display?: string
  } | null
  parts: ("intake" | "procedures" | "controls" | "agent_configuration" | "evaluations")[]
  /**
   * What changed against the version before, by top-level key and by file. Empty on a bundle that
   * records none.
   */
  changes: {
    keys?: ChangeSet
    files?: ChangeSet
  }
  origin: {
    via: string
    by: string | null
    at: string | null
    change_ref: string | null
    /**
     * As the version's door, from the audit record.
     */
    door: { [key: string]: any } | null
  } | null
}

/**
 * One case of a pack's `evals.json` (`api/layer/python/example_cases.py` is the rule).
 * `seed.inputs` are the pack's seed inputs; `expected.outcome` is a key `evals-run` grades.
 */
export interface ExampleCase {
  test_id?: string
  /**
   * Served, never stored.
   */
  group?: "behaviour" | "boundaries" | "security"
  description: string
  process_type: string
  tags?: string[]
  seed?: {
    inputs?: { [key: string]: any }
    case_attributes?: { [key: string]: string }
  }
  payload?: { [key: string]: any }
  expected: {
    outcome: "auto_release" | "approval_required" | "manual_review_required" | "refused"
    reason: string
    required_tool_calls?: string[]
    forbidden_tool_calls?: string[]
    sap_state?: { [key: string]: any }
    gateway?: { [key: string]: any }
    guardrail?: { [key: string]: any }
    guardrail_stop_ok?: boolean
  }
}

export interface ChangeSet {
  added: string[]
  removed: string[]
  changed: string[]
}

/** Every route the contract declares, with its methods. */
export const API_ROUTES = {
  "/runs": ["POST"],
  "/runs/stop": ["POST"],
  "/cases": ["GET"],
  "/cases/counts": ["GET"],
  "/cases/summary": ["GET"],
  "/cases/{case_id}": ["GET"],
  "/cases/{case_id}/rating": ["PUT"],
  "/cases/{case_id}/ratings": ["GET"],
  "/cases/{case_id}/reply": ["POST"],
  "/cases/enqueue": ["POST"],
  "/proposals/{proposal_id}": ["GET"],
  "/proposals/{proposal_id}/approve": ["POST"],
  "/proposals/{proposal_id}/deny": ["POST"],
  "/lessons": ["GET"],
  "/lessons/{proposal_id}/{action}": ["POST"],
  "/deployment/settings": ["GET", "PUT"],
  "/deployment/trigger-mode": ["GET", "PUT"],
  "/deployment/stop": ["POST"],
  "/deployment/stop/clear": ["POST"],
  "/registry": ["GET"],
  "/sops/sync": ["POST"],
  "/packs": ["POST"],
  "/packs/status": ["GET"],
  "/packs/{pack_id}": ["GET", "PATCH"],
  "/packs/{pack_id}/sops": ["GET", "POST"],
  "/packs/{pack_id}/sops/{process_type}": ["GET", "PUT", "DELETE"],
  "/packs/{pack_id}/sops/{process_type}/check": ["POST"],
  "/packs/{pack_id}/rules": ["GET"],
  "/packs/{pack_id}/controls": ["GET", "PUT"],
  "/packs/{pack_id}/contacts": ["GET", "PUT"],
  "/packs/{pack_id}/trigger-mode": ["GET", "PUT"],
  "/packs/{pack_id}/base_prompt": ["GET"],
  "/packs/{pack_id}/versions": ["GET"],
  "/packs/{pack_id}/versions/{version}": ["GET"],
  "/packs/{pack_id}/evaluations": ["GET"],
  "/packs/{pack_id}/evaluations/{test_id}": ["PUT", "DELETE"],
  "/packs/{pack_id}/test-data": ["GET", "POST"],
  "/packs/{pack_id}/test-data/expectation": ["POST"],
  "/erp-events": ["POST"],
} as const
