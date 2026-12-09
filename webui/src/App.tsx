import { BrowserRouter, Route, Routes, useLocation } from "react-router"

import { AppShell } from "@/components/AppShell"
import { PageHeader } from "@/components/common"
import { CameraPage } from "@/pages/Camera"
import { ChessboardPage } from "@/pages/Chessboard"
import { GestureCalibratePage } from "@/pages/GestureCalibrate"
import { GesturesPage } from "@/pages/Gestures"
import { GestureTestPage } from "@/pages/GestureTest"
import { MonitorPage } from "@/pages/Monitor"
import { MousePage } from "@/pages/Mouse"
import { OverviewPage } from "@/pages/Overview"
import { ScreenSizePage } from "@/pages/ScreenSize"
import { SystemPage } from "@/pages/System"
import { TargetRecordPage } from "@/pages/TargetRecord"
import { TrackingPage } from "@/pages/Tracking"
import { TrackingCalibratePage } from "@/pages/TrackingCalibrate"
import { TrackingTestPage } from "@/pages/TrackingTest"

function NotFound() {
  const { pathname } = useLocation()
  return <PageHeader title="Page not found" description={`There's nothing at ${pathname}.`} />
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Full-window stages, outside the page frame */}
        <Route path="/tracking/test" element={<TrackingTestPage />} />
        <Route path="/chessboard" element={<ChessboardPage />} />
        <Route
          path="*"
          element={
            <AppShell>
              <Routes>
                <Route path="/" element={<OverviewPage />} />
                <Route path="/tracking" element={<TrackingPage />} />
                <Route path="/tracking/calibrate" element={<TrackingCalibratePage />} />
                <Route path="/tracking/record" element={<TargetRecordPage />} />
                <Route path="/tracking/screen" element={<ScreenSizePage />} />
                <Route path="/gestures" element={<GesturesPage />} />
                <Route path="/gestures/calibrate/:name" element={<GestureCalibratePage />} />
                <Route path="/gestures/test" element={<GestureTestPage />} />
                <Route path="/mouse" element={<MousePage />} />
                <Route path="/monitor" element={<MonitorPage />} />
                <Route path="/cameras/:uid" element={<CameraPage />} />
                <Route path="/system" element={<SystemPage />} />
                <Route path="*" element={<NotFound />} />
              </Routes>
            </AppShell>
          }
        />
      </Routes>
    </BrowserRouter>
  )
}
