import React from 'react'
import { Pause, Play } from '@phosphor-icons/react'
import { isBetweenSteps } from '../../conversations/turns'
import { Tile } from '../ui'
import Markdown from './Markdown'
import MessageActions from './MessageActions'
import MessageArtifacts from './MessageArtifacts'
import MessageImages from './MessageImages'
import ThinkingLine from './ThinkingLine'
import ToolRun from './ToolRun'
import Working from './Working'

// A spoken reply carries in-session audio (live turn) or a saved url (resumed chat).
const hasAudio = (m) => (m.audioChunks && m.audioChunks.length > 0) || !!m.audioUrl

function TurnText({ message: m, playing, paused, onReplay, onTogglePause }) {
  return (
    <div className="turn__text">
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
}

// One answer: what the agent said and did, in the order it happened. No box around
// it: the words are the point.
export default function AgentTurn({
  turn,
  live,
  // What the turn is waiting on, in words, when it is not the agent's work.
  waiting = '',
  onOpenTasks,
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
  return (
    <div className="turn">
      {turn.blocks.map((block) => {
        if (block.kind === 'run') {
          return (
            <ToolRun key={block.key} tools={block.tools} live={live} onOpenTasks={onOpenTasks} />
          )
        }
        if (block.kind === 'thinking') {
          return <ThinkingLine key={block.key} thought={block.thought} live={live && block.open} />
        }
        if (block.kind === 'note') {
          return (
            <p className="turn__note" key={block.key}>
              {block.text}
            </p>
          )
        }
        return (
          <TurnText
            key={block.key}
            message={block.message}
            playing={playingId === block.message.id}
            paused={paused}
            onReplay={onReplay}
            onTogglePause={onTogglePause}
          />
        )
      })}
      {live && waiting && <Working label={waiting} />}
      {live && !waiting && isBetweenSteps(turn) && <Working />}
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
