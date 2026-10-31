import React, { useState } from 'react'
import { ArrowClockwise, Check, Copy, ThumbsDown, ThumbsUp } from '@phosphor-icons/react'
import { submitFeedback } from '../../api/client'
import { Tile } from '../ui'

// Under a reply: Copy, Try again, and a thumbs up or down. The reactions save the
// (user, assistant) pair to the feedback table for a future feedback agent.
//
// props:
//   message      — the reply ({ id, text, feedback? })
//   userText     — the preceding user turn's text (snapshotted with feedback)
//   sessionId    — hello.session_id (null → feedback disabled, e.g. brand-new)
//   onRegenerate — () => void  (re-send the preceding user text)
//   onFeedback   — (rating) => void  (persist selection on the message)
export default function MessageActions({ message, userText, sessionId, onRegenerate, onFeedback }) {
  const [copied, setCopied] = useState(false)
  const [note, setNote] = useState('')
  const [showNote, setShowNote] = useState(false)
  const rated = message.feedback

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.text || '')
      setCopied(true)
      setTimeout(() => setCopied(false), 1400)
    } catch {
      /* ignore */
    }
  }

  const react = async (rating, extraNote = null) => {
    onFeedback?.(rating) // optimistic UI
    if (!sessionId) return
    try {
      await submitFeedback({
        session_id: sessionId,
        message_ref: message.id,
        rating,
        user_text: userText || '',
        assistant_text: message.text || '',
        note: extraNote,
      })
    } catch {
      /* non-fatal — the reaction still shows locally */
    }
  }

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 2 }}>
        <Tile variant="quiet" size="s" square aria-label="Copy the reply" onClick={copy}>
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
        </Tile>
        {onRegenerate && (
          <Tile variant="quiet" size="s" square aria-label="Try again" onClick={onRegenerate}>
            <ArrowClockwise aria-hidden />
          </Tile>
        )}
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label="Good reply"
          aria-pressed={rated === 'up'}
          onClick={() => react('up')}
        >
          <ThumbsUp weight={rated === 'up' ? 'fill' : 'bold'} aria-hidden />
        </Tile>
        <Tile
          variant="quiet"
          size="s"
          square
          aria-label="Bad reply"
          aria-pressed={rated === 'down'}
          onClick={() => {
            react('down')
            setShowNote((v) => !v)
          }}
        >
          <ThumbsDown weight={rated === 'down' ? 'fill' : 'bold'} aria-hidden />
        </Tile>
      </div>
      {showNote && rated === 'down' && (
        <input
          className="ui-input"
          style={{ width: '100%', marginTop: 6 }}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && note.trim()) {
              react('down', note.trim())
              setShowNote(false)
            }
          }}
          aria-label="What was wrong with this reply"
          placeholder="What was wrong? Press Enter to save."
        />
      )}
    </div>
  )
}
