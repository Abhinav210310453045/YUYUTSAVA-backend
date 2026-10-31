import React from 'react'
import { useNotifications } from '../../hooks/useNotifications.jsx'
import { Tile } from '../ui'
import './toast.css'

// Stacked in-window toasts — shown when the window is focused so we don't
// send a redundant OS banner. Stays subtle: brief, never modal.
export default function InWindowToast() {
  const { toasts, dismissToast } = useNotifications() || { toasts: [] }
  if (!toasts || toasts.length === 0) return null

  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div
          key={t.id}
          className="toast"
          data-actionable={!!t.action}
          onClick={() => {
            if (!t.action) dismissToast(t.id)
          }}
        >
          <b>{t.title}</b>
          {t.body && <p>{t.body}</p>}
          {/* Action row. A pointer, never the decision itself: an ask is only
              ever answered on the view that owns it, in the Inbox, or in the
              overlay — approving one session's action from a toast floating
              over a different session is exactly what this design forbids. */}
          {t.action && (
            <div className="toast__acts">
              <Tile variant="quiet" size="s" onClick={() => dismissToast(t.id)}>
                Later
              </Tile>
              <Tile
                size="s"
                onClick={() => {
                  t.action.run?.()
                  dismissToast(t.id)
                }}
              >
                {t.action.label || 'Open'}
              </Tile>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
