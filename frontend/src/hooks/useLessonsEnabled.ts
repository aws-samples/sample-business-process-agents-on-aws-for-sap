// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from "react"
import { getConfig } from "@/lib/config"

/**
 * Whether the stack has lessons (`features.lessons`, which mirrors `knowledge.lessons` and so
 * the lesson routes); undefined until the config is read, so a deep link to /lessons can wait
 * for the answer instead of being sent away. A config that cannot be read says no.
 */
export function useLessonsEnabled(): boolean | undefined {
  const [enabled, setEnabled] = useState<boolean | undefined>(undefined)
  useEffect(() => {
    let active = true
    getConfig()
      .then(c => active && setEnabled(c.features?.lessons === true))
      .catch(() => active && setEnabled(false))
    return () => {
      active = false
    }
  }, [])
  return enabled
}
