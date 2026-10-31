import React, { useEffect, useRef, useState } from 'react'
import { Pause, Play } from '@phosphor-icons/react'
import { Alert, Tile } from '../../ui'
import { blockSrc } from './src'
import { audioPlayer } from '../../../audio'

// Phase-7 audio block. Plays through the shared AudioPlayer singleton (fetch
// + Web Audio decode, the persisted-clip path ChatPanel bubbles use) rather
// than an <audio> element — the app CSP's media-src doesn't allowlist the
// daemon, and the singleton keeps card clips, chat replies, and earcons on
// one output with one pause/stop story.

export const matches = (att) => (att.mime || '').startsWith('audio/')

function humanSize(bytes) {
  if (typeof bytes !== 'number' || !isFinite(bytes)) return null
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export default function AudioBlock({ attachment, cardId }) {
  const [playing, setPlaying] = useState(false)
  const [paused, setPaused] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const pollRef = useRef(null)
  const playingRef = useRef(false)

  const clearPoll = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  // Stop our own playback when the tile unmounts (card closed, attachment
  // deleted) — the shared player would otherwise keep the clip audible.
  useEffect(
    () => () => {
      clearPoll()
      if (playingRef.current) audioPlayer.stop()
    },
    [],
  )

  const stopped = () => {
    clearPoll()
    playingRef.current = false
    setPlaying(false)
    setPaused(false)
  }

  const start = async () => {
    setError(null)
    setLoading(true)
    audioPlayer.stop() // cut whatever else is on the shared player, reset its cursor
    try {
      await audioPlayer.playUrl(blockSrc(attachment, cardId))
    } catch (e) {
      setLoading(false)
      setError(e.message)
      return
    }
    setLoading(false)
    playingRef.current = true
    setPlaying(true)
    setPaused(false)
    // Poll until the player drains (a paused context freezes its clock, so
    // isPlaying() holds true across a pause) — the useConverse pattern.
    clearPoll()
    pollRef.current = setInterval(() => {
      if (!audioPlayer.isPlaying()) stopped()
    }, 250)
  }

  // ▶ plays (or resumes a paused clip), ⏸ pauses in place with position held.
  const onToggle = async () => {
    if (!playing) {
      await start()
      return
    }
    if (audioPlayer.isPaused()) {
      await audioPlayer.resume()
      setPaused(false)
    } else {
      await audioPlayer.pause()
      setPaused(true)
    }
  }

  const size = humanSize(attachment.meta?.size)
  const audible = playing && !paused
  const status = loading
    ? 'Loading'
    : [attachment.mime, size, paused && 'Paused', audible && 'Playing'].filter(Boolean).join(', ')
  if (error) return <Alert title="This sound could not be played.">{error}</Alert>
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '8px 10px',
        borderRadius: 10,
        background: 'var(--surface-2)',
        minWidth: 0,
      }}
    >
      <Tile
        variant="quiet"
        size="s"
        square
        aria-label={playing ? (paused ? 'Resume' : 'Pause') : 'Play'}
        disabled={loading}
        onClick={onToggle}
      >
        {audible ? <Pause aria-hidden weight="fill" /> : <Play aria-hidden weight="fill" />}
      </Tile>
      <span
        style={{
          flex: 1,
          minWidth: 0,
          overflow: 'hidden',
          color: 'var(--text-3)',
          fontSize: '0.86em',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {status}
      </span>
    </div>
  )
}
