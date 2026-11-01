import React from 'react'
import {
  ClockCounterClockwise,
  GearSix,
  Kanban,
  Plus,
  Stack,
  Tray,
  Waveform,
} from '@phosphor-icons/react'
import { useProfile } from '../../hooks/useProfile'
import { useNav } from '../../nav/NavProvider'
import { Tile } from '../ui'
import RecentChats from './RecentChats'

// Panel ids are what the tray, notifications and playback navigate by.
const NAV = [
  { id: 'voice', label: 'Voice', Icon: Waveform },
  { id: 'proposals', label: 'Inbox', Icon: Tray },
  { id: 'todos', label: 'TODOs', Icon: Kanban },
  { id: 'sessions', label: 'History', Icon: ClockCounterClockwise },
  { id: 'artifacts', label: 'Artifacts', Icon: Stack },
]

export default function Sidebar({
  pendingCount,
  activeChatId,
  liveThreads,
  onNewChat,
  onOpenSession,
  onChatDeleted,
  onChatNamed,
}) {
  const { activePanel, switchTab } = useNav()
  const { name } = useProfile()

  return (
    <aside className="sidebar" aria-label="Main">
      <div className="sidebar__mark">YUYUTSAVA</div>
      <Tile className="sidebar__new" onClick={onNewChat} title="New chat (⌘N)">
        <Plus aria-hidden />
        <span className="sidebar__label">New chat</span>
        <kbd>⌘N</kbd>
      </Tile>
      <nav className="sidebar__nav">
        {NAV.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            className="sidebar__row"
            title={label}
            aria-current={activePanel === id ? 'page' : null}
            onClick={() => switchTab(id)}
          >
            <Icon aria-hidden />
            <span className="sidebar__label">{label}</span>
            {id === 'proposals' && pendingCount > 0 && (
              <span className="sidebar__count">{pendingCount > 99 ? '99+' : pendingCount}</span>
            )}
          </button>
        ))}
      </nav>
      <RecentChats
        activeId={activePanel === 'chat' ? activeChatId : null}
        liveThreads={liveThreads}
        onOpen={onOpenSession}
        onDeleted={onChatDeleted}
        onActiveTitle={onChatNamed}
      />
      <div className="sidebar__me">
        <div className="sidebar__face" aria-hidden>
          {name.charAt(0).toUpperCase()}
        </div>
        <span className="sidebar__name">{name}</span>
        <Tile
          variant="quiet"
          size="s"
          square
          onClick={() => switchTab('settings')}
          title="Settings"
          aria-label="Settings"
        >
          <GearSix aria-hidden />
        </Tile>
      </div>
    </aside>
  )
}
