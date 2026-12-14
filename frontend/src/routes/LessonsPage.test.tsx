// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect, vi, afterEach, beforeEach } from "vitest"
import { screen, cleanup, fireEvent, waitFor, within } from "@testing-library/react"
import { renderRoutes, signInAs, serveMockApi } from "@/test/mockApi"

vi.mock("@/lib/config", async () => {
  const { MOCK_API_URL } = await import("@/test/mockApi")
  return { getConfig: vi.fn(async () => ({ apiUrl: MOCK_API_URL, features: {} })) }
})
vi.mock("@/hooks/useApi", () => {
  const token = async () => "mock-token"
  return { useApi: () => token }
})
vi.mock("react-oidc-context", () => ({
  useAuth: () => ({ isAuthenticated: true, user: { profile: { sub: "mock-operator" } } }),
}))
vi.mock("@/services/lessonsService", () => ({ fetchLessons: vi.fn(), reviewLesson: vi.fn() }))

import LessonsPage from "@/routes/LessonsPage"
import { fetchLessons, reviewLesson } from "@/services/lessonsService"
import { Action, LessonStatus, type LessonProposal } from "@/types/generated-lessons"

serveMockApi()

const now = Math.floor(Date.now() / 1000)
let n = 0
const lesson = (over: Partial<LessonProposal> = {}): LessonProposal => ({
  proposal_id: `00000000-0000-4000-8000-00000000000${n++}`,
  pack_id: "finance_ops",
  process_type: "price_variance",
  scope_vendor: "17300001",
  text: "Match freight to the freight PO line.",
  screen: { action: Action.None },
  proposed_by: "sub-ana",
  proposed_by_name: "ana@example.com",
  source_case: "FIN-ABC",
  status: LessonStatus.Proposed,
  created_at: now - 3600,
  expires_at: now + 29 * 86400,
  mine: false,
  may_approve: true,
  ...over,
})
const serve = (...items: LessonProposal[]) =>
  vi.mocked(fetchLessons).mockResolvedValue({ packs: ["finance_ops"], items })
const open = (path = "/lessons") =>
  renderRoutes(path, [{ path: "/lessons", element: <LessonsPage /> }])
const where = () => screen.getByLabelText("location").textContent
const item = async (text: string) => (await screen.findByText(text)).closest("li") as HTMLElement

describe("Lessons", () => {
  beforeEach(() => signInAs("operator"))
  afterEach(() => {
    cleanup()
    localStorage.clear()
    vi.mocked(fetchLessons).mockReset()
    vi.mocked(reviewLesson).mockReset()
  })

  it("sends anyone who authors no pack back to Cases", async () => {
    serve(lesson())
    signInAs("approver")
    open()
    await waitFor(() => expect(where()).toBe("/cases"))
    expect(fetchLessons).not.toHaveBeenCalled()
  })

  it("lists the queue of the caller's packs, and filters it by status and pack", async () => {
    serve(lesson({ text: "For one supplier" }), lesson({ text: "For all", scope_vendor: "all" }))
    open()
    const one = await item("For one supplier")
    expect(within(one).getByText(/Supplier 17300001/)).toBeInTheDocument()
    expect(within(one).getByText(/ana@example\.com/)).toBeInTheDocument()
    expect(within(one).getByRole("link", { name: "FIN-ABC" })).toHaveAttribute(
      "href",
      "/cases/FIN-ABC"
    )
    expect(within(await item("For all")).getByText(/Every supplier/)).toBeInTheDocument()
    expect(fetchLessons).toHaveBeenLastCalledWith(
      { status: "proposed", packId: undefined },
      "mock-token"
    )

    fireEvent.click(screen.getByRole("tab", { name: "Approved" }))
    await waitFor(() =>
      expect(fetchLessons).toHaveBeenLastCalledWith(
        { status: "approved", packId: undefined },
        "mock-token"
      )
    )
    fireEvent.change(screen.getByLabelText("Pack"), { target: { value: "finance_ops" } })
    await waitFor(() =>
      expect(fetchLessons).toHaveBeenLastCalledWith(
        { status: "approved", packId: "finance_ops" },
        "mock-token"
      )
    )
    expect(where()).toBe("/lessons?status=approved&pack=finance_ops")
  })

  it("keeps Approve disabled, with the reason, on the caller's own and an excluded proposal", async () => {
    serve(
      lesson({ text: "Mine", mine: true, may_approve: false }),
      lesson({ text: "Excluded", may_approve: false })
    )
    open()
    const mine = await item("Mine")
    expect(within(mine).getByText("Needs another author")).toBeInTheDocument()
    const own = within(mine).getByRole("button", { name: "Approve" })
    expect(own).toHaveAttribute("aria-disabled", "true")
    fireEvent.click(own)
    fireEvent.pointerEnter(own)
    fireEvent.mouseEnter(own)
    expect(await screen.findByText(/You proposed this lesson/)).toBeInTheDocument()

    const excluded = within(await item("Excluded")).getByRole("button", { name: "Approve" })
    expect(excluded).toHaveAttribute("aria-disabled", "true")
    fireEvent.click(excluded)
    expect(reviewLesson).not.toHaveBeenCalled()
  })

  it("asks for a reason before Reject and Retire", async () => {
    const proposed = lesson({ text: "Proposed one" })
    const approved = lesson({
      text: "Approved one",
      status: LessonStatus.Approved,
      may_approve: false,
      memory_record_id: "mem-1",
    })
    serve(proposed, approved)
    vi.mocked(reviewLesson).mockResolvedValue({ lesson: proposed })
    open()

    const p = await item("Proposed one")
    fireEvent.click(within(p).getByRole("button", { name: "Reject" }))
    const reject = within(p).getByRole("button", { name: "Reject lesson" })
    expect(reject).toBeDisabled()
    fireEvent.change(within(p).getByLabelText(/Why reject it/), { target: { value: "   " } })
    expect(reject).toBeDisabled()
    fireEvent.change(within(p).getByLabelText(/Why reject it/), {
      target: { value: " Wrong rule " },
    })
    fireEvent.click(reject)
    await waitFor(() =>
      expect(reviewLesson).toHaveBeenCalledWith(
        proposed.proposal_id,
        "reject",
        "Wrong rule",
        "mock-token"
      )
    )
    expect(await screen.findByText(/^Rejected\./)).toBeInTheDocument()

    const a = await item("Approved one")
    expect(within(a).queryByRole("button", { name: "Approve" })).toBeNull()
    fireEvent.click(within(a).getByRole("button", { name: "Retire" }))
    const retire = within(a).getByRole("button", { name: "Retire lesson" })
    expect(retire).toBeDisabled()
    expect(within(a).getByLabelText(/Why retire it/)).toHaveAttribute("maxLength", "500")
    fireEvent.change(within(a).getByLabelText(/Why retire it/), {
      target: { value: "Policy changed" },
    })
    fireEvent.click(retire)
    await waitFor(() =>
      expect(reviewLesson).toHaveBeenCalledWith(
        approved.proposal_id,
        "retire",
        "Policy changed",
        "mock-token"
      )
    )
  })

  it("says so when an approval's Memory record is not written yet (202)", async () => {
    const l = lesson()
    serve(l)
    vi.mocked(reviewLesson).mockResolvedValue({
      lesson: { ...l, status: LessonStatus.Approved },
      written: false,
    })
    open()
    fireEvent.click(within(await item(l.text)).getByRole("button", { name: "Approve" }))
    const status = await screen.findByText(/runs do not read it yet/)
    expect(status).toHaveTextContent(/lessons reconcile/)
    expect(reviewLesson).toHaveBeenCalledWith(l.proposal_id, "approve", undefined, "mock-token")
  })

  it("offers Approve again on an approved lesson with no record", async () => {
    serve(lesson({ status: LessonStatus.Approved, may_approve: false }))
    vi.mocked(reviewLesson).mockResolvedValue({ lesson: lesson(), written: true })
    open()
    const again = within(await item(lesson().text)).getByRole("button", { name: "Approve again" })
    fireEvent.click(again)
    expect(await screen.findByText(/Runs read this lesson from now on/)).toBeInTheDocument()
  })

  it("shows a 409 refusal in the API's words", async () => {
    serve(lesson())
    vi.mocked(reviewLesson).mockRejectedValue(
      Object.assign(
        new Error(
          "You took part in a run on the case this lesson came from, so another author must approve it"
        ),
        { status: 409 }
      )
    )
    open()
    fireEvent.click(within(await item(lesson().text)).getByRole("button", { name: "Approve" }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/You took part in a run/)
  })

  it("renders a lesson's text as plain text", async () => {
    const attack = `<img src=x onerror="window.__pwned=1"> **bold** [link](https://example.com)`
    serve(lesson({ text: attack }))
    const { container } = open()
    expect(await screen.findByText(attack)).toBeInTheDocument()
    expect(container.querySelector("img")).toBeNull()
    expect(container.querySelector("strong")).toBeNull()
    expect(screen.queryByRole("link", { name: "link" })).toBeNull()
    expect((window as { __pwned?: number }).__pwned).toBeUndefined()
  })

  it("marks an expired proposal", async () => {
    serve(lesson({ text: "Old", expired: true, may_approve: false, expires_at: now - 60 }))
    open()
    const old = await item("Old")
    expect(within(old).getByText("Expired")).toBeInTheDocument()
    expect(within(old).getByRole("button", { name: "Approve" })).toHaveAttribute(
      "aria-disabled",
      "true"
    )
  })
})
