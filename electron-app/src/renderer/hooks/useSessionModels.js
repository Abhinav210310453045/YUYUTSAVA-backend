import { useCallback, useEffect, useState } from 'react'
import { getSessionModels } from '../api/models'

const listeners = new Set()

// One chat's models and thinking, as GET /models/sessions/{id} says. Two tiles show
// parts of the same answer, and a new model can change what a level means, so what
// one of them saves reaches the other.
export function useSessionModels(sessionId, status) {
  const [mine, setMine] = useState(null)

  useEffect(() => {
    if (!sessionId || !status?.configured) return undefined
    let stale = false
    getSessionModels(sessionId)
      .then((next) => !stale && setMine(next))
      .catch(() => !stale && setMine(null))
    const heard = (next) => next.session_id === sessionId && setMine(next)
    listeners.add(heard)
    return () => {
      stale = true
      listeners.delete(heard)
    }
  }, [sessionId, status])

  const publish = useCallback((next) => {
    for (const fn of listeners) fn(next)
  }, [])

  return [mine, publish]
}
