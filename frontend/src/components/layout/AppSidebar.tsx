// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import {
  ChartLine,
  Inbox,
  LayoutGrid,
  Lightbulb,
  Package,
  Server,
  Waypoints,
} from "lucide-react"
import { SidebarMenu, SidebarMenuItem } from "@sap-kit/app/ui/sidebar"
import { AppSidebar as KitAppSidebar, type NavGroup } from "@sap-kit/app/shell/AppSidebar"
import { useBrand } from "@/hooks/useBrand"
import { useLessonsEnabled } from "@/hooks/useLessonsEnabled"
import { useRegistry } from "@/hooks/useRegistry"
import { useIsAdmin } from "@/hooks/useIsAdmin"
import { useMonitoringLinks } from "@/hooks/useMonitoringLinks"
import { useStarredPacks } from "@/hooks/useStarredPacks"
import { useAgentPulse } from "@/hooks/useCaseCounts"
import { countOf } from "@/services/casesService"
import { CaseStatus } from "@/types/cases"
import { canEditPack, mayAuthor } from "@/lib/registry"
import { NavUser } from "./NavUser"
import { SandboxMarker } from "@/components/SandboxMarker"
import { useOwnApprovals } from "@/hooks/useOwnApprovals"

/**
 * The app's navigation (plan, Sidebar; decisions 17 and 19). Four groups: Cases,
 * Packs (all packs and the starred ones), Deployment, and Monitoring for admins.
 * Collapses to icons with ⌘B, the header's panel button or the rail on its edge; each
 * icon then has a tooltip with its name.
 */
export function AppSidebar() {
  const brand = useBrand()
  const admin = useIsAdmin()
  const registry = useRegistry()
  const lessons = useLessonsEnabled()
  const [starred] = useStarredPacks()
  const pulse = useAgentPulse()
  const monitoring = useMonitoringLinks(admin)

  // The Needs you view's count: cases waiting on a person in the packs the caller may
  // decide in. `counts` is per pack, so this is the same sum `views.needs_you` makes.
  const deciding = Object.fromEntries(
    Object.entries(pulse.counts ?? {}).filter(([id]) => registry.byId[id]?.access?.approve)
  )
  const waiting =
    countOf(deciding, CaseStatus.AwaitingHumanInput) +
    countOf(deciding, CaseStatus.ManualReviewRequired)
  // Less the cases waiting on a second approver after the caller's own approval, as the
  // Needs you view leaves them out.
  const own = useOwnApprovals({}, waiting > 0)
  const needsYou = Math.max(0, waiting - own.items.length)
  const sidebarPacks = starred.length
    ? registry.packs.filter(p => starred.includes(p.id))
    : registry.packs.filter(canEditPack)
  const processing = countOf(pulse.counts, CaseStatus.Processing)
  // Only what the agent is doing: the Needs you count is already on Cases.
  const agentLine = pulse.live
    ? processing
      ? `Agent working on ${processing} case${processing === 1 ? "" : "s"}`
      : pulse.label
    : pulse.tone === "attention" && !pulse.counts
      ? "Agent status unknown"
      : "Agent idle"
  const groups: NavGroup[] = [
    {
      items: [
        {
          label: "Cases",
          to: "/cases",
          icon: Inbox,
          tooltip: needsYou ? `Cases · ${needsYou} need you` : "Cases",
          badge:
            needsYou > 0
              ? { text: needsYou > 99 ? "99+" : String(needsYou), label: `${needsYou} need you` }
              : undefined,
        },
      ],
    },
    {
      label: "Packs",
      items: [
        { label: "All packs", to: "/packs", icon: LayoutGrid, exact: true },
        ...(lessons && registry.packs.some(mayAuthor)
          ? [{ label: "Lessons", to: "/lessons", icon: Lightbulb }]
          : []),
        ...sidebarPacks.map(p => ({
          label: p.display_name,
          to: `/packs/${encodeURIComponent(p.id)}`,
          icon: Package,
          extra: <SandboxMarker pack={p} />,
        })),
      ],
    },
    {
      label: "Deployment",
      items: [{ label: "Deployment settings", to: "/deployment", icon: Server }],
    },
    {
      label: "Monitoring",
      items: monitoring.map(link => ({
        label: link.label,
        href: link.href,
        icon: link.kind === "dashboard" ? ChartLine : Waypoints,
      })),
    },
  ]

  return (
    <KitAppSidebar
      brand={brand}
      home="/cases"
      groups={groups}
      footer={
        <>
          <SidebarMenu>
            <SidebarMenuItem>
              <div
                role="status"
                aria-label="Agent status"
                className="flex h-8 items-center gap-2 px-2 text-xs text-muted-foreground group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0"
              >
                <span
                  aria-hidden="true"
                  className={
                    pulse.live
                      ? "size-2 flex-none rounded-full bg-progress motion-safe:animate-pulse"
                      : "size-2 flex-none rounded-full bg-neutral"
                  }
                />
                <span className="truncate group-data-[collapsible=icon]:sr-only">{agentLine}</span>
              </div>
            </SidebarMenuItem>
          </SidebarMenu>
          <NavUser />
        </>
      }
    />
  )
}
