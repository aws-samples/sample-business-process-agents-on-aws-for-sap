// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useLocation } from "react-router"
import { AppHeader as KitAppHeader, type Crumb } from "@sap-kit/app/shell/AppHeader"
import { skipToken, useQuery } from "@tanstack/react-query"
import { useRegistry } from "@/hooks/useRegistry"
import { humanise } from "@/lib/registry"
import { documentLabel } from "@/lib/caseViews"
import type { WorkItem } from "@/types/cases"

/** Where you are, from the path: one label at the top level, a trail from level two. */
export function useCrumbs(): Crumb[] {
  const { pathname } = useLocation()
  const registry = useRegistry()
  const [first, second, third, fourth] = pathname.split("/").filter(Boolean)
  // The case page's own query, read from the cache: the crumb names the document, as the
  // page title does, once the case has loaded.
  const caseId = first === "cases" && second ? decodeURIComponent(second) : ""
  const opened = useQuery<WorkItem>({ queryKey: ["case", caseId], queryFn: skipToken })
  switch (first) {
    case "cases":
      if (!second) return [{ label: "Cases" }]
      return [
        { label: "Cases", to: "/cases" },
        { label: opened.data ? documentLabel(opened.data).number : "Case" },
      ]
    case "deployment":
      return [{ label: "Deployment settings" }]
    case "packs": {
      if (!second) return [{ label: "Packs" }]
      const id = decodeURIComponent(second)
      const pack = { label: registry.byId[id]?.display_name ?? id, to: `/packs/${second}` }
      if (!third) return [{ label: "Packs", to: "/packs" }, { label: pack.label }]
      const trail = [{ label: "Packs", to: "/packs" }, pack]
      if (third === "rehearse") return [...trail, { label: "Rehearse" }]
      const procedures = { label: "Procedures", to: `/packs/${second}?tab=procedures` }
      if (third === "instructions") return [...trail, procedures, { label: "General instructions" }]
      if (third === "procedures" && fourth)
        return [...trail, procedures, { label: humanise(decodeURIComponent(fourth)) }]
      return trail
    }
    default:
      return []
  }
}

/** The app kit's header, with this app's trail and its search. */
export function AppHeader({ onSearch }: { onSearch: () => void }) {
  return (
    <KitAppHeader
      crumbs={useCrumbs()}
      onSearch={onSearch}
      searchLabel="Search cases, packs, SOPs"
    />
  )
}
