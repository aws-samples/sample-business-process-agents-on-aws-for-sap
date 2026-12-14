// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect, vi } from "vitest"
import { render } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

const { clearOperatorContext, kitProps } = vi.hoisted(() => ({
  clearOperatorContext: vi.fn(),
  kitProps: { current: null as null | { onSessionEnd?: () => void } },
}))

vi.mock("@/lib/signOut", () => ({ clearOperatorContext }))
vi.mock("@/hooks/useApi", () => ({ useSilentSignInOn401: () => {} }))
vi.mock("@sap-kit/app/shell/AuthProvider", () => ({
  AuthProvider: (props: { onSessionEnd?: () => void }) => {
    kitProps.current = props
    return null
  },
}))

import { AuthProvider } from "./AuthProvider"

describe("AuthProvider", () => {
  it("hands the kit a session end that clears the operator's context from the query client", () => {
    const queryClient = new QueryClient()
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <div />
        </AuthProvider>
      </QueryClientProvider>,
    )
    kitProps.current!.onSessionEnd!()
    expect(clearOperatorContext).toHaveBeenCalledWith(queryClient)
  })
})
