// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { lazy, Suspense, useCallback, type PropsWithChildren } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { AuthProvider as KitAuthProvider } from "@sap-kit/app/shell/AuthProvider"
import { AutoSignin } from "@sap-kit/app/shell/AutoSignin"
import { useBrand } from "@/hooks/useBrand"
import { useSilentSignInOn401 } from "@/hooks/useApi"
import { getConfig } from "@/lib/config"
import { clearOperatorContext } from "@/lib/signOut"

// Mock mode's fake sign-in. Null in a build, so neither it nor its import is bundled.
const MockAuthProvider =
  import.meta.env.DEV && import.meta.env.VITE_MOCK === "1"
    ? lazy(() => import("@/mocks/MockAuthProvider"))
    : null

/** Under the kit's sign-in: a 401 from this app's API retries through a silent renewal. */
function SignedIn({ children }: PropsWithChildren) {
  useSilentSignInOn401()
  return <>{children}</>
}

/** The cases and focused case in this window, dropped when the session ends. */
function useSessionEnd(): () => void {
  const queryClient = useQueryClient()
  return useCallback(() => clearOperatorContext(queryClient), [queryClient])
}

function MockBackedAuthProvider({ children }: PropsWithChildren) {
  const brand = useBrand()
  const onSessionEnd = useSessionEnd()
  const Mock = MockAuthProvider!
  return (
    <Suspense fallback={null}>
      <Mock>
        <AutoSignin brand={brand} onSessionEnd={onSessionEnd}>
          <SignedIn>{children}</SignedIn>
        </AutoSignin>
      </Mock>
    </Suspense>
  )
}

/** The app kit's sign-in against the platform's user pool, from aws-exports.json. */
function OidcBackedAuthProvider({ children }: PropsWithChildren) {
  const brand = useBrand()
  const onSessionEnd = useSessionEnd()
  return (
    <KitAuthProvider settings={getConfig} brand={brand} onSessionEnd={onSessionEnd}>
      <SignedIn>{children}</SignedIn>
    </KitAuthProvider>
  )
}

const AuthProvider = MockAuthProvider ? MockBackedAuthProvider : OidcBackedAuthProvider

export { AuthProvider }
