// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect, vi, afterEach } from "vitest"
import { screen, cleanup, fireEvent, waitFor, within } from "@testing-library/react"
import { useQuery } from "@tanstack/react-query"
import { renderRoutes, signInAs, serveMockApi } from "@/test/mockApi"
import { CASES, proposalIdFor } from "@/mocks/fixtures"
import { resetMockCases } from "@/mocks/handlers"
import type { WorkItem } from "@/types/cases"

vi.mock("@/lib/config", async () => {
  const { MOCK_API_URL } = await import("@/test/mockApi")
  return { getConfig: vi.fn(async () => ({ apiUrl: MOCK_API_URL, features: {} })) }
})
vi.mock("@/hooks/useApi", () => {
  const token = async () => "mock-token"
  return { useApi: () => token }
})
const profile = { sub: "mock-approver" }
vi.mock("react-oidc-context", () => ({
  useAuth: () => ({ isAuthenticated: true, user: { profile } }),
}))
// The registry as mock mode serves it, with the pack's SAP system's system role switchable.
const env = { system_role: "" }
vi.mock("@/hooks/useRegistry", async importOriginal => {
  const real = await importOriginal<typeof import("@/hooks/useRegistry")>()
  return {
    ...real,
    useRegistry: () => {
      const r = real.useRegistry()
      if (!env.system_role) return r
      const byId = Object.fromEntries(
        Object.entries(r.byId).map(([id, p]) => [
          id,
          { ...p, sap_system: { name: "s4", system_role: env.system_role } },
        ])
      )
      return { ...r, byId }
    },
  }
})

import { DecisionPanel } from "@/components/case/DecisionPanel"
import { fetchCase, replyToCase } from "@/services/casesService"
import { stopDeployment } from "@/services/deploymentService"
import { denyProposal, fetchProposal } from "@/services/proposalsService"

serveMockApi()

const byDoc = (doc: string) => CASES.find(c => c.document_number === doc)!
const decided = vi.fn()

/** The panel over the case as the mock API serves it now, or over a copy the caller holds. */
function Panel({ id, stale }: { id: string; stale?: WorkItem }) {
  const q = useQuery({
    queryKey: ["case", id],
    queryFn: () => fetchCase(id, "mock-token"),
    enabled: !stale,
  })
  const c = stale ?? q.data
  return c ? (
    <DecisionPanel
      c={c}
      onDecided={decided}
      onRefresh={() => void q.refetch()}
      after="the next case in Needs you opens"
    />
  ) : null
}

const open = (doc: string, stale = false) => {
  const c = byDoc(doc)
  return renderRoutes("/", [
    { path: "/", element: <Panel id={c.case_id} stale={stale ? structuredClone(c) : undefined} /> },
  ])
}

const reason = () => screen.getByRole("textbox", { name: /Reason/ })
/** The kit's card for the write the case waits on, once its proposal is read. */
const card = async () => within(await screen.findByRole("region", { name: "Proposed SAP change" }))

describe("The decision panel", () => {
  afterEach(() => {
    cleanup()
    resetMockCases()
    localStorage.clear()
    decided.mockReset()
    env.system_role = ""
    profile.sub = "mock-approver"
  })

  it("asks the agent's question and takes one answer", async () => {
    signInAs("approver")
    open("5100001981")
    expect(await screen.findByText("The agent asks")).toBeInTheDocument()
    expect(screen.queryByRole("radio")).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole("textbox", { name: /Your answer/ }), {
      target: { value: "Tier 2 pricing applies from 1 Nov." },
    })
    fireEvent.click(screen.getByRole("button", { name: "Send and resume" }))
    await waitFor(() =>
      expect(decided).toHaveBeenCalledWith(
        expect.objectContaining({ outcome: expect.objectContaining({ decision: "replied" }) })
      )
    )
  })

  it("says why a person decides and shows the change on the kit's proposal card", async () => {
    signInAs("approver")
    open("5100001976")
    expect(
      await screen.findByText(
        "52,500 USD is above this deployment's auto-write limit of 50,000 USD."
      )
    ).toBeInTheDocument()
    const proposal = await card()
    expect(proposal.getByText(/the agent makes this change in s4, a sandbox/)).toBeInTheDocument()
    expect(
      proposal.getByText(/the checks re-read SAP: PO reference, no duplicate, GR coverage/)
    ).toBeInTheDocument()
    expect(proposal.getByText("Release on API_SUPPLIERINVOICE_PROCESS_SRV")).toBeInTheDocument()
    expect(proposal.getByText("PaymentBlockingReason")).toBeInTheDocument()
    // The clause by the SOP's name and its section (round five).
    expect(screen.getByText("Price variance 3.3")).toBeInTheDocument()
  })

  it("approves the write on its proposal and hands the decision back", async () => {
    signInAs("approver")
    open("5100001976")
    fireEvent.click((await card()).getByRole("button", { name: "Approve" }))
    await waitFor(() =>
      expect(decided).toHaveBeenCalledWith(
        expect.objectContaining({ outcome: expect.objectContaining({ decision: "approved" }) })
      )
    )
    expect((await fetchProposal(proposalIdFor("5100001976"), "mock-token")).status).toBe("approved")
  })

  it("shows the card for a case whose run paused on its proposal, and no reply box", async () => {
    // The kit's approvals leave only the proposal's id on the case (the live B9 case).
    signInAs("approver")
    open("5100002011")
    expect(await card()).toBeTruthy()
    expect(screen.getByText("Your decision")).toBeInTheDocument()
    expect(screen.queryByText("The agent asks")).not.toBeInTheDocument()
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Send/ })).not.toBeInTheDocument()
  })

  it("denies the write on its proposal", async () => {
    signInAs("approver")
    open("5100002011")
    fireEvent.click((await card()).getByRole("button", { name: "Deny" }))
    await waitFor(() =>
      expect(decided).toHaveBeenCalledWith(
        expect.objectContaining({ outcome: expect.objectContaining({ decision: "denied" }) })
      )
    )
  })

  it("offers the case's own options, each with what it does, and needs a reason first", async () => {
    signInAs("approver")
    open("5100001976")
    const shortPay = await screen.findByRole("radio", { name: /Short pay/ })
    expect(screen.getByText(/Pay what the PO supports/)).toBeInTheDocument()
    // The run waits on its proposal: a reply would cancel it, so none is offered.
    expect(screen.queryByRole("radio", { name: /Reply only/ })).not.toBeInTheDocument()
    fireEvent.click(shortPay)
    expect(screen.getByText("Short pay makes no change in SAP.")).toBeInTheDocument()
    const submit = screen.getByRole("button", { name: "Short pay" })
    expect(submit).toHaveAttribute("aria-disabled", "true")
    fireEvent.click(submit)
    expect(decided).not.toHaveBeenCalled()
    fireEvent.change(reason(), { target: { value: "Supplier agreed to a credit memo." } })
    fireEvent.click(screen.getByRole("button", { name: "Short pay" }))
    await waitFor(() =>
      expect(decided).toHaveBeenCalledWith(
        expect.objectContaining({
          outcome: expect.objectContaining({ decision: "chose", optionId: "short_pay" }),
        })
      )
    )
  })

  it("says so when the write lands in production", async () => {
    signInAs("approver")
    env.system_role = "production"
    open("5100002011", true)
    expect((await card()).getByText(/this change in s4, the production system/)).toBeInTheDocument()
  })

  it("keeps the decision from a person the pack does not let approve, and says why", async () => {
    signInAs("worker")
    profile.sub = "mock-worker"
    open("5100002011", true)
    const proposal = await card()
    // The reason shows once the registry says this person may not approve.
    expect(
      await proposal.findByText(/Only the pack's approvers decide: ap-manager/)
    ).toBeInTheDocument()
    const approve = proposal.getByRole("button", { name: "Approve" })
    expect(approve).toBeDisabled()
    expect(approve).toHaveAccessibleDescription(/Only the pack's approvers decide: ap-manager/)
    expect(proposal.getByRole("button", { name: "Deny" })).toBeDisabled()
  })

  it("counts two approvers on a case that recorded one, and refuses the same one twice", async () => {
    signInAs("approver")
    open("5100002011")
    const proposal = await card()
    expect(proposal.getByText("Approvals 1 of 2")).toBeInTheDocument()
    fireEvent.click(proposal.getByRole("button", { name: "Approve" }))
    expect(await screen.findByText(/You approved this proposal already/)).toBeInTheDocument()
    expect(decided).not.toHaveBeenCalled()
  })

  it("offers Refresh when the proposal was decided before the decision reached it", async () => {
    signInAs("approver")
    open("5100001976", true)
    const approve = (await card()).getByRole("button", { name: "Approve" })
    // Someone else decides first; this panel still shows the proposal it read.
    await denyProposal(proposalIdFor("5100001976"), "mock-token")
    fireEvent.click(approve)
    expect(await screen.findByText("This case moved on")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument()
    expect(decided).not.toHaveBeenCalled()
  })

  it("shows a standing stop's refusal in its words, with nothing recorded and no Refresh", async () => {
    signInAs("operator")
    profile.sub = "mock-operator"
    await stopDeployment("Check releases", "mock-token")
    open("5100001976")
    fireEvent.click((await card()).getByRole("button", { name: "Approve" }))
    expect(await screen.findByText("Not sent")).toBeInTheDocument()
    expect(screen.getByText(/An emergency stop stands: Check releases/)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Refresh" })).toBeNull()
    expect((await fetchProposal(proposalIdFor("5100001976"), "mock-token")).approvals).toBe(0)
    expect((await fetchCase(byDoc("5100001976").case_id, "mock-token")).action_log).toEqual(
      byDoc("5100001976").action_log
    )
    expect(decided).not.toHaveBeenCalled()
  })

  it("refuses a choice from the reply route while a stop stands, with nothing recorded", async () => {
    signInAs("operator")
    profile.sub = "mock-operator"
    await stopDeployment("Check releases", "mock-token")
    open("5100001976")
    fireEvent.change(await screen.findByRole("textbox", { name: /Reason/ }), {
      target: { value: "Agreed." },
    })
    fireEvent.click(screen.getByRole("button", { name: "Short pay" }))
    expect(await screen.findByText("Not sent")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Refresh" })).toBeNull()
    expect(decided).not.toHaveBeenCalled()
  })

  it("answers a write approved on the reply route with its proposal's route", async () => {
    const c = byDoc("5100001976")
    await expect(replyToCase(c.case_id, "Agreed.", "approved", "mock-token")).rejects.toThrow(
      /approved or denied on its proposal/
    )
  })

  it("has nothing to decide on a case that is not waiting for a person", async () => {
    signInAs("approver")
    open("5100002031")
    expect(await screen.findByText(/Nothing to decide yet/)).toBeInTheDocument()
  })
})
