import React from 'react'
import { Tile } from '../ui'

// Small pieces the models screens share (setup wizard, Settings → Models, the
// composer's model tile), drawn from the theme's variables so every pair fits.

export function Button({ children, onClick, disabled, primary, title, small }) {
  return (
    <Tile
      variant={primary ? 'primary' : 'tile'}
      size={small ? 's' : 'm'}
      onClick={onClick}
      disabled={disabled}
      title={title}
    >
      {children}
    </Tile>
  )
}

export function TextInput({ value, onChange, placeholder, secret, autoFocus, style }) {
  return (
    <input
      type={secret ? 'password' : 'text'}
      value={value}
      autoFocus={autoFocus}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      spellCheck={false}
      className="ui-input"
      style={{ width: '100%', ...style }}
    />
  )
}

export function Labelled({ label, hint, children }) {
  return (
    <label style={{ display: 'block', marginBottom: 12 }}>
      <div style={{ fontWeight: 550, marginBottom: 5 }}>
        {label}
        {hint && <span style={{ color: 'var(--text-3)', marginLeft: 6 }}>{hint}</span>}
      </div>
      {children}
    </label>
  )
}

// One cell, as the CLI draws them: ready, needs a quota or access, not served here, unknown.
const MARKS = {
  available: ['✓', 'var(--text-1)', 'ready'],
  needs_quota: ['⊘', 'var(--text-2)', 'needs a quota increase'],
  needs_access: ['⊘', 'var(--text-2)', 'needs access'],
  not_in_region: ['⌖', 'var(--text-2)', 'not served in this region'],
  unknown: ['?', 'var(--text-3)', 'unknown'],
}

export function Availability({ value }) {
  const [mark, colour, label] = MARKS[value] || MARKS.unknown
  return (
    <span title={label} style={{ color: colour, width: 14, display: 'inline-block' }}>
      {mark}
    </span>
  )
}

// "45 models found, 2 ready for your account" — a provider's login check, in words.
export function found(models = []) {
  const ready = models.filter((m) => m.availability === 'available').length
  return `${models.length} model${models.length === 1 ? '' : 's'} found, ${ready} ready for your account`
}

// 1048576 → "1M context", 131072 → "128k context".
export function contextWindow(tokens) {
  if (!tokens) return ''
  const unit = tokens % 1024 === 0 ? 1024 : 1000
  if (tokens >= unit * unit) return `${Math.floor(tokens / (unit * unit))}M context`
  return `${Math.floor(tokens / unit)}k context`
}

export function Panel({ children, style }) {
  return (
    <div
      style={{
        borderRadius: 11,
        background: 'var(--surface-1)',
        padding: '12px 14px',
        marginBottom: 10,
        ...style,
      }}
    >
      {children}
    </div>
  )
}

export function Problem({ children }) {
  return (
    <div style={{ color: 'var(--danger)', fontWeight: 600, whiteSpace: 'pre-wrap' }}>
      {children}
    </div>
  )
}

export function Muted({ children, style }) {
  return <div style={{ color: 'var(--text-3)', ...style }}>{children}</div>
}
