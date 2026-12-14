// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { RouterProvider, createBrowserRouter } from "react-router"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { AuthProvider } from "@/components/auth/AuthProvider"
import { TooltipProvider } from "@sap-kit/app/ui/tooltip"
import { ChatViewProvider } from "@sap-kit/app/chat/ChatView"
import { When } from "@/components/When"
import { toolTick } from "@/lib/toolLabel"
import AppRoutes from "./routes"

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
    },
  },
})

/** Chat times as every page shows them, and this app's tool verbs, for the kit's chat. */
function ChatTime({ at }: { at: string }) {
  return <When at={at} focusable={false} />
}
const CHAT_VIEW = { toolTick, Time: ChatTime }

/**
 * A data router with one catch-all route, so the app's own `<Routes>` stay as they are and a
 * page can block navigation while it holds unsaved work (`useBlocker`, the procedure editor).
 */
const router = createBrowserRouter([
  {
    path: "*",
    element: (
      <AuthProvider>
        <TooltipProvider>
          <ChatViewProvider value={CHAT_VIEW}>
            <AppRoutes />
          </ChatViewProvider>
        </TooltipProvider>
      </AuthProvider>
    ),
  },
])

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}
