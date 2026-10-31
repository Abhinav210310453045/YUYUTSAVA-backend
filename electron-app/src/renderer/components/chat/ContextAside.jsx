import React from 'react'
import { modelLabel } from '../../api/models'

// Live context + spend for one conversation, fed by the daemon's `usage`
// frames (see useConverse().usage). Two presentations of one snapshot:
//
//   <ContextMeter/>  one line for a screen header — always visible
//   <ContextAside/>  the full column — toggled, resizable
//
// The numbers come from the backend already formatted into segments, so this
// file never derives a figure the CLI panel does not also show; the two fronts
// read the same wire shape in the same order.
//
// Estimated vs measured stays visible. Segment sizes are estimates — a provider
// reports one total for a prompt, not a figure per region — and carry "≈". The
// TOTAL is not an estimate once a call has completed: it is anchored on the
// provider's reported input tokens, so it wears the mark only while growth
// since that call is still being estimated (`window_measured`). Showing
// "23.5k / 1.0M" a few rows above "in 27.6k", for the same prompt, is one
// number too many. An unpriced model reads "unpriced", never "$0.00" — "we have
// no price for this" is not "this was free".

const APPROX = '≈'

export function fmtTokens(n) {
  const v = Math.max(0, Math.round(Number(n) || 0))
  if (v < 1000) return String(v)
  if (v < 1_000_000) {
    const k = v / 1000
    return k >= 100 ? `${Math.round(k)}k` : `${k.toFixed(1)}k`
  }
  const m = v / 1_000_000
  return m >= 100 ? `${Math.round(m)}M` : `${m.toFixed(1)}M`
}

export function fmtCost(usd, priced) {
  if (!priced) return 'No price'
  const v = Number(usd) || 0
  return v < 1 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`
}

export function fmtPct(fraction) {
  const pct = Math.max(0, Math.min(1, Number(fraction) || 0)) * 100
  if (pct > 0 && pct < 1) return '<1%'
  return `${Math.round(pct)}%`
}

// Shared 4px meter, same idiom as the todo board's objective progress.
function Bar({ fraction, height = 4 }) {
  const pct = Math.max(0, Math.min(1, Number(fraction) || 0)) * 100
  return (
    <div
      style={{
        flex: 1,
        height,
        borderRadius: height / 2,
        background: 'rgba(var(--ink-rgb),0.06)',
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          // A real 7% must not round to an invisible sliver: the bar exists to
          // deny "nothing is used".
          width: `${pct > 0 ? Math.max(2, pct) : 0}%`,
          height: '100%',
          borderRadius: height / 2,
          background: 'var(--ink)',
          opacity: 0.85,
          transition: 'width 0.3s ease',
        }}
      />
    </div>
  )
}

function Row({ label, value, dim, approx }) {
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'baseline',
        justifyContent: 'space-between',
        gap: 8,
        fontSize: '0.8rem',
      }}
    >
      <span style={{ color: 'var(--text-3)' }}>{label}</span>
      <span
        style={{
          color: dim ? 'var(--text-3)' : 'var(--text-2)',
          whiteSpace: 'nowrap',
        }}
      >
        {approx ? APPROX : ''}
        {value}
      </span>
    </div>
  )
}

function SectionLabel({ children }) {
  return (
    <div
      style={{
        fontSize: '0.8rem',
        color: 'var(--text-3)',
        marginTop: 4,
        marginBottom: 2,
      }}
    >
      {children}
    </div>
  )
}

// One-line meter for a screen header. Renders nothing until there is something
// real to say — a header that reads "0%" before the first call is a lie that
// looks like data.
export function ContextMeter({ usage, onClick, open }) {
  if (!usage) return null
  const cacheShare = usage.call?.cache_read_tokens
    ? ` · ↺${fmtPct(usage.call.cache_hit_fraction)}`
    : ''
  return (
    <button
      onClick={onClick}
      title={open ? 'Hide context panel' : 'Show context panel'}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        background: open ? 'rgba(var(--ink-rgb), 0.12)' : 'transparent',
        border: `1px solid ${open ? 'rgba(var(--ink-rgb), 0.3)' : 'var(--line)'}`,
        borderRadius: 'var(--radius-btn)',
        padding: '3px 8px',
        cursor: 'pointer',
        fontSize: '0.8rem',
        color: 'var(--text-2)',
      }}
    >
      <span style={{ width: 34 }}>
        <Bar fraction={usage.used_fraction} height={3} />
      </span>
      <span>{fmtPct(usage.used_fraction)}</span>
      <span style={{ color: 'var(--text-3)' }}>
        in {fmtTokens(usage.call?.input_tokens)}
        {cacheShare}
      </span>
    </button>
  )
}

export default function ContextAside({ usage }) {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 6,
        padding: '14px 14px 20px',
        overflowY: 'auto',
        height: '100%',
        background: 'var(--amb-side)',
      }}
    >
      <div
        style={{
          fontSize: '0.8rem',
          color: 'var(--ink)',
        }}
      >
        Context
      </div>

      {!usage ? (
        <div style={{ fontSize: '0.8rem', color: 'var(--text-3)', lineHeight: 1.6 }}>
          Nothing yet. How much of the chat fits, and what it costs, shows up here once the agent
          runs.
        </div>
      ) : (
        <>
          <div
            style={{
              fontSize: '0.8rem',
              color: 'var(--text-2)',
              wordBreak: 'break-all',
            }}
          >
            {usage.model ? modelLabel(usage.model) : 'Model unknown'}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 2 }}>
            <Bar fraction={usage.used_fraction} />
            <span
              style={{
                fontSize: '0.8rem',
                color: 'var(--text-1)',
                whiteSpace: 'nowrap',
              }}
            >
              {fmtPct(usage.used_fraction)}
            </span>
          </div>
          <div
            style={{
              fontSize: '0.8rem',
              color: 'var(--text-3)',
            }}
          >
            {usage.window_measured ? '' : APPROX}
            {fmtTokens(usage.used_tokens)} / {fmtTokens(usage.max_input_tokens)}
          </div>
          {usage.compact_trigger_tokens > 0 &&
            usage.used_tokens >= usage.compact_trigger_tokens && (
              <div style={{ fontSize: '0.8rem', color: 'var(--danger)' }}>
                Older messages will be summarised soon.
              </div>
            )}

          <SectionLabel>Space used</SectionLabel>
          {(usage.segments || []).map((s) => (
            <Row key={s.key} label={s.label} value={fmtTokens(s.tokens)} approx />
          ))}
          <Row
            label="Free"
            value={fmtTokens(usage.free_tokens)}
            approx={!usage.window_measured}
            dim
          />

          <SectionLabel>Last call</SectionLabel>
          <Row label="Sent" value={fmtTokens(usage.call?.input_tokens)} />
          {usage.call?.cache_read_tokens > 0 && (
            <Row
              label="From cache"
              value={`${fmtTokens(usage.call.cache_read_tokens)} · ${fmtPct(usage.call.cache_hit_fraction)}`}
            />
          )}
          <Row label="Received" value={fmtTokens(usage.call?.output_tokens)} />
          <Row
            label="Cost"
            value={fmtCost(usage.call?.est_cost_usd, usage.call?.priced)}
            dim={!usage.call?.priced}
          />

          <SectionLabel>This chat</SectionLabel>
          <Row label="Calls" value={usage.session?.calls ?? 0} />
          <Row label="Sent" value={fmtTokens(usage.session?.input_tokens)} />
          <Row label="Received" value={fmtTokens(usage.session?.output_tokens)} />
          {usage.session?.cache_read_tokens > 0 && (
            <Row label="Cached" value={fmtTokens(usage.session.cache_read_tokens)} />
          )}
          <Row
            label="Cost"
            value={fmtCost(usage.session?.est_cost_usd, usage.call?.priced)}
            dim={!usage.call?.priced}
          />
          <Row label="Summarised" value={usage.session?.compactions ?? 0} />
          <Row label="Set aside" value={usage.session?.offloads ?? 0} />
          {usage.offloaded_digests > 0 && (
            <Row label="Summaries in use" value={usage.offloaded_digests} dim />
          )}

          <div
            style={{
              marginTop: 10,
              fontSize: '0.8rem',
              color: 'var(--text-3)',
              lineHeight: 1.6,
            }}
          >
            {usage.anchored
              ? `${APPROX} marks an estimate. The total is the provider's own figure for the ` +
                'last message, plus what has been added since.'
              : `${APPROX} marks an estimate. Last-call figures are the provider's own.`}
            {!usage.call?.priced && ' This model has no price yet, so its cost is unknown.'}
          </div>
        </>
      )}
    </div>
  )
}
