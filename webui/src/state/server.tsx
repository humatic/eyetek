// The server's status and saved settings, kept current by the event stream:
// one connection for the whole app, receiving status changes, job progress
// and the settings in use (sent first on connecting, then whenever they
// change, e.g. when another profile becomes active). Static data (metadata,
// server info) is fetched once. The profiles are fetched again when the
// active one changes, and after changes made here.

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"

import {
  api,
  type EngineStatus,
  type Info,
  type JobInfo,
  type Meta,
  type ProfileInfo,
  type Settings,
} from "@/api/client"
import { useEvents } from "@/api/events"

import { notePipeline } from "./handover"

interface ServerState {
  connected: boolean // the event stream is up
  status: EngineStatus | null
  jobs: Record<string, JobInfo> // recent jobs by id (running and finished)
  settings: Settings | null // the saved settings in use (the machine's, with the active profile's)
  setSettings: (settings: Settings) => void // e.g. a PATCH's response, ahead of its event
  meta: Meta | null
  info: Info | null
  profiles: ProfileInfo[] | null // the Default one first
  refresh: () => Promise<void>
  reloadProfiles: () => void
}

const ServerContext = createContext<ServerState | null>(null)

export function ServerProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false)
  const [status, setStatus] = useState<EngineStatus | null>(null)
  const [jobs, setJobs] = useState<Record<string, JobInfo>>({})
  const [settings, setSettings] = useState<Settings | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [info, setInfo] = useState<Info | null>(null)
  const [profiles, setProfiles] = useState<ProfileInfo[] | null>(null)

  const refresh = useCallback(async () => {
    const status = await api.status()
    notePipeline(status.pipeline)
    setStatus(status)
  }, [])

  useEvents(
    ["status", "job", "settings"],
    (event) => {
      if (event.type === "status") {
        notePipeline(event.status.pipeline)
        setStatus(event.status)
      } else if (event.type === "job") setJobs((jobs) => ({ ...jobs, [event.job.id]: event.job }))
      else if (event.type === "settings") setSettings(event.settings)
    },
    setConnected,
  )

  // Metadata and info, again after each reconnect (the server may have been
  // restarted or upgraded)
  useEffect(() => {
    if (!connected) return
    api.meta().then(setMeta, () => {})
    api.info().then(setInfo, () => {})
  }, [connected])

  const reloadProfiles = useCallback(() => {
    api.profiles().then(setProfiles, () => {})
  }, [])
  const active = status?.profile
  useEffect(() => {
    if (connected) reloadProfiles()
  }, [connected, active?.id, active?.name, reloadProfiles])

  return (
    <ServerContext.Provider
      value={{
        connected,
        status,
        jobs,
        settings,
        setSettings,
        meta,
        info,
        profiles,
        refresh,
        reloadProfiles,
      }}
    >
      {children}
    </ServerContext.Provider>
  )
}

export function useServer() {
  const state = useContext(ServerContext)
  if (!state) throw new Error("useServer outside ServerProvider")
  return state
}
