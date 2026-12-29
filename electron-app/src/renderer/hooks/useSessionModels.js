import { useCallback, useEffect, useState } from 'react'
import { getSessionModels } from '../api/models'
import { subscribeSessionModels } from '../conversations/presence'

const listeners = new Set()

// One chat's models and thinking, as GET /models/sessions/{id} says. Two tiles show
// parts of the same answer, and a new model can change what a level means, so what
// one of them saves reaches the other.
export function useSessionModels(sessionId, status) {
  const [mine, setMine] = useState(null)

  useEffect(() => {
    if (!sessionId || !status?.configured) return undefined
    let stale = false
    const load = () =>
      getSessionModels(sessionId)
        .then((next) => !stale && setMine(next))
        .catch(() => !stale && setMine(null))
    load()
    // Changed by the daemon: the user picked another model when this one failed.
    const unsubscribe = subscribeSessionModels((id) => id === sessionId && load())
    const heard = (next) => next.session_id === sessionId && setMine(next)
    listeners.add(heard)
    return () => {
      stale = true
      listeners.delete(heard)
      unsubscribe()
    }
  }, [sessionId, status])

  const publish = useCallback((next) => {
    for (const fn of listeners) fn(next)
  }, [])

  return [mine, publish]
}
