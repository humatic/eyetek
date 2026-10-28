// The server's status, kept current by the event stream: one connection for
// the whole app, receiving status changes and job progress. Static data
// (metadata, server info) is fetched once.

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"

import { api, type EngineStatus, type Info, type JobInfo, type Meta } from "@/api/client"
import { useEvents } from "@/api/events"

import { notePipeline } from "./handover"

interface ServerState {
  connected: boolean // the event stream is up
  status: EngineStatus | null
  jobs: Record<string, JobInfo> // recent jobs by id (running and finished)
  meta: Meta | null
  info: Info | null
  refresh: () => Promise<void>
}

const ServerContext = createContext<ServerState | null>(null)

export function ServerProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false)
  const [status, setStatus] = useState<EngineStatus | null>(null)
  const [jobs, setJobs] = useState<Record<string, JobInfo>>({})
  const [meta, setMeta] = useState<Meta | null>(null)
  const [info, setInfo] = useState<Info | null>(null)

  const refresh = useCallback(async () => {
    const status = await api.status()
    notePipeline(status.pipeline)
    setStatus(status)
  }, [])

  useEvents(
    ["status", "job"],
    (event) => {
      if (event.type === "status") {
        notePipeline(event.status.pipeline)
        setStatus(event.status)
      } else if (event.type === "job") setJobs((jobs) => ({ ...jobs, [event.job.id]: event.job }))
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

  return (
    <ServerContext.Provider value={{ connected, status, jobs, meta, info, refresh }}>
      {children}
    </ServerContext.Provider>
  )
}

export function useServer() {
  const state = useContext(ServerContext)
  if (!state) throw new Error("useServer outside ServerProvider")
  return state
}
