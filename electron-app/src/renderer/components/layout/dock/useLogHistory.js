import { useEffect, useMemo, useState } from 'react'
import { getRecentLogs } from '../../../api/client'

// The stream only carries what is logged from now on, so a panel opened an hour
// in would start empty. This fills in what came before it, once.
export function useLogHistory(live, enabled) {
  const [earlier, setEarlier] = useState(null)

  useEffect(() => {
    if (!enabled || earlier) return
    getRecentLogs()
      .then(({ lines }) =>
        setEarlier(
          lines.map((l) => ({
            kind: 'app_log',
            text: l.message,
            ts: l.ts,
            level: l.level,
            logger: l.logger,
          })),
        ),
      )
      .catch(() => setEarlier([]))
  }, [enabled, earlier])

  return useMemo(() => {
    if (!earlier?.length) return live
    const firstLive = live.find((l) => l.kind === 'app_log')?.ts ?? Infinity
    return [...earlier.filter((l) => l.ts < firstLive), ...live]
  }, [earlier, live])
}
