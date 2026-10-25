// Runs an async action with a pending flag; failures show as a toast.

import { useCallback, useState } from "react"
import { toast } from "sonner"

export function useAction() {
  const [pending, setPending] = useState(false)
  const run = useCallback(async <T,>(action: () => Promise<T>, failure = "That didn't work") => {
    setPending(true)
    try {
      return await action()
    } catch (e) {
      toast.error(failure, { description: (e as Error).message })
      return undefined
    } finally {
      setPending(false)
    }
  }, [])
  return { pending, run }
}
