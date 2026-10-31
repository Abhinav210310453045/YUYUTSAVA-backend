import { useEffect, useState } from 'react'
import { getStarters } from '../../api/client'

// How long the daemon gets to write fresh ones before asking once more.
const ASK_AGAIN_MS = 6000

export function useStarters(enabled) {
  const [starters, setStarters] = useState(null)

  useEffect(() => {
    if (!enabled) return undefined
    let stale = false
    let again = null
    const load = (mayRetry) =>
      getStarters()
        .then((next) => {
          if (stale) return
          setStarters(next)
          if (next.refreshing && mayRetry) again = setTimeout(() => load(false), ASK_AGAIN_MS)
        })
        .catch(() => {})
    load(true)
    return () => {
      stale = true
      clearTimeout(again)
    }
  }, [enabled])

  return starters
}
