import React, { useState } from 'react'
import { ChatCircle, TerminalWindow, Trash, Waveform } from '@phosphor-icons/react'
import { deleteSession } from '../../api/client'
import { Row, Tile } from '../ui'
import { chatDetail, chatTitle } from './history'

const ICONS = { ui: ChatCircle, voice: Waveform, cli: TerminalWindow }

// Shell-quote: wrap in single quotes; escape embedded single quotes.
function shellQuote(s) {
  return `'` + String(s).replace(/'/g, `'\\''`) + `'`
}

function CopyResume({ session }) {
  const [copied, setCopied] = useState(false)
  const command =
    `uv run yuyutsava chat --verbose --workspace ${shellQuote(session.workspace)} ` +
    `--resume ${session.id}`
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard blocked — silently ignore */
    }
  }
  return (
    <Tile variant="quiet" size="s" onClick={copy} title={command}>
      {copied ? 'Copied' : 'Copy terminal command'}
    </Tile>
  )
}

// A chat on the timeline. Typed and voice chats open in the app; a terminal chat
// goes back to the terminal, so it offers the command instead.
export default function SessionRow({ session, onDeleted, onOpenSession }) {
  const [asking, setAsking] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [failed, setFailed] = useState(false)
  const Icon = ICONS[session.origin] || ChatCircle
  const opensHere = session.origin !== 'cli'

  const remove = async () => {
    setDeleting(true)
    setFailed(false)
    try {
      await deleteSession(session.id)
      onDeleted?.(session.id)
    } catch {
      setFailed(true)
      setDeleting(false)
    }
  }

  return (
    <div className="history-row" data-asking={asking}>
      <Row
        icon={<Icon aria-hidden />}
        title={chatTitle(session)}
        detail={chatDetail(session)}
        meta={session.when}
        onClick={opensHere ? () => onOpenSession?.(session) : undefined}
      />
      <div className="history-row__acts">
        {asking ? (
          <>
            <span>{failed ? 'It could not be deleted.' : 'Delete this chat for good?'}</span>
            <Tile variant="quiet" size="s" disabled={deleting} onClick={() => setAsking(false)}>
              Keep
            </Tile>
            <Tile variant="primary" size="s" disabled={deleting} onClick={remove}>
              Delete
            </Tile>
          </>
        ) : (
          <>
            {session.origin !== 'ui' && <CopyResume session={session} />}
            <Tile
              variant="quiet"
              size="s"
              square
              aria-label="Delete this chat"
              onClick={() => setAsking(true)}
            >
              <Trash aria-hidden />
            </Tile>
          </>
        )}
      </div>
    </div>
  )
}
