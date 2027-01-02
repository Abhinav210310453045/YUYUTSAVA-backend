import React, { forwardRef, useEffect, useRef } from 'react'
import { ArrowUp, Microphone, Stop, X } from '@phosphor-icons/react'
import { Tile } from '../ui'
import ModelTile from '../models/ModelTile'
import ThinkTile from '../models/ThinkTile'
import AttachMenu from './AttachMenu'
import AttachmentTiles from './AttachmentTiles'
import ContextTile from './ContextTile'

const MAX_HEIGHT = 180

// The chat box. A forwardRef so the glide can name this element: it stays the same
// one from the home to the thread, or it would lose focus on the way.
const ChatComposer = forwardRef(function ChatComposer(
  {
    draft,
    setDraft,
    onKeyDown,
    onSubmit,
    busy,
    placeholder,
    queued,
    sendNow,
    discardQueued,
    showVoice,
    listening,
    speaking,
    startVoice,
    stopVoice,
    interrupt,
    sessionId = null,
    usage = null,
    taskChip = null,
    popup = null,
    tile = null,
    // The files on this message, from useAttachments.
    files,
  },
  ref,
) {
  const input = useRef(null)

  useEffect(() => {
    const el = input.current
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`
  }, [draft])

  const empty = !draft.trim() && !files.tiles.length
  const stopping = busy && empty
  const submit = (e) => {
    e.preventDefault()
    if (stopping) interrupt()
    else onSubmit()
  }
  // A command that opens one of these tiles says which, and bumps a count to say when.
  const signalFor = (name) => (tile?.name === name ? tile.nonce : 0)

  return (
    <div className="composer-wrap chat__column">
      {/* A message typed mid-turn goes to the agent at its next step, and stays here
          until it was read. It is not dropped and does not kill the running tool
          call; stopping that is offered. */}
      {queued && (
        <div className="composer__queued">
          <span>It reads this at its next step: “{queued.text || queued.files[0]?.name}”</span>
          <Tile size="s" onClick={() => sendNow()} title="Stop what it is doing and send now">
            Send now
          </Tile>
          <Tile
            variant="quiet"
            size="s"
            square
            onClick={discardQueued}
            aria-label="Discard this message"
          >
            <X aria-hidden />
          </Tile>
        </div>
      )}
      {popup}
      <form className="composer" ref={ref} onSubmit={submit}>
        <AttachmentTiles tiles={files.tiles} onRemove={files.remove} />
        <textarea
          ref={input}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          onPaste={files.onPaste}
          rows={2}
          aria-label="Message"
          placeholder={busy ? 'Add to this. It sends when the agent is done.' : placeholder}
        />
        <div className="composer__controls">
          <AttachMenu onPick={files.add} />
          {taskChip}
          <span className="composer__gap" />
          <ContextTile usage={usage} openSignal={signalFor('context')} />
          <ThinkTile sessionId={sessionId} openSignal={signalFor('think')} />
          <ModelTile sessionId={sessionId} openSignal={signalFor('model')} />
          {showVoice && (
            <Tile
              size="s"
              square
              variant={listening ? 'primary' : 'tile'}
              aria-label={listening ? 'Stop talking' : 'Talk'}
              aria-pressed={!!listening}
              onClick={() => (listening ? stopVoice() : startVoice())}
            >
              <Microphone aria-hidden />
            </Tile>
          )}
          <Tile
            type="submit"
            variant="primary"
            size="s"
            square
            disabled={files.blocked || (!busy && empty)}
            aria-label={stopping ? 'Stop' : 'Send'}
          >
            {stopping ? <Stop weight="fill" aria-hidden /> : <ArrowUp aria-hidden />}
          </Tile>
        </div>
        {(listening || speaking) && (
          <div className="composer__status">
            {speaking ? 'Speaking the reply' : 'Listening. Speak, then pause.'}
          </div>
        )}
      </form>
    </div>
  )
})

export default ChatComposer
