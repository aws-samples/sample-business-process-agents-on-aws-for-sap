// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react"
import { FileText, Inbox, LayoutGrid, Lightbulb, Package, Server } from "lucide-react"
import {
  CommandMenu as KitCommandMenu,
  type CommandSection,
} from "@sap-kit/app/shell/CommandMenu"
import { useLessonsEnabled } from "@/hooks/useLessonsEnabled"
import { useRegistry } from "@/hooks/useRegistry"
import { useQuery } from "@tanstack/react-query"
import { useAuth } from "react-oidc-context"
import { useApi } from "@/hooks/useApi"
import { queryCases } from "@/services/casesService"
import { mayAuthor } from "@/lib/registry"

/**
 * ⌘K: go to a page, a pack or a case by its document number, or ask the assistant about
 * what you typed. Cases come from the server's search (`GET /cases?q=`, a prefix of the
 * document number, party or case id) once three characters are typed, eight at most.
 */
export function CommandMenu({
  open,
  onOpenChange,
  onAsk,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onAsk: (question: string) => void
}) {
  const registry = useRegistry()
  const lessons = useLessonsEnabled()
  const auth = useAuth()
  const getToken = useApi()
  const [query, setQuery] = useState("")
  const needle = query.trim()
  const cases = useQuery({
    queryKey: ["cases", "lookup", needle],
    queryFn: async () => (await queryCases({ q: needle, limit: 8 }, await getToken())).items,
    enabled: open && auth.isAuthenticated && needle.length >= 3,
  })

  const pages = [
    { label: "Cases", to: "/cases", icon: Inbox },
    { label: "All packs", to: "/packs", icon: LayoutGrid },
    ...(lessons && registry.packs.some(mayAuthor)
      ? [{ label: "Lessons", to: "/lessons", icon: Lightbulb }]
      : []),
    { label: "Deployment settings", to: "/deployment", icon: Server },
  ]

  const sections: CommandSection[] = [
    {
      heading: "Cases",
      entries:
        needle.length >= 3
          ? (cases.data ?? []).map(c => ({
              // The server already matched; the query keeps cmdk from filtering it out.
              value: `${needle} ${c.document_number ?? ""} ${c.case_id}`,
              icon: FileText,
              to: `/cases/${encodeURIComponent(c.case_id)}?view=all`,
              label: (
                <>
                  <span className="font-mono">{c.document_number ?? c.case_id}</span>
                  <span className="truncate text-muted-foreground">{c.title}</span>
                </>
              ),
            }))
          : [],
    },
    {
      heading: "Packs",
      entries: registry.packs.map(p => ({
        value: `${p.display_name} ${p.id}`,
        label: p.display_name,
        icon: Package,
        to: `/packs/${encodeURIComponent(p.id)}`,
      })),
    },
    {
      heading: "Pages",
      entries: pages.map(p => ({ value: p.label, label: p.label, icon: p.icon, to: p.to })),
    },
  ]

  return (
    <KitCommandMenu
      open={open}
      onOpenChange={onOpenChange}
      query={query}
      onQueryChange={setQuery}
      sections={sections}
      onAsk={onAsk}
      description="Search cases, packs and pages"
      placeholder="Search cases, packs, SOPs"
    />
  )
}
