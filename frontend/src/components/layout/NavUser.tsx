// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useQueryClient } from "@tanstack/react-query"
import { FlaskConical } from "lucide-react"
import { NavUser as KitNavUser } from "@sap-kit/app/shell/NavUser"
import { DropdownMenuCheckboxItem } from "@sap-kit/app/ui/dropdown-menu"
import { useBrand } from "@/hooks/useBrand"
import { useMarkers } from "@/components/SandboxMarker"
import { getConfig } from "@/lib/config"
import { clearOperatorContext } from "@/lib/signOut"

/** The app kit's account menu, with this app's Sandbox markers switch. */
export function NavUser() {
  const brand = useBrand()
  const queryClient = useQueryClient()
  const [markers, setMarkers] = useMarkers()
  return (
    <KitNavUser
      brand={brand}
      settings={getConfig}
      onSessionEnd={() => clearOperatorContext(queryClient)}
      items={
        // Hiding the markers only ever makes a sandbox look like production (decision 22).
        <DropdownMenuCheckboxItem checked={markers} onCheckedChange={on => setMarkers(on)}>
          <FlaskConical />
          Sandbox markers
        </DropdownMenuCheckboxItem>
      }
    />
  )
}
