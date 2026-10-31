import React from 'react'
import { Checks, SidebarSimple, Waveform } from '@phosphor-icons/react'
import { Tile } from '../ui'
import BackButton from './BackButton'
import PlaybackButton from './PlaybackButton'
import WindowControls from './WindowControls'

// The darkest layer: where you are on the left, what is going on on the right.
export default function TopBar({
  title,
  taskCount,
  onOpenTasks,
  onToggleRail,
  voiceOn,
  voiceSaving,
  onToggleVoice,
}) {
  return (
    <header className="topbar">
      {window.electronAPI?.platform === 'darwin' && <span className="topbar__lights" aria-hidden />}
      <BackButton />
      <Tile
        variant="quiet"
        size="s"
        square
        onClick={onToggleRail}
        title="Sidebar (⌘B)"
        aria-label="Sidebar"
      >
        <SidebarSimple aria-hidden />
      </Tile>
      <div className="topbar__title">{title}</div>
      <div className="topbar__end">
        {/* Transport for a spoken reply still playing on a view you've left.
            Renders nothing while silent, or while you're on that view. */}
        <PlaybackButton />
        <Tile size="s" onClick={onOpenTasks} title="Background tasks">
          <Checks aria-hidden />
          Tasks
          {taskCount > 0 && <span className="topbar__count">{taskCount}</span>}
        </Tile>
        {/* Off = the daemon stops listening for the wake word and stops speaking
            replies; the mic in a chat still works. Daemon-owned, so the CLI and
            the overlay see the same state. */}
        <Tile
          size="s"
          variant={voiceOn ? 'primary' : 'tile'}
          onClick={() => onToggleVoice?.(!voiceOn)}
          disabled={voiceSaving}
          aria-pressed={voiceOn}
          title={
            voiceOn
              ? 'Voice is on: it listens for the wake word and reads replies aloud.'
              : 'Voice is off: nothing is listening and replies stay as text.'
          }
        >
          <Waveform aria-hidden />
          {voiceOn ? 'Voice on' : 'Voice off'}
        </Tile>
        {/* The window is frameless, so these are the only close, minimise and
            maximise on Windows and Linux. Renders nothing on macOS. */}
        <WindowControls />
      </div>
    </header>
  )
}
