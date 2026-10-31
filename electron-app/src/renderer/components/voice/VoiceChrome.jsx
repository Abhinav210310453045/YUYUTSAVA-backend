import React from 'react'
import { X } from '@phosphor-icons/react'
import { ContextMeter } from '../chat/ContextAside'
import NewSessionButton from '../common/NewSessionButton'
import { Tile } from '../ui'

// The voice screen's fixed chrome: its header, the two notices above the
// thread, and what an empty thread shows.

export function VoiceHeader({ usage, ctxOpen, onToggleContext, onNewSession }) {
  return (
    <div className="voice-head">
      <ContextMeter usage={usage} open={ctxOpen} onClick={onToggleContext} />
      <NewSessionButton onClick={onNewSession} />
    </div>
  )
}

// Voice mode is off — say so once, plainly, instead of letting the panel look
// broken when nothing reacts to the wake word. Not dismissible: it disappears
// the moment voice mode is turned back on.
export function VoiceModeNotice({ wakeOn, voiceModeOff }) {
  const words = voiceModeOff
    ? 'Voice is off, so nothing is listening and replies stay as text. You can still tap the mic.'
    : !wakeOn
      ? 'The wake word is off, so nothing is listening. You can still tap the mic.'
      : 'Spoken replies are off, so answers arrive as text.'
  return (
    <div className="voice-note">
      <span>{words} The Voice button at the top turns it back on.</span>
    </div>
  )
}

// Dismissible pointer to where the wake keywords live.
export function WakeWordNote({ onOpenSettings, onDismiss }) {
  return (
    <div className="voice-note">
      <span>
        You can change your wake words in{' '}
        <button type="button" className="voice-link" onClick={onOpenSettings}>
          Settings
        </button>
        .
      </span>
      <Tile variant="quiet" size="s" square aria-label="Dismiss" onClick={onDismiss}>
        <X aria-hidden />
      </Tile>
    </div>
  )
}

export function EmptyVoiceThread() {
  return (
    <div className="voice-empty">
      <h1>Say something</h1>
      <p>Tap the mic, or say the wake word when voice is on.</p>
    </div>
  )
}
