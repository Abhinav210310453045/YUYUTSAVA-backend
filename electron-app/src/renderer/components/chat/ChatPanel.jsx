import React, { useEffect, useMemo, useRef, useState } from 'react'
import { liveActions, unanswered } from '../../conversations/noticeActions'
import { groupTurns } from '../../conversations/turns'
import { useAttachments } from '../../hooks/useAttachments'
import { useConverse } from '../../hooks/useConverse'
import ModelTroubleCard from '../asks/ModelTroubleCard'
import { useWaitingAsks } from '../asks/useWaitingAsks'
import AgentTurn from './AgentTurn'
import { DropHint } from './AttachmentTiles'
import { AskAgent } from './askAgent'
import ChatComposer from './ChatComposer'
import ChatHeader from './ChatHeader'
import CommandPopups from './CommandList'
import { ChatHello, ChatStarters } from './ChatHome'
import ContextChips from './ContextChips'
import NoticeRow from './NoticeRow'
import { EmptyThread, JumpToLatest, ThreadRow } from './ThreadItems'
import TaskChip from '../tasks/TaskChip'
import { useChatTitle } from './useChatTitle'
import { useComposerCommands } from './useComposerCommands'
import { useFollowOutput } from './useFollowOutput'
import { useGlide } from './useGlide'
import { useStarters } from './useStarters'
import Working from './Working'
import './chat.css'

export default function ChatPanel({
  resumeId = null,
  active = true,
  agent = null,
  card = null,
  origin = 'ui',
  title = 'Chat',
  placeholder = null,
  emptyHint = '',
  showVoice = true,
  showNewSession = true,
  onTurnEnd = null,
  // The app's main chat: opens on the greeting with the box in the middle, and its
  // title and New chat live in the frame. Elsewhere it is a chat with a header.
  home = false,
  // Bumped by the frame's New chat.
  newChatSignal = 0,
  // Told what this chat is about, for the frame to show.
  onTitle = null,
  // Opens the Tasks popup on this chat. Without it, the box shows no task chip.
  onOpenTasks = null,
  // { text, ts }: appends text into the composer draft. The ts nonce makes a
  // repeat selection retrigger; the user still reviews and hits send. Used by
  // the card view's "Ask Tinker about selection" handoff.
  draftSeed = null,
  // Selection-context chips (all optional — inert for Chat/Voice surfaces):
  // contextChips = [{ key, label, accent? }] rendered as removable pills above
  // the composer; the next send carries buildContext() invisibly and then
  // onChipsConsumed() fires so the host clears its selection.
  contextChips = null,
  onRemoveChip = null,
  onClearChips = null,
  buildContext = null,
  onChipsConsumed = null,
  // Extra controls the host renders on the right side of the header (e.g.
  // the card view's chat-history dropdown + New-chat button).
  headerActions = null,
  // Fires with the server hello ({ session_id, thread_id, resuming, … }) so a
  // host that drives resumeId can learn the id of a freshly minted session.
  onSessionChange = null,
  // Identity of the conversation in the shared store (conversations/sessions.js),
  // which is what survives this component being unmounted. Defaults to
  // origin/agent/card/resumeId; a host that can show two different chats at
  // the same coordinates (the TODO card view's "New chat", which has no
  // resumeId yet) must pass its own so they don't collide.
  sessionKey = null,
  // What "New chat" means here — a notice's New-chat action and a typed "/new".
  // Defaults to starting a fresh conversation in place; the TODO card's tinker
  // pane passes its own, which opens a new chat on the card.
  onNewChat = null,
}) {
  const {
    messages,
    connected,
    busy,
    pendingAsks,
    trouble,
    hello,
    listening,
    speaking,
    playingId,
    paused,
    usage,
    queued,
    send,
    answerAsk,
    answerTrouble,
    interrupt,
    startVoice,
    stopVoice,
    replay,
    togglePause,
    newSession,
    sendNow,
    discardQueued,
    retry,
  } = useConverse({ origin, resumeId, agent, card, sessionKey, active })
  const [draft, setDraft] = useState('')
  const [fb, setFb] = useState({}) // messageId -> 'up' | 'down' (local selection)
  const wasBusyRef = useRef(false)
  const asks = useWaitingAsks(pendingAsks, answerAsk)

  const sessionId = hello?.session_id || null
  const files = useAttachments({ sessionId, usage, messages })

  const first = messages.find((m) => m.role === 'user')
  useChatTitle(first, active, onTitle)
  // Not `messages.length === 0`: that is also true of a resumed chat whose history
  // hasn't loaded yet, and that must not flash the greeting.
  const isHome = home && !resumeId && !first
  const starters = useStarters(isHome && active)
  const { ref: boxRef, glide } = useGlide(isHome && active && connected)
  const { scrollRef, atBottom, onScroll, jumpToLatest } = useFollowOutput([
    messages,
    pendingAsks,
    trouble?.case,
  ])
  const items = useMemo(() => groupTurns(messages), [messages])

  // Notify the host view when a turn finishes (busy true → false).
  useEffect(() => {
    if (wasBusyRef.current && !busy) onTurnEnd?.()
    wasBusyRef.current = busy
  }, [busy, onTurnEnd])

  // Panel stays mounted when hidden — don't leave the push-to-talk mic hot.
  useEffect(() => {
    if (!active && listening) stopVoice()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active])

  // Seed the composer from the host view (selection → Ask Tinker). Appends
  // rather than replaces so an in-progress draft is never clobbered.
  useEffect(() => {
    if (draftSeed?.text) setDraft((d) => (d ? `${d}\n${draftSeed.text}` : draftSeed.text))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftSeed?.ts])

  // Surface the live session id to the host once the server hello lands.
  useEffect(() => {
    if (hello?.session_id) onSessionChange?.(hello)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hello?.session_id])

  useEffect(() => {
    if (newChatSignal && first) newSession()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newChatSignal])

  // A notice's actions, and the same actions typed as the REPL's commands.
  const onNoticeAction = (id) => {
    if (id === 'retry') retry()
    else if (id === 'new_chat') (onNewChat || newSession)()
  }

  const sendText = (text, attached = []) => {
    const hasChips = contextChips && contextChips.length > 0
    // Inside the glide: its callback runs on a later frame, so a result read
    // out here would always look like a failed send.
    glide(() => {
      const context = hasChips && buildContext ? buildContext() : undefined
      if (!send(text, { context, files: attached })) return // keep draft + chips: the frame never left
      setDraft('')
      files.sent(attached)
      jumpToLatest()
      if (hasChips) onChipsConsumed?.()
    })
  }

  const commands = useComposerCommands({
    draft,
    setDraft,
    sessionId,
    onNotice: onNoticeAction,
    onTasks: onOpenTasks && (() => onOpenTasks(hello?.thread_id)),
  })
  const onSubmit = () => files.blocked || commands.submit(draft) || sendText(draft, files.ready)
  const onKeyDown = (e) => {
    if (commands.onKeyDown(e)) return
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      onSubmit()
    }
  }

  // The user turn that message index i answers (for feedback snapshot + regenerate).
  const asked = (i) => messages.slice(0, i).findLast((m) => m.role === 'user')

  const lastItem = items[items.length - 1]
  const waiting = pendingAsks.length
    ? 'Waiting for your answer'
    : trouble
      ? 'Waiting for the model'
      : ''
  const lost = unanswered(messages, { hello, busy: busy || pendingAsks.length > 0 })
  const showWorking = busy && lastItem?.kind !== 'turn'

  return (
    <div className={`chat${isHome ? ' chat--home' : ''}`} {...files.dropProps}>
      <DropHint show={files.dragging} />
      {!home && (
        <ChatHeader
          connected={connected}
          title={title}
          headerActions={headerActions}
          showNewSession={showNewSession}
          onNewSession={newSession}
        />
      )}
      <div className="chat__thread" ref={scrollRef} onScroll={onScroll}>
        <div className="chat__column chat__rows">
          {messages.length === 0 && emptyHint && <EmptyThread hint={emptyHint} />}
          <AskAgent.Provider value={sendText}>
            {items.map((item) =>
              item.kind === 'turn' ? (
                <AgentTurn
                  key={item.key}
                  turn={item}
                  live={busy && item === lastItem}
                  waiting={waiting}
                  onOpenTasks={onOpenTasks && (() => onOpenTasks(hello?.thread_id))}
                  userText={asked(item.first)?.text || ''}
                  sessionId={sessionId}
                  feedback={item.reply ? fb[item.reply.id] : undefined}
                  onRegenerate={
                    busy
                      ? null
                      : () => send(asked(item.first)?.text, { files: asked(item.first)?.files })
                  }
                  onFeedback={(rating) => setFb((p) => ({ ...p, [item.reply.id]: rating }))}
                  playingId={playingId}
                  paused={paused}
                  onReplay={replay}
                  onTogglePause={togglePause}
                />
              ) : (
                <ThreadRow
                  key={item.key}
                  m={item.message}
                  noticeActions={liveActions(messages, item.index, busy)}
                  onNoticeAction={onNoticeAction}
                />
              ),
            )}
          </AskAgent.Provider>
          {lost && <NoticeRow m={lost} actions={lost.actions} onAction={onNoticeAction} />}
          {showWorking && <Working label={waiting || undefined} />}

          {/* jump back to live, when the user has scrolled away */}
          {!atBottom && <JumpToLatest onClick={jumpToLatest} />}
        </div>
      </div>
      {isHome && <ChatHello headline={starters?.headline || ''} />}
      {/* selection-context chips — what the next message will be scoped to */}
      <ContextChips chips={contextChips} onRemoveChip={onRemoveChip} onClearChips={onClearChips} />
      <ChatComposer
        ref={boxRef}
        sessionId={sessionId}
        files={files}
        usage={isHome ? null : usage}
        taskChip={
          <>
            {asks.chip}
            {onOpenTasks && <TaskChip threadId={hello?.thread_id} onOpen={onOpenTasks} />}
          </>
        }
        tile={commands.tile}
        popup={
          <>
            <CommandPopups commands={commands} onSend={sendText} />
            {trouble && <ModelTroubleCard trouble={trouble} onAnswer={answerTrouble} />}
            {asks.popup}
          </>
        }
        draft={draft}
        setDraft={setDraft}
        onKeyDown={onKeyDown}
        onSubmit={onSubmit}
        busy={busy}
        placeholder={placeholder || (first ? 'Ask a follow-up' : 'Ask anything')}
        queued={queued}
        sendNow={sendNow}
        discardQueued={discardQueued}
        showVoice={showVoice}
        listening={listening}
        speaking={speaking}
        startVoice={startVoice}
        stopVoice={stopVoice}
        interrupt={interrupt}
      />
      {isHome && <ChatStarters starters={starters?.starters} onPick={sendText} />}
    </div>
  )
}
