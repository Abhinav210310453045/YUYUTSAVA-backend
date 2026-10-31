import React from 'react'

// Shared bits for the TODO board (TodosPanel + TodoCardView).

// One accent per card status — the four values of the exchange CardStatus.
// Same shape as SessionRow's ORIGIN_ACCENT (left bar + tinted border + soft
// glow) so board cards read like the rest of the app's card surfaces.
export const STATUS_ACCENT = {
  inbox: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.34)',
    glow: 'rgba(var(--ink-rgb), 0.12)',
    hover: 'rgba(var(--ink-rgb), 0.32)',
  },
  active: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.30)',
    glow: 'rgba(var(--ink-rgb), 0.10)',
    hover: 'rgba(var(--ink-rgb), 0.28)',
  },
  done: {
    bar: 'var(--danger)',
    border: 'rgba(var(--danger-rgb), 0.30)',
    glow: 'rgba(var(--danger-rgb), 0.10)',
    hover: 'rgba(var(--danger-rgb), 0.28)',
  },
  archived: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.30)',
    glow: 'rgba(var(--ink-rgb), 0.10)',
    hover: 'rgba(var(--ink-rgb), 0.28)',
  },
}

// Think-flow phases in lane order (the exchange ObjectivePhase vocabulary):
// mainline first, off-ramps after. One accent per phase, same shape as
// STATUS_ACCENT so objective chips read like the rest of the board.
export const PHASES = ['thinking', 'planning', 'doing', 'completed', 'blocked', 'abandoned']

export const PHASE_ACCENT = {
  thinking: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.34)',
    glow: 'rgba(var(--ink-rgb), 0.12)',
    hover: 'rgba(var(--ink-rgb), 0.32)',
  },
  planning: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.34)',
    glow: 'rgba(var(--ink-rgb), 0.12)',
    hover: 'rgba(var(--ink-rgb), 0.32)',
  },
  doing: {
    bar: 'var(--danger)',
    border: 'rgba(var(--danger-rgb), 0.34)',
    glow: 'rgba(var(--danger-rgb), 0.12)',
    hover: 'rgba(var(--danger-rgb), 0.32)',
  },
  completed: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.30)',
    glow: 'rgba(var(--ink-rgb), 0.10)',
    hover: 'rgba(var(--ink-rgb), 0.28)',
  },
  blocked: {
    bar: 'var(--danger)',
    border: 'rgba(var(--danger-rgb), 0.34)',
    glow: 'rgba(var(--danger-rgb), 0.12)',
    hover: 'rgba(var(--danger-rgb), 0.32)',
  },
  abandoned: {
    bar: 'var(--ink)',
    border: 'rgba(var(--ink-rgb), 0.30)',
    glow: 'rgba(var(--ink-rgb), 0.10)',
    hover: 'rgba(var(--ink-rgb), 0.28)',
  },
}

export function humanAge(unixSec) {
  const d = Math.max(0, Date.now() / 1000 - unixSec)
  if (d < 60) return `${Math.floor(d)}s ago`
  if (d < 3600) return `${Math.floor(d / 60)}m ago`
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`
  return `${Math.floor(d / 86400)}d ago`
}

export function TagChips({ tags }) {
  if (!tags || tags.length === 0) return null
  return (
    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
      {tags.map((t) => (
        <span
          key={t}
          style={{
            fontFamily: 'var(--font-mono)',
            fontSize: 11,
            padding: '1px 6px',
            borderRadius: 8,
            background: 'rgba(var(--ink-rgb), 0.12)',
            color: 'var(--ink)',
            border: '1px solid rgba(var(--ink-rgb), 0.25)',
          }}
        >
          {t}
        </span>
      ))}
    </div>
  )
}

// 12px pin glyph for pinned cards.
export function PinIcon({ color = 'var(--danger)' }) {
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="12" y1="17" x2="12" y2="22" />
      <path d="M5 17h14l-2-6V5a2 2 0 0 0-2-2H9a2 2 0 0 0-2 2v6l-2 6z" />
    </svg>
  )
}
