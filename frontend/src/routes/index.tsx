// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0

import { Suspense, lazy } from "react"
import { Navigate, Routes, Route, useLocation } from "react-router"
import { useLessonsEnabled } from "@/hooks/useLessonsEnabled"
import { AppShell, PageFrame } from "./AppShell"

const CasesPage = lazy(() => import("./CasesPage"))
const CasePage = lazy(() => import("./CasePage"))
const PacksIndexPage = lazy(() => import("./PacksIndexPage"))
const PackPage = lazy(() => import("./PackPage"))
const ProcedurePage = lazy(() => import("./ProcedurePage"))
const RehearsePage = lazy(() => import("./RehearsePage"))
const DeploymentSettingsPage = lazy(() => import("./DeploymentSettingsPage"))
const LessonsPage = lazy(() => import("./LessonsPage"))

/** `/workspace?case=x`, printed in the docs, keeps working. */
function WorkspaceRedirect() {
  const { search } = useLocation()
  return <Navigate to={`/cases${search}`} replace />
}

/** A path under a pack this app does not have opens the pack. */
function PackRedirect() {
  const { pathname } = useLocation()
  const [, , packId] = pathname.split("/")
  return <Navigate to={`/packs/${packId}`} replace />
}

/** The Lessons page where the stack has lessons; held until the config says. */
function LessonsRoute() {
  const enabled = useLessonsEnabled()
  if (enabled === undefined) return <RouteFallback />
  return enabled ? <LessonsPage /> : <Navigate to="/cases" replace />
}

/** Routes (plan, Information architecture). */
export default function AppRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<Navigate to="/cases" replace />} />
          <Route path="/workspace" element={<WorkspaceRedirect />} />
          <Route element={<PageFrame />}>
            <Route path="/cases" element={<CasesPage />} />
            <Route path="/cases/:caseId" element={<CasePage />} />
            <Route path="/packs" element={<PacksIndexPage />} />
            <Route path="/packs/:packId" element={<PackPage />} />
            <Route path="/packs/:packId/procedures/:processType" element={<ProcedurePage />} />
            <Route path="/packs/:packId/instructions" element={<ProcedurePage instructions />} />
            <Route path="/packs/:packId/rehearse" element={<RehearsePage />} />
            <Route path="/packs/:packId/*" element={<PackRedirect />} />
            <Route path="/lessons" element={<LessonsRoute />} />
            <Route path="/deployment" element={<DeploymentSettingsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/cases" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}

function RouteFallback() {
  return (
    <div className="flex h-full items-center justify-center p-8" role="status" aria-live="polite">
      <span className="sr-only">Loading page</span>
    </div>
  )
}
