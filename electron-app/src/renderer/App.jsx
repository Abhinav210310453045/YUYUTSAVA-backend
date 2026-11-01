import React, { useState, useCallback, useEffect, useMemo } from 'react'
import BottomDock from './components/layout/dock/BottomDock'
import Sidebar from './components/layout/Sidebar'
import TopBar from './components/layout/TopBar'
import { useShellLayout } from './components/layout/useShellLayout'
import './components/layout/shell.css'
import ProposalsPanel from './components/proposals/ProposalsPanel'
import SessionsPanel from './components/sessions/SessionsPanel'
import ArtifactsPanel from './components/artifacts/ArtifactsPanel'
import TodosPanel from './components/todos/TodosPanel'
import SettingsPanel from './components/settings/SettingsPanel'
import ChatPanel from './components/chat/ChatPanel'
import VoicePanel from './components/voice/VoicePanel'
import InWindowToast from './components/notifications/InWindowToast'
import TasksDialog from './components/tasks/TasksDialog'
import { chatsChanged } from './conversations/presence'
import { isLive } from './hooks/backgroundTasks'
import { useSSE } from './hooks/useSSE.jsx'
import { useRuntimeSettings } from './hooks/useRuntimeSettings'
import { useModels } from './hooks/useModels'
import SetupWizard from './components/models/SetupWizard'
import { NotificationsProvider } from './hooks/useNotifications.jsx'
import { NavProvider, useNav } from './nav/NavProvider'

const PAGE_TITLES = {
  proposals: 'Inbox',
  sessions: 'History',
  todos: 'TODOs',
  artifacts: 'Artifacts',
  settings: 'Settings',
  voice: 'Voice',
}

export default function App() {
  return (
    <NavProvider>
      <AppShell />
    </NavProvider>
  )
}

function AppShell() {
  // Navigation — including which tab is active, how deep you are in it, and
  // restoring all of that after an in-run reload — lives in NavProvider.
  // Hide/minimize keeps the renderer alive, so those need nothing at all.
  const { activePanel, switchTab, topRouteOf } = useNav()
  const layout = useShellLayout()
  const { toggleRail, toggleDock } = layout
  // Chat and voice are not mounted while the daemon waits to be set up: there is
  // nothing to talk to yet, and they would only collect connection errors.
  const { status: models, refresh: refreshModels } = useModels()
  const waiting = !!models?.setup_mode
  // Thread to resume rides the tab's route params: opening a row in Sessions
  // pins it, and it survives navigating away and back.
  const chatResumeId = topRouteOf('chat').params.resumeId || null
  const voiceResumeId = topRouteOf('voice').params.resumeId || null
  // Chat & Voice are mounted once visited and then kept alive (just hidden) so
  // navigating away — e.g. to Settings mid-conversation — and back preserves the
  // live WebSocket, messages, and audio instead of destroying them.
  const [visited, setVisited] = useState(() => ({ chat: true, voice: activePanel === 'voice' }))
  const { proposals, eventLines, logLines, bgTasks, connected, pendingCount, removeProposal } =
    useSSE()

  // A tab only needs mounting once it's been looked at — including when the
  // nav tree is restored straight onto Voice after a reload.
  useEffect(() => {
    if (activePanel === 'chat' || activePanel === 'voice') {
      setVisited((v) => (v[activePanel] ? v : { ...v, [activePanel]: true }))
    }
  }, [activePanel])

  // Open a session from a Sessions row, routing by its origin: voice sessions
  // resume in the Voice panel, chat/ui sessions in the Chat panel. Both reuse
  // the session's own thread_id so the backend continues the same conversation.
  const onOpenSession = useCallback(
    (session) => {
      const target = session?.origin === 'voice' ? 'voice' : 'chat'
      switchTab(target, { resumeId: session.id })
    },
    [switchTab],
  )

  // Daemon-owned voice mode. The titlebar button flips it; the state also
  // reaches the overlay and the CLI, since it lives in the daemon.
  const { voice, voiceOn, saving: voiceSaving, setVoice } = useRuntimeSettings()

  // The main process owns the global hotkey and the overlay, and has no daemon
  // client of its own — so the renderer pushes the flag to it. Re-pushed on
  // every change (and on mount) so a daemon restart can't leave main stale.
  useEffect(() => {
    window.electronAPI?.setVoiceModeEnabled?.(voiceOn)
  }, [voiceOn])

  const onToggleVoice = useCallback(
    (next) => {
      // One button, both halves: "voice mode" as the user thinks of it is
      // "does it listen for me, and does it talk back".
      setVoice({ wake_enabled: next, tts_enabled: next }).catch(() => {})
    },
    [setVoice],
  )

  // Hotkey/wake while the window is focused: switch to the Voice panel and bump
  // a nonce so the panel auto-starts the mic (even if it was already mounted).
  const [voiceAutoStart, setVoiceAutoStart] = useState(0)
  useEffect(() => {
    const off = window.electronAPI?.onVoiceActivate?.(() => {
      switchTab('voice')
      setVoiceAutoStart((n) => n + 1)
    })
    return () => off && off()
  }, [switchTab])

  // "New chat" clears any resumed chat from the route, then tells the panel to
  // start afresh: the panel owns the conversation, so the shell can only ask.
  const [newChatSignal, setNewChatSignal] = useState(0)
  const onNewChat = useCallback(() => {
    switchTab('chat', { resumeId: null })
    setNewChatSignal((n) => n + 1)
  }, [switchTab])

  // What the chat is and is about, for the frame. The panel knows; the frame shows.
  const [chatTitle, setChatTitle] = useState('')
  const [chatName, setChatName] = useState('')
  const [chatThread, setChatThread] = useState(null)
  const onChatSession = useCallback((hello) => setChatThread(hello.thread_id), [])
  // A deleted chat can't stay on screen: it would come back as soon as it was typed in.
  const onChatDeleted = useCallback(
    (session) => {
      chatsChanged()
      if (session.thread_id === chatThread) onNewChat()
    },
    [chatThread, onNewChat],
  )

  useEffect(() => {
    const onKey = (e) => {
      if (!(e.metaKey || e.ctrlKey)) return
      const shortcut = { b: toggleRail, j: toggleDock, n: onNewChat }[e.key.toLowerCase()]
      if (!shortcut) return
      e.preventDefault()
      shortcut()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggleRail, toggleDock, onNewChat])

  // OS banner click forwarded from main: bring proposals tab forward so the
  // highlighted card is visible. The id-scroll happens inside ProposalsPanel,
  // which consumes highlightId from NotificationsProvider.
  useEffect(() => {
    const off = window.electronAPI?.onNotificationClick?.(() => {
      switchTab('proposals')
    })
    return () => off && off()
  }, [switchTab])

  // Tray menu navigation (tray → "Open"/"Settings"). 'dashboard' maps to the
  // proposals home view; other targets map straight to a panel id.
  useEffect(() => {
    const off = window.electronAPI?.onNavigate?.((target) => {
      switchTab(target === 'dashboard' ? 'proposals' : target)
    })
    return () => off && off()
  }, [switchTab])

  // Null when closed. `threadId` is the chat "This chat" means; `scope` the first view.
  const [tasksRequest, setTasksRequest] = useState(null)
  const onOpenChatTasks = useCallback(
    (threadId) => setTasksRequest({ threadId, scope: 'here' }),
    [],
  )
  // A failed task's request, back in the box of the chat that asked for it. The
  // person reads it and sends it, the same as a selection handed to Tinker.
  const [chatDraft, setChatDraft] = useState(null)
  const onRetryTask = useCallback(
    (task) => {
      setTasksRequest(null)
      setChatDraft({ text: task.instruction, ts: Date.now() })
      switchTab('chat', { resumeId: task.parent_thread_id })
    },
    [switchTab],
  )
  const onOpenTaskChat = useCallback(
    (threadId) => {
      setTasksRequest(null)
      switchTab('chat', { resumeId: threadId })
    },
    [switchTab],
  )
  const liveTasks = useMemo(() => Array.from(bgTasks.values()).filter(isLive), [bgTasks])
  const liveThreads = useMemo(() => new Set(liveTasks.map((t) => t.parent_thread_id)), [liveTasks])
  const title =
    activePanel === 'chat' ? chatName || chatTitle || 'New chat' : PAGE_TITLES[activePanel]

  return (
    <NotificationsProvider>
      <div className={`shell${layout.rail ? ' shell--rail' : ''}`}>
        <TopBar
          title={title}
          taskCount={liveTasks.length}
          onOpenTasks={() => setTasksRequest({ threadId: chatThread, scope: 'all' })}
          onToggleRail={toggleRail}
          voiceOn={voiceOn}
          voiceSaving={voiceSaving}
          onToggleVoice={onToggleVoice}
        />
        <Sidebar
          pendingCount={pendingCount}
          activeChatId={chatThread}
          liveThreads={liveThreads}
          onNewChat={onNewChat}
          onOpenSession={onOpenSession}
          onChatDeleted={onChatDeleted}
          onChatNamed={setChatName}
        />
        {/* Stateless views remount on tab switch (re-keyed so the entry animation
            replays): their drill-down position comes back from the route and
            their view state from useViewState. Chat & Voice stay mounted once
            visited and are only hidden, preserving their live conversation
            across navigation. */}
        <main className="shell__canvas">
          {(activePanel === 'proposals' ||
            activePanel === 'sessions' ||
            activePanel === 'todos' ||
            activePanel === 'artifacts' ||
            activePanel === 'settings') && (
            <div key={activePanel} className="shell__view shell__view--enter">
              {activePanel === 'proposals' && (
                <ProposalsPanel proposals={proposals} onRemoveProposal={removeProposal} />
              )}
              {activePanel === 'sessions' && (
                <SessionsPanel onOpenSession={onOpenSession} onChatDeleted={onChatDeleted} />
              )}
              {activePanel === 'todos' && <TodosPanel />}
              {activePanel === 'artifacts' && <ArtifactsPanel />}
              {activePanel === 'settings' && <SettingsPanel />}
            </div>
          )}
          {visited.chat && !waiting && (
            <div className="shell__view" hidden={activePanel !== 'chat'}>
              <ChatPanel
                resumeId={chatResumeId}
                active={activePanel === 'chat'}
                home
                newChatSignal={newChatSignal}
                onTitle={setChatTitle}
                onSessionChange={onChatSession}
                onOpenTasks={onOpenChatTasks}
                draftSeed={chatDraft}
              />
            </div>
          )}
          {visited.voice && !waiting && (
            <div className="shell__view" hidden={activePanel !== 'voice'}>
              <VoicePanel
                onOpenSettings={() => switchTab('settings', { tab: 'voice' })}
                autoStartSignal={voiceAutoStart}
                resumeId={voiceResumeId}
                active={activePanel === 'voice'}
                voiceSettings={voice}
              />
            </div>
          )}
        </main>
        <BottomDock layout={layout} connected={connected} events={eventLines} logs={logLines} />
        <TasksDialog
          request={tasksRequest}
          onClose={() => setTasksRequest(null)}
          onOpenChat={onOpenTaskChat}
          onRetry={onRetryTask}
        />
        <InWindowToast />
        {/* A daemon with no model it can use waits to be set up; until it comes back
            as itself only the wizard can work, so it covers everything. */}
        {waiting && <SetupWizard status={models} mode="setup" onDone={refreshModels} />}
      </div>
    </NotificationsProvider>
  )
}
