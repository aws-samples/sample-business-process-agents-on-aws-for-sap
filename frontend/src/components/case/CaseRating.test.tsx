// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { CaseRating, caseParticipants, ratingScore } from "@/components/case/CaseRating"
import { fetchCaseRatings, submitCaseRating } from "@/services/casesService"
import { UserRating } from "@/types/cases"
import { Status as LessonStatus } from "@/types/generated-lessons"

vi.mock("@/services/casesService", () => ({
  submitCaseRating: vi.fn(),
  fetchCaseRatings: vi.fn(),
}))

const token = async () => "t"
const worker = { author: false, approver: false, case_worker: true }
const ratings = {
  "sub-me": {
    rating: UserRating.Negative,
    name: "me@example.com",
    at: "2026-11-02T10:00:00Z",
    comment: "Left through the API",
    roles: worker,
  },
  "sub-a": {
    rating: UserRating.Positive,
    name: "a@example.com",
    at: "2026-11-02T11:00:00Z",
    roles: worker,
  },
  "sub-b": {
    rating: UserRating.Positive,
    name: "b@example.com",
    at: "2026-11-02T09:00:00Z",
    roles: worker,
  },
}

beforeEach(() => {
  vi.mocked(submitCaseRating).mockReset()
  vi.mocked(submitCaseRating).mockResolvedValue({})
})

describe("CaseRating", () => {
  it("scores counted positive raters minus counted negative ones", () => {
    expect(ratingScore(undefined)).toBe(0)
    expect(ratingScore(ratings)).toBe(1)
    // A participant's rating, and one from a rater with no role, are not counted.
    expect(ratingScore(ratings, new Set(["sub-a"]))).toBe(0)
    expect(ratingScore({ x: { ...ratings["sub-a"], roles: {} } })).toBe(0)
  })

  it("finds the participants from run initiators and human decisions", () => {
    const found = caseParticipants({
      run_initiators: ["sub-1"],
      action_log: [
        { action: "human_approved", actor: "sub-2", timestamp: "t" },
        { action: "update", actor: "sub-3", timestamp: "t" },
      ] as never,
    })
    expect([...found].sort()).toEqual(["sub-1", "sub-2"])
  })

  it("names every rater and marks the operator's own vote", () => {
    render(
      <CaseRating
        caseId="ap-1"
        ratings={ratings}
        mySub="sub-me"
        participants={new Set(["sub-b"])}
        getToken={token}
        onSaved={() => {}}
      />
    )
    expect(screen.getByText("0 from 2 of 3")).toBeTruthy()
    expect(screen.getByText(/b@example\.com \(not counted\)/)).toBeTruthy()
    expect(screen.getByLabelText("Bad precedent").getAttribute("aria-pressed")).toBe("true")
    expect(screen.getByLabelText("Good precedent").getAttribute("aria-pressed")).toBe("false")
  })

  it("sends the comment with the thumb and refreshes the case", async () => {
    const onSaved = vi.fn()
    render(<CaseRating caseId="ap-1" getToken={token} onSaved={onSaved} />)
    expect(screen.getByText("Not rated")).toBeTruthy()
    expect(screen.queryByText(/proposed lesson/)).toBeNull()
    fireEvent.change(screen.getByLabelText(/Comment/), { target: { value: " Wrong vendor " } })
    fireEvent.click(screen.getByLabelText("Bad precedent"))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(submitCaseRating).toHaveBeenCalledWith("ap-1", "negative", "Wrong vendor", "t")
  })

  it("sends the API token the getter answers at each request, never one held from render", async () => {
    vi.mocked(submitCaseRating).mockResolvedValue({})
    const getToken = vi.fn().mockResolvedValueOnce("access-1").mockResolvedValueOnce("access-2")
    const onSaved = vi.fn()
    render(<CaseRating caseId="ap-1" getToken={getToken} onSaved={onSaved} />)
    fireEvent.click(screen.getByLabelText("Good precedent"))
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByLabelText("Bad precedent"))
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2))
    expect(vi.mocked(submitCaseRating).mock.calls.map(call => call[3])).toEqual([
      "access-1",
      "access-2",
    ])
  })

  it("tells a pack author that a thumbs-down comment needs another author's approval", () => {
    render(<CaseRating caseId="ap-1" author getToken={token} onSaved={() => {}} />)
    expect(screen.getByText(/becomes a proposed lesson/)).toHaveTextContent(
      /only after another author of the pack approves it/
    )
  })

  it.each([
    [{ status: LessonStatus.Proposed, proposal_id: "p-1" }, /proposed as a lesson/],
    [{ status: LessonStatus.Refused, proposal_id: "p-2" }, /screen refused your comment/],
    [
      { status: LessonStatus.NotProposed, reason: "The lesson screen is unavailable" },
      /not proposed as a lesson: The lesson screen is unavailable/,
    ],
    [
      { status: LessonStatus.NotProposed },
      /not proposed as a lesson: the screen could not be reached/,
    ],
  ])("shows what happened to the comment: %o", async (lesson, says) => {
    vi.mocked(submitCaseRating).mockResolvedValue({ lesson })
    render(<CaseRating caseId="ap-1" author getToken={token} onSaved={() => {}} />)
    fireEvent.change(screen.getByLabelText(/Comment/), { target: { value: "Pay the PO price" } })
    fireEvent.click(screen.getByLabelText("Bad precedent"))
    expect(await screen.findByRole("status")).toHaveTextContent(says)
  })

  it("keeps a comment already saved when the thumb is pressed again", async () => {
    const onSaved = vi.fn()
    render(
      <CaseRating
        caseId="ap-1"
        ratings={ratings}
        mySub="sub-me"
        getToken={token}
        onSaved={onSaved}
      />
    )
    expect((screen.getByLabelText(/Comment/) as HTMLTextAreaElement).value).toBe(
      "Left through the API"
    )
    fireEvent.click(screen.getByLabelText("Good precedent"))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(submitCaseRating).toHaveBeenCalledWith("ap-1", "positive", "Left through the API", "t")
  })

  it("shows the server's refusal to a participant", async () => {
    vi.mocked(submitCaseRating).mockRejectedValueOnce(
      new Error("You took part in a run on this case, so someone else must rate it")
    )
    render(<CaseRating caseId="ap-1" getToken={token} onSaved={() => {}} />)
    fireEvent.click(screen.getByLabelText("Good precedent"))
    expect((await screen.findByRole("alert")).textContent).toMatch(/someone else must rate it/)
  })

  it("shows the history with overridden ratings struck through", async () => {
    vi.mocked(fetchCaseRatings).mockResolvedValue([
      {
        rating_id: "2",
        value: "negative",
        rationale: "Wrong vendor",
        case_id: "ap-1",
        pack_id: "finance_ops",
        source: { type: "HUMAN", id: "sub-me", name: "me@example.com" },
        roles: worker,
        created_at: "2026-11-02T10:00:00Z",
        overrides: "1",
        valid: true,
      },
      {
        rating_id: "1",
        value: "positive",
        case_id: "ap-1",
        pack_id: "finance_ops",
        source: { type: "HUMAN", id: "sub-me", name: "me@example.com" },
        roles: worker,
        created_at: "2026-11-01T10:00:00Z",
        valid: false,
        invalidated_at: "2026-11-02T10:00:00Z",
      },
    ])
    render(<CaseRating caseId="ap-1" ratings={ratings} getToken={token} onSaved={() => {}} />)
    fireEvent.click(screen.getByRole("button", { name: /History/ }))
    const old = await screen.findByText(/overridden/)
    expect(old.closest("li")?.className).toContain("line-through")
    const current = screen.getAllByText(/Wrong vendor/).map(n => n.closest("li"))
    expect(current.some(li => li && !li.className.includes("line-through"))).toBe(true)
    expect(fetchCaseRatings).toHaveBeenCalledWith("ap-1", "t")
  })
})
