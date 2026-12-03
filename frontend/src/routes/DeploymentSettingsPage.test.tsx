// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect, vi, afterEach } from "vitest"
import { screen, cleanup, fireEvent, within } from "@testing-library/react"
import { renderRoutes, signInAs, serveMockApi } from "@/test/mockApi"

vi.mock("@/lib/config", async () => {
  const { MOCK_API_URL } = await import("@/test/mockApi")
  return { getConfig: vi.fn(async () => ({ apiUrl: MOCK_API_URL })) }
})
vi.mock("@/hooks/useApi", () => {
  const token = async () => "mock-token"
  return { useApi: () => token }
})
vi.mock("react-oidc-context", () => ({
  useAuth: () => ({ isAuthenticated: true, user: { profile: {} } }),
}))
vi.mock("@/hooks/useIsAdmin", () => ({ useIsAdmin: () => false }))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import DeploymentSettingsPage from "@/routes/DeploymentSettingsPage"
import { resetMockContacts } from "@/mocks/handlers"
import { toast } from "sonner"

serveMockApi()

const open = () =>
  renderRoutes("/deployment", [{ path: "/deployment", element: <DeploymentSettingsPage /> }])
const card = async () =>
  (await screen.findByText("Who the procedures name", { exact: false })).closest(
    "[data-slot=card]"
  ) as HTMLElement

describe("The deployment's contacts", () => {
  afterEach(() => {
    cleanup()
    localStorage.clear()
    resetMockContacts()
    vi.mocked(toast.error).mockClear()
  })

  it("saves an emptied contact as unset, and badges it for the packs that cite it", async () => {
    signInAs("operator")
    open()
    const input = (await screen.findByLabelText("Warehouse")) as HTMLInputElement
    expect(input.value).toBe("warehouse@example.com")
    fireEvent.change(input, { target: { value: "  " } })
    fireEvent.click(within(await card()).getByRole("button", { name: "Save" }))
    // The mock refuses anything but an address or null, so an Unset badge means null went.
    expect(await within(await card()).findByText("Unset")).toBeInTheDocument()
    expect(toast.error).not.toHaveBeenCalled()
    expect(
      screen.getByText(/Cited by finance_ops\. Their cases that cite it wait/)
    ).toBeInTheDocument()
  })

  it("adds a new contact by a lower snake-case key", async () => {
    signInAs("operator")
    open()
    const key = await screen.findByLabelText("New contact key")
    fireEvent.change(key, { target: { value: "Tax-Team" } })
    fireEvent.change(screen.getByLabelText("New contact address"), {
      target: { value: "tax@example.com" },
    })
    expect(screen.getByText(/Lower snake-case, as tax_team/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled()
    fireEvent.change(key, { target: { value: "tax_team" } })
    fireEvent.click(screen.getByRole("button", { name: "Add" }))
    fireEvent.click(within(await card()).getByRole("button", { name: "Save" }))
    const added = (await screen.findByLabelText("Tax team")) as HTMLInputElement
    expect(added.value).toBe("tax@example.com")
    expect(await screen.findByText("No pack's procedures cite it.")).toBeInTheDocument()
  })

  it("is read only to anyone outside the admins group", async () => {
    signInAs("analyst")
    open()
    const c = await card()
    expect(await screen.findByLabelText("AP team")).toHaveAttribute("readonly")
    expect(within(c).getByText("Read only")).toBeInTheDocument()
    expect(within(c).queryByRole("button", { name: "Save" })).toBeNull()
    expect(within(c).queryByLabelText("New contact key")).toBeNull()
  })
})
