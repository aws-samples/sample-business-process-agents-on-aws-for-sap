// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect } from "vitest"
import { CaseStatus, type WorkItem } from "@/types/cases"
import { AP_PACK } from "@/test/packs"
import type { PackControls } from "@/services/controlsService"
import {
  AWAITS_DECISION,
  awaitsDecision,
  checksPhrase,
  decisionMode,
  needsTwoApprovers,
  outcomesFor,
  pendingApprovals,
} from "@/lib/decision"
import { guardLabel } from "@/lib/packParts"

const base: WorkItem = {
  case_id: "ap-1",
  key: {},
  pack_id: "finance_ops",
  process_type: "invoice_matching",
  status: CaseStatus.AwaitingHumanInput,
  created_at: "2026-11-19T10:00:00Z",
  updated_at: "2026-11-19T10:00:00Z",
  attributes: { amount: 151000, currency: "USD" },
  agent_traces: [{ trace_id: "t", timestamp: "2026-11-19T10:00:00Z", segments: [] }],
}

const limit = (value: number) => ({
  value,
  kind: "limit" as const,
  source: "",
  guarded_by: [],
  ceiling: value,
})
const controls = {
  limits: { AUTO_WRITE_LIMIT_USD: limit(50000), DUAL_APPROVAL_LIMIT_USD: limit(150000) },
  write_guards: ["po_reference", "no_duplicate", "gr_coverage"],
} as unknown as PackControls

describe("A decision", () => {
  it("keeps acronyms upper case in write check names", () => {
    expect(guardLabel("po_reference")).toBe("PO reference")
    expect(guardLabel("gr_coverage")).toBe("GR coverage")
    expect(guardLabel("within_tolerance_or_approved")).toBe("Within tolerance or approved")
    expect(checksPhrase(controls)).toBe("PO reference, no duplicate, GR coverage")
  })

  it("offers the case's own options, then a reply; a write waits on its proposal", () => {
    expect(outcomesFor(base).map(o => [o.label, o.decision])).toEqual([["Reply only", "replied"]])
    const withOptions = {
      ...base,
      decision_options: {
        recorded_at: "2026-11-20T09:14:03+00:00",
        options: [
          { id: "short_pay", label: "Short pay", effect: "Asks for a credit memo." },
          { id: "deny", label: "Deny", effect: "The AP team reviews it." },
        ],
      },
    } as unknown as WorkItem
    expect(outcomesFor(withOptions).map(o => [o.label, o.decision, o.optionId])).toEqual([
      ["Short pay", "chose", "short_pay"],
      ["Deny", "chose", "deny"],
      ["Reply only", "replied", undefined],
    ])
  })

  it("needs two approvers above the limit, or in another currency than the pack's", () => {
    expect(needsTwoApprovers(base, AP_PACK, controls).needed).toBe(true)
    const small = { ...base, attributes: { amount: 1000, currency: "USD" } }
    expect(needsTwoApprovers(small, AP_PACK, controls).needed).toBe(false)
    const euro = { ...base, attributes: { amount: 1000, currency: "EUR" } }
    expect(needsTwoApprovers(euro, AP_PACK, controls).needed).toBe(true)
    // A pack whose limits are in EUR compares it, and USD is then the other currency.
    const inEuro = { ...controls, limit_currency: "EUR" } as PackControls
    expect(needsTwoApprovers(euro, AP_PACK, inEuro).needed).toBe(false)
    expect(needsTwoApprovers(small, AP_PACK, inEuro).needed).toBe(true)
  })

  it("counts approvals since the last run, one per person, ended by another decision", () => {
    const log = [
      {
        action: "human_approved",
        actor: "a",
        actor_display: "Ann",
        timestamp: "2026-11-19T09:00:00Z",
      },
      { action: "human_denied", actor: "b", timestamp: "2026-11-19T10:01:00Z" },
      {
        action: "human_approved",
        actor: "c",
        actor_display: "Cy",
        timestamp: "2026-11-19T10:02:00Z",
      },
      {
        action: "human_approved",
        actor: "c",
        actor_display: "Cy",
        timestamp: "2026-11-19T10:03:00Z",
      },
    ]
    const approvals = pendingApprovals({ ...base, action_log: log } as unknown as WorkItem)
    expect(approvals.map(a => a.name)).toEqual(["Cy"])
  })

  it("asks for a reply on a question and a decision on an approval, both sent", () => {
    // The case tool stamps `inquiry_sent_at` on every park, so it tells neither apart.
    const sent = { ...base, inquiry_sent_at: "2026-11-19T10:00:00Z" }
    expect(decisionMode(sent)).toBe("reply")
    expect(decisionMode({ ...base, status: CaseStatus.Processing })).toBe("idle")
  })

  it("decides a case whose run paused on a proposal on its card, with no reply on offer", () => {
    const paused = { ...base, inquiry_sent_at: "2026-11-19T10:00:00Z", open_proposal_id: "p-1" }
    expect(decisionMode(paused)).toBe("decide")
    // A reply would start a turn that cancels the paused write, so the API refuses one.
    expect(outcomesFor(paused)).toEqual([])
    expect(outcomesFor(base).map(o => o.id)).toEqual(["replied"])
  })
})

describe("awaitsDecision", () => {
  const access = (approve: boolean) => ({ ...AP_PACK, access: { ...AP_PACK.access!, approve } })
  const paused = { ...base, open_proposal_id: "proposal-1" }

  it("refuses a turn to a non-approver while the case waits on its proposal", () => {
    expect(awaitsDecision(paused, access(false))).toBe(AWAITS_DECISION)
  })

  it("lets an approver, or anyone on a case without a proposal, start a turn", () => {
    expect(awaitsDecision(paused, access(true))).toBeNull()
    expect(awaitsDecision(base, access(false))).toBeNull()
    // With no access the app does not guess; the route decides.
    expect(awaitsDecision(paused, { ...AP_PACK, access: undefined })).toBeNull()
  })
})
