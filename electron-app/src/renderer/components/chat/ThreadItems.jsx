import React from 'react'
import { ArrowDown } from '@phosphor-icons/react'
import { Alert, Tile } from '../ui'
import MessageFiles from './MessageFiles'
import NoticeRow from './NoticeRow'

// The rows of a chat that aren't the agent's answer (see AgentTurn for those).
// Pure rendering: the conversation lives in conversations/.

export function ThreadRow({ m, noticeActions, onNoticeAction }) {
  if (m.role === 'notice') {
    return <NoticeRow m={m} actions={noticeActions} onAction={onNoticeAction} />
  }
  if (m.error) return <Alert title="That didn't work.">{m.text}</Alert>
  if (m.role === 'user') {
    return (
      <div className="msg-user-turn">
        <MessageFiles files={m.files} />
        {m.text && <div className="msg-user">{m.text}</div>}
      </div>
    )
  }
  return <div className="turn__text">{m.text}</div>
}

// The hint a chat with its own purpose shows before anything is said (a TODO's
// tinker, for one). The main chat has the home instead.
export function EmptyThread({ hint }) {
  return (
    <div style={{ padding: '40px 0', color: 'var(--text-3)', textAlign: 'center' }}>{hint}</div>
  )
}

export function JumpToLatest({ onClick }) {
  return (
    <Tile
      size="s"
      onClick={onClick}
      style={{ position: 'sticky', bottom: 4, alignSelf: 'center', zIndex: 3 }}
    >
      <ArrowDown aria-hidden />
      Latest
    </Tile>
  )
}
