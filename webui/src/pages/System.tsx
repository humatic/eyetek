import { ExternalLink } from "lucide-react"

import { api } from "@/api/client"
import { PageHeader, SettingRow } from "@/components/common"
import { ProfilesCard, SharedBadge } from "@/components/Profiles"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0 sm:flex-row sm:justify-between sm:gap-8">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium sm:text-right">{children}</dd>
    </div>
  )
}

export function SystemPage() {
  const { info, status } = useServer()
  const { settings, update, saving } = useSettings()
  const { data: cameras } = useData(api.cameras, [])

  return (
    <>
      <PageHeader title="System" description="This Eyetek server, its profiles, and the machine it runs on." />

      <ProfilesCard />

      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
            Startup
            <SharedBadge />
          </CardTitle>
        </CardHeader>
        <CardContent>
          <SettingRow
            label="Start tracking with the server"
            htmlFor="autostart"
            description="Run tracking with these settings as soon as Eyetek starts."
          >
            <Switch
              id="autostart"
              checked={settings?.autostart ?? false}
              onCheckedChange={(autostart) => update({ autostart })}
              disabled={!settings || saving}
            />
          </SettingRow>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Server</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="divide-y">
            <Row label="Eyetek version">{info?.version ?? "—"}</Row>
            <Row label="API version">{info?.api_version ?? "—"}</Row>
            <Row label="Model device">{info?.device === "cuda" ? "GPU (CUDA)" : (info?.device ?? "—")}</Row>
            <Row label="Machine">{String(info?.platform.platform_name ?? "—")}</Row>
            <Row label="Network">{info?.public ? "Open to the network (token required)" : "This computer only"}</Row>
            <Row label="Event ports (ZMQ)">
              {status ? `${status.ports.event_pub} (internal), ${status.ports.public_events} (JSON)` : "—"}
            </Row>
          </dl>
          <Button variant="outline" asChild className="mt-6">
            <a href="/docs" target="_blank" rel="noreferrer">
              API documentation
              <ExternalLink aria-hidden />
            </a>
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Cameras</CardTitle>
        </CardHeader>
        <CardContent>
          {cameras?.length === 0 && <p className="text-muted-foreground">No cameras found.</p>}
          <dl className="divide-y">
            {cameras?.map((c) => (
              <Row key={c.camera_uid} label={c.name}>
                <span className="font-mono text-sm">
                  {c.backend_name} #{c.index} · {c.camera_uid}
                </span>
              </Row>
            ))}
          </dl>
        </CardContent>
      </Card>
    </>
  )
}
