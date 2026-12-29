import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Microphone, X } from '@phosphor-icons/react'
import { useConverse } from '../../hooks/useConverse'
import { useRuntimeSettings } from '../../hooks/useRuntimeSettings'
import { audioPlayer } from '../../audio'
import ArtifactModal from '../artifacts/ArtifactModal'
import { subscribeAskShowing, isAskShowing } from '../asks/overlayState'
import ModelTroubleCard from '../asks/ModelTroubleCard'
import { Tile } from '../ui'
import './voice.css'

// The mini voice overlay rendered in its own frameless transparent window.
// It opens (hotkey / wake word), plays an open earcon, listens, shows a compact
// transcript + reply, and auto-dismisses on a stop keyword or after idle —
// reusing the same useConverse WS conversation as the main Voice panel.

// Spoken phrases that close the overlay ("Siri, that's all").
const STOP_KEYWORDS = [
  'thank you',
  'thanks',
  'ok then',
  'okay then',
  'stop',
  "that's all",
  'thats all',
  'goodbye',
  'bye',
]

// Auto-dismiss only after a long silence. The overlay stays attentive across
// turns so a follow-up question never needs a re-wake — any speech/reply/token
// activity resets this timer (see resetIdle below).
const IDLE_MS = 110000

// The thinking ring. A mask only reads alpha, so this black never shows.
const RING_MASK =
  'radial-gradient(farthest-side, transparent calc(100% - 3px), #000 calc(100% - 3px))' // colour-ok: mask
// Exit-animation duration before the window is actually hidden.
const EXIT_MS = 240

function normalize(s) {
  return (s || '')
    .toLowerCase()
    .replace(/[.,!?;:]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function isStopPhrase(text) {
  const t = normalize(text)
  if (!t) return false
  return STOP_KEYWORDS.some(
    (k) => t === k || t.startsWith(k + ' ') || t.endsWith(' ' + k) || t.includes(' ' + k + ' '),
  )
}

const DISC_ANIM = {
  idle: 'voice-idle 3.4s ease-in-out infinite',
  listening: 'voice-beat 1.5s ease-in-out infinite, voice-aura 1.5s ease-out infinite',
  thinking: 'voice-idle 2.2s ease-in-out infinite',
  speaking: 'voice-speak 1.1s ease-in-out infinite',
}

function MicGlyph() {
  return <Microphone aria-hidden size={32} />
}

// Live equaliser bars shown in place of the mic while the agent speaks.
function SpeakBars() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 3, height: 22 }}>
      {[0, 1, 2, 3].map((i) => (
        <span
          key={i}
          style={{
            width: 3.5,
            height: '100%',
            borderRadius: 2,
            background: 'var(--ink)',
            transformOrigin: 'center',
            animation: `voice-bar 0.9s ease-in-out ${i * 0.13}s infinite`,
          }}
        />
      ))}
    </div>
  )
}

function OverlayMic({ listening, speaking, busy }) {
  const state = speaking ? 'speaking' : busy ? 'thinking' : listening ? 'listening' : 'idle'
  return (
    <div
      style={{
        position: 'relative',
        width: 96,
        height: 96,
        flexShrink: 0,
        display: 'grid',
        placeItems: 'center',
      }}
    >
      {/* Sweeping conic ring — only rendered while thinking. A radial mask
          carves the filled disc into a thin ring so just the sweep shows. */}
      {state === 'thinking' && (
        <div
          style={{
            position: 'absolute',
            inset: 3,
            borderRadius: '50%',
            background: `conic-gradient(from 0deg, transparent 0%, transparent 60%, var(--ink) 100%)`,
            WebkitMask: RING_MASK,
            mask: RING_MASK,
            animation: 'voice-think 0.9s linear infinite',
          }}
        />
      )}
      <div
        style={{
          width: 76,
          height: 76,
          borderRadius: '50%',
          display: 'grid',
          placeItems: 'center',
          background: 'var(--surface-1)',
          border: '1.5px solid var(--ink)',
          animation: DISC_ANIM[state],
          transition: 'border-color 0.3s ease, color 0.3s ease',
        }}
      >
        {state === 'speaking' ? <SpeakBars /> : <MicGlyph />}
      </div>
    </div>
  )
}

export default function VoiceOverlay() {
  const {
    messages,
    listening,
    speaking,
    busy,
    trouble,
    answerTrouble,
    startVoice,
    stopVoice,
    interrupt,
  } = useConverse({ origin: 'voice' })
  // Own subscription — this renderer has none of the main window's plumbing.
  const { voice } = useRuntimeSettings()
  const [phase, setPhase] = useState('in') // 'in' | 'out'
  const [expandedArt, setExpandedArt] = useState(null) // artifact peeked big
  const idleTimer = useRef(null)
  const closingRef = useRef(false)

  // Latest user / assistant text for the compact two-line display.
  const lastUser = [...messages].reverse().find((m) => m.role === 'user')
  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant')
  const artifacts = lastAssistant?.artifacts || []

  const dismiss = useCallback(() => {
    if (closingRef.current) return
    closingRef.current = true
    clearTimeout(idleTimer.current)
    setPhase('out')
    try {
      stopVoice()
    } catch {
      /* ignore */
    }
    audioPlayer.stop()
    audioPlayer.playEarcon('close')
    setTimeout(() => {
      window.electronAPI?.closeOverlay?.()
    }, EXIT_MS)
  }, [stopVoice])

  const resetIdle = useCallback(() => {
    clearTimeout(idleTimer.current)
    idleTimer.current = setTimeout(dismiss, IDLE_MS)
  }, [dismiss])

  // (Re)activate each time main shows the overlay: play the open earcon, start
  // the live mic immediately (so "listening" is instant — the mic itself, via the
  // server VAD, decides what's speech vs. noise), and restart the idle timer. The
  // same-breath command is captured by this live mic, so there's nothing to wait
  // for.
  useEffect(() => {
    const activate = async () => {
      closingRef.current = false
      setPhase('in')
      try {
        await audioPlayer.ensureContext()
      } catch {
        /* ignore */
      }
      audioPlayer.playEarcon('open')
      try {
        await startVoice()
      } catch {
        /* ignore */
      }
      resetIdle()
    }
    // First mount is an activation ONLY when the window was summoned for
    // voice. The overlay is now shared with pending asks, and a permission
    // request must never open a hot microphone or play the voice earcon —
    // main knows which it was (overlay.currentReason). If the IPC isn't there
    // at all (older preload), keep the historical behaviour.
    Promise.resolve(window.electronAPI?.getOverlayReason?.())
      .then((reason) => {
        if (reason === 'voice' || reason === undefined) activate()
      })
      .catch(() => activate())
    const off = window.electronAPI?.onOverlayActivate?.(() => {
      activate()
    })
    return () => {
      off && off()
      clearTimeout(idleTimer.current)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Voice mode turned off while the overlay is up (from the main window's
  // titlebar, or the CLI) — close ourselves. This window is its own renderer,
  // so nothing else can stop its mic; main can only hide the window, which
  // would leave a hidden, live microphone behind.
  useEffect(() => {
    if (!voice.wake_enabled && !closingRef.current) dismiss()
  }, [voice.wake_enabled, dismiss])

  // Any conversational activity keeps the overlay alive.
  useEffect(() => {
    if (!closingRef.current) resetIdle()
  }, [messages, speaking, listening, trouble, resetIdle])

  // A spoken stop phrase closes the overlay.
  useEffect(() => {
    if (lastUser && isStopPhrase(lastUser.text)) dismiss()
  }, [lastUser, dismiss])

  // Esc closes it too.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') dismiss()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dismiss])

  const [askUp, setAskUp] = useState(isAskShowing)
  useEffect(() => subscribeAskShowing(setAskUp), [])

  const state = speaking ? 'speaking' : busy ? 'thinking' : listening ? 'listening' : 'idle'
  const status = listening ? 'Listening' : speaking ? 'Speaking' : busy ? 'Thinking' : 'Tap to talk'

  // An ask has taken over the shared window. Step aside so the two don't stack
  // — unless a voice turn is actually in flight, where cutting the user off
  // mid-answer would be worse than sharing the space for a moment.
  if (askUp && state === 'idle' && !lastAssistant) return null

  return (
    <div
      style={{
        height: '100vh',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'flex-end',
        padding: 12,
        boxSizing: 'border-box',
        background: 'transparent',
      }}
    >
      {trouble && (
        <div className="voice-pill__trouble">
          <ModelTroubleCard trouble={trouble} onAnswer={answerTrouble} />
        </div>
      )}
      <div
        className="voice-pill"
        style={{
          animation: `${phase === 'out' ? 'overlay-out' : 'overlay-in'} ${EXIT_MS}ms ease`,
          animationFillMode: 'both',
        }}
      >
        <button
          type="button"
          aria-label={listening ? 'Stop listening' : 'Talk'}
          onClick={() => (listening ? stopVoice() : startVoice())}
        >
          <OverlayMic listening={listening} speaking={speaking} busy={busy} />
        </button>

        <div className="voice-pill__body">
          <b className="voice-pill__status">{status}</b>
          {/* Current exchange only (latest user line + latest assistant reply),
              rendered in full and streamed chunk-by-chunk. The reply scrolls
              within a bounded height for long answers rather than being clamped. */}
          <div className="voice-pill__said">
            {lastUser ? `“${lastUser.text}”` : 'Say something'}
          </div>
          {lastAssistant && (
            <div className="voice-pill__reply">
              {lastAssistant.text}
              {lastAssistant.streaming ? <i className="voice-caret" aria-hidden /> : null}
            </div>
          )}
          {/* Artifacts made this turn — compact chips; tap to peek big. The
              full experience lives in the main chat window; this keeps the
              hands-free overlay from having to render a whole sandbox. */}
          {artifacts.length > 0 && (
            <div className="voice-pill__made">
              {artifacts.map((att) => (
                <Tile key={att.attachment_id} size="s" onClick={() => setExpandedArt(att)}>
                  {att.title || att.kind}
                </Tile>
              ))}
            </div>
          )}
        </div>

        <Tile
          variant="quiet"
          size="s"
          square
          aria-label="Close"
          title="Close, or say “thank you”"
          onClick={() => {
            if (busy) interrupt()
            dismiss()
          }}
        >
          <X aria-hidden />
        </Tile>
      </div>

      <ArtifactModal attachment={expandedArt} onClose={() => setExpandedArt(null)} />
    </div>
  )
}
