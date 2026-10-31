import React from 'react'
import NewSessionButton from '../common/NewSessionButton'

// The title bar of a chat that isn't the main one, like a TODO's tinker.
export default function ChatHeader({
  connected,
  title,
  headerActions,
  showNewSession,
  onNewSession,
}) {
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        padding: '10px 16px',
        borderBottom: '1px solid var(--line)',
      }}
    >
      <span
        aria-label={connected ? 'Connected' : 'Reconnecting'}
        style={{
          width: 8,
          height: 8,
          borderRadius: '50%',
          background: connected ? 'var(--ink)' : 'var(--line-strong)',
        }}
      />
      <span style={{ fontWeight: 700 }}>{title}</span>
      {(headerActions || showNewSession) && (
        <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          {headerActions}
          {showNewSession && <NewSessionButton onClick={onNewSession} />}
        </span>
      )}
    </div>
  )
}
