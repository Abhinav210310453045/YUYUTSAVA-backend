import React, { useCallback, useEffect, useState } from 'react'
import { fmtCost, fmtPct, fmtTokens } from './ContextAside'
import { Popover, Tile } from '../ui'

const PLAIN = {
  system: 'Instructions',
  tools: 'Tools',
  memory: 'Memory',
  skills: 'Skills',
  messages: 'This conversation',
}
// Four steps of the two colours, so the parts of the bar can be told apart.
const SHADES = ['var(--ink)', 'var(--text-2)', 'var(--text-3)', 'var(--surface-3)']
const shade = (i) => SHADES[Math.min(i, SHADES.length - 1)]

// How full this chat is, in the box it belongs to. The figures are estimates until
// a call has run, and an unpriced model says so rather than reading as free.
export default function ContextTile({ usage, openSignal = 0 }) {
  const [open, setOpen] = useState(false)
  const close = useCallback(() => setOpen(false), [])
  useEffect(() => {
    if (openSignal) setOpen(true)
  }, [openSignal])
  const fraction = usage?.used_fraction || 0
  const total = usage?.max_input_tokens || 1
  const segments = usage?.segments || []
  const priced = usage?.call?.priced
  return (
    <span className="ui-anchor">
      <Tile
        variant="quiet"
        size="s"
        aria-label="How much this chat can still hold"
        onClick={() => setOpen((o) => !o)}
      >
        <span className="ctx-meter">
          <i style={{ width: `${Math.min(100, fraction * 100)}%` }} />
        </span>
        <span className="num">Context {fmtPct(fraction)}</span>
      </Tile>
      <Popover open={open} onClose={close} align="right">
        <div style={{ minWidth: 300 }}>
          <h3>How much this chat can still hold</h3>
          {usage ? (
            <>
              <div className="ui-pop__hint">
                {usage.window_measured ? '' : '≈ '}
                {fmtTokens(usage.used_tokens)} of {fmtTokens(usage.max_input_tokens)} used. Long
                chats are tidied up automatically.
              </div>
              <div className="ctx-bar" aria-hidden>
                {segments.map((s, i) => (
                  <i
                    key={s.key}
                    style={{ width: `${(s.tokens / total) * 100}%`, background: shade(i) }}
                  />
                ))}
              </div>
              {segments.map((s, i) => (
                <div className="ctx-row" key={s.key}>
                  <span>
                    <i className="ctx-swatch" style={{ background: shade(i) }} />
                    {PLAIN[s.key] || s.label}
                  </span>
                  <b>≈ {fmtTokens(s.tokens)}</b>
                </div>
              ))}
              <hr />
              {usage.session?.thinking_tokens > 0 && (
                <div className="ctx-row">
                  <span>Spent thinking</span>
                  <b>{fmtTokens(usage.session.thinking_tokens)}</b>
                </div>
              )}
              <div className="ctx-row">
                <span>This chat so far</span>
                <b>
                  {priced ? `≈ ${fmtCost(usage.session?.est_cost_usd, true)}` : 'Not priced yet'}
                </b>
              </div>
            </>
          ) : (
            <div className="ui-pop__hint">Nothing used yet. It fills up as you chat.</div>
          )}
        </div>
      </Popover>
    </span>
  )
}
