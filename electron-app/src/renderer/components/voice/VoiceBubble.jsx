import React from 'react'
import { Pause, Play } from '@phosphor-icons/react'
import Markdown from '../chat/Markdown'
import MessageFiles from '../chat/MessageFiles'
import MessageImages from '../chat/MessageImages'
import NoticeRow from '../chat/NoticeRow'
import { Tile } from '../ui'

// One turn on the voice screen, with its replay toggle.
export default function VoiceBubble({ m, playing, onReplay, noticeActions, onNoticeAction }) {
  // A notice is the system speaking, not the agent — the same row the chat
  // shows, not an agent bubble.
  if (m.role === 'notice') {
    return <NoticeRow m={m} actions={noticeActions} onAction={onNoticeAction} />
  }
  const isUser = m.role === 'user'
  // In-session turns carry raw PCM chunks; resumed turns carry a persisted
  // audio_url (Phase 6b) — both are replayable.
  const hasAudio = !isUser && ((m.audioChunks && m.audioChunks.length > 0) || !!m.audioUrl)
  return (
    <div className="voice-turn" data-user={isUser} data-error={!!m.error}>
      <div>
        <MessageFiles files={m.files} />
        {hasAudio && (
          <span className="voice-turn__replay">
            <Tile
              variant="quiet"
              size="s"
              square
              aria-label={playing ? 'Stop' : 'Play this reply'}
              onClick={() => onReplay(m)}
            >
              {playing ? <Pause aria-hidden weight="fill" /> : <Play aria-hidden weight="fill" />}
            </Tile>
          </span>
        )}
        {isUser ? (
          <span style={{ whiteSpace: 'pre-wrap' }}>{m.text}</span>
        ) : (
          <Markdown>{m.text}</Markdown>
        )}
        {m.streaming ? <i className="voice-caret" aria-hidden /> : null}
        <MessageImages images={m.images} />
      </div>
    </div>
  )
}
