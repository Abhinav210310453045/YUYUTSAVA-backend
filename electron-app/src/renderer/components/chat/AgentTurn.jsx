import React from 'react'
import { Pause, Play } from '@phosphor-icons/react'
import { Tile } from '../ui'
import ActivityGroup from './ActivityGroup'
import Markdown from './Markdown'
import MessageActions from './MessageActions'
import MessageArtifacts from './MessageArtifacts'
import MessageImages from './MessageImages'

// A spoken reply carries in-session audio (live turn) or a saved url (resumed chat).
const hasAudio = (m) => (m.audioChunks && m.audioChunks.length > 0) || !!m.audioUrl

// One answer: what the agent did, folded, then what it said. No box around it: the
// words are the point.
export default function AgentTurn({
  turn,
  live,
  userText,
  sessionId,
  feedback,
  onRegenerate,
  onFeedback,
  playingId,
  paused,
  onReplay,
  onTogglePause,
}) {
  const showWorking = live && !turn.rows.some(({ message }) => message.text)
  return (
    <div className="turn">
      <ActivityGroup steps={turn.steps} live={showWorking} />
      {turn.rows.map(({ message: m }) => {
        const playing = playingId === m.id
        return (
          <div className="turn__text" key={m.id}>
            {/* Plays, or resumes a paused clip; pausing keeps the position, unlike
                the turn's Stop. */}
            {hasAudio(m) && (
              <Tile
                className="message-play"
                variant="quiet"
                size="s"
                square
                aria-label={playing && !paused ? 'Pause the reply' : 'Play the reply'}
                onClick={() => (playing ? onTogglePause() : onReplay(m))}
              >
                {playing && !paused ? <Pause aria-hidden /> : <Play aria-hidden />}
              </Tile>
            )}
            <Markdown>{m.text}</Markdown>
            <MessageImages images={m.images} />
            <MessageArtifacts artifacts={m.artifacts} />
          </div>
        )
      })}
      {!live && turn.reply && (
        <div className="turn__actions" data-rated={!!feedback}>
          <MessageActions
            message={{ ...turn.reply, feedback }}
            userText={userText}
            sessionId={sessionId}
            onRegenerate={onRegenerate}
            onFeedback={onFeedback}
          />
        </div>
      )}
    </div>
  )
}
