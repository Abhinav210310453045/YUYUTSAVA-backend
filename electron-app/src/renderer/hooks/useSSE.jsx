import { createContext, useContext, useReducer, useEffect, useRef } from 'react'
import { getBackgroundTasks } from '../api/client'
import { SSEClient } from '../api/sse'
import { applyTaskEvent, taskLine } from './backgroundTasks'

const MAX_LINES = 2000
// Kinds routed to the "Logs" tab. Everything else goes to "Events".
// What the "Logs" tab contains. `http_log` alone made it an HTTP access
// ticker — the UI's own polling traffic — while everything the daemon says
// about itself went to stderr. `app_log` carries those records now.
const LOG_KINDS = new Set(['http_log', 'app_log'])
// Kinds handled by the Background Tasks panel — not routed to event/log lines.
const BG_TASK_KINDS = new Set([
  'async_task_started',
  'async_task_progress',
  'async_task_awaiting_user',
  'async_task_completed',
])
const LOGS_ENABLED_KEY = 'yuyutsava.logsInUI'

// Module-level mutable flag so the SSE onEvent callback (captured once in
// useEffect) can read the latest UI toggle state without re-subscribing.
const logsFlag = { enabled: readLogsEnabled() }

function readLogsEnabled() {
  try {
    const v = localStorage.getItem(LOGS_ENABLED_KEY)
    return v === null ? true : v === '1'
  } catch {
    return true
  }
}

export function setLogsEnabled(enabled) {
  logsFlag.enabled = enabled
  try {
    localStorage.setItem(LOGS_ENABLED_KEY, enabled ? '1' : '0')
  } catch {
    // Storage can be unavailable; the flag still applies for this session.
  }
}

export function getLogsEnabled() {
  return logsFlag.enabled
}

// --- readable line formatters -------------------------------------------
// Events lines are human-readable; the raw JSON payload is never dumped into
// the line (it's available via each row's copy button instead).

function fmtArgs(args) {
  if (!args || typeof args !== 'object') return ''
  return Object.entries(args)
    .map(([k, v]) => {
      let s = typeof v === 'string' ? v : JSON.stringify(v)
      if (s && s.length > 60) s = s.slice(0, 60) + '…'
      return `${k}=${s}`
    })
    .join(', ')
}

function fmtMetrics(d) {
  const cpu = d?.cpu_pct != null ? `cpu ${Math.round(d.cpu_pct)}%` : null
  const mem = d?.mem_available_mb != null ? `mem ${Math.round(d.mem_available_mb)}MB` : null
  const disk = d?.disk_free_gb != null ? `disk ${Math.round(d.disk_free_gb)}GB` : null
  return [cpu, mem, disk].filter(Boolean).join(' · ') || 'resources'
}

const SSEContext = createContext(null)

function reducer(state, action) {
  switch (action.type) {
    case 'CONNECTED':
      return { ...state, connected: true }
    case 'DISCONNECTED':
      return { ...state, connected: false }
    case 'PROPOSAL': {
      const p = action.payload.proposal
      const proposals = new Map(state.proposals)
      proposals.set(p.proposal_id, p)
      return { ...state, proposals, pendingCount: proposals.size + state.asks.size }
    }
    case 'ASK': {
      const a = action.payload.ask
      const asks = new Map(state.asks)
      asks.set(a.ask_id, a)
      return { ...state, asks, pendingCount: state.proposals.size + asks.size }
    }
    case 'REMOVE_PROPOSAL': {
      const proposals = new Map(state.proposals)
      proposals.delete(action.id)
      return { ...state, proposals, pendingCount: proposals.size + state.asks.size }
    }
    case 'REMOVE_ASK': {
      const asks = new Map(state.asks)
      asks.delete(action.id)
      return { ...state, asks, pendingCount: state.proposals.size + asks.size }
    }
    case 'EVENT_LINE': {
      const eventLines = [...state.eventLines, action.line]
      return {
        ...state,
        eventLines: eventLines.length > MAX_LINES ? eventLines.slice(-MAX_LINES) : eventLines,
      }
    }
    case 'LOG_LINE': {
      const logLines = [...state.logLines, action.line]
      return {
        ...state,
        logLines: logLines.length > MAX_LINES ? logLines.slice(-MAX_LINES) : logLines,
      }
    }
    case 'BG_TASK': {
      const taskId = action.payload?.task_id
      if (!taskId) return state
      const bgTasks = new Map(state.bgTasks)
      bgTasks.set(
        taskId,
        applyTaskEvent(bgTasks.get(taskId), action.kind, action.payload, action.envelope),
      )
      return { ...state, bgTasks }
    }
    // The daemon's list, on every connect. It replaces what was held: a task that
    // ended while disconnected would otherwise stay "running" for ever.
    case 'BG_TASKS':
      return { ...state, bgTasks: new Map(action.tasks.map((t) => [t.task_id, t])) }
    default:
      return state
  }
}

const initialState = {
  proposals: new Map(),
  asks: new Map(),
  eventLines: [],
  logLines: [],
  bgTasks: new Map(), // task_id -> { task_id, agent_name, status, ... }
  connected: false,
  pendingCount: 0,
}

export function SSEProvider({ children }) {
  const [state, dispatch] = useReducer(reducer, initialState)
  const clientRef = useRef(null)

  useEffect(() => {
    const client = new SSEClient({
      onConnected: () => {
        dispatch({ type: 'CONNECTED' })
        getBackgroundTasks()
          .then(({ tasks }) => dispatch({ type: 'BG_TASKS', tasks }))
          .catch(() => {})
      },
      onDisconnected: () => dispatch({ type: 'DISCONNECTED' }),
      onProposal: (data) => dispatch({ type: 'PROPOSAL', payload: data }),
      onAsk: (data) => dispatch({ type: 'ASK', payload: data }),
      // Resolved elsewhere (CLI answer, expiry, watcher auto-reject): drop the card.
      onAskResolved: (data) => dispatch({ type: 'REMOVE_ASK', id: data.ask_id }),
      onProposalResolved: (data) => dispatch({ type: 'REMOVE_PROPOSAL', id: data.proposal_id }),
      // Wake word detected by the daemon → ask main to pop the voice overlay
      // (or route to the in-app Voice panel if the window is focused). Main owns
      // that decision; the renderer just forwards the signal + wake word.
      onWake: (data) => {
        // Two-stage wake: stage "open" fires instantly on detection → pop the
        // overlay; stage "command" carries the same-breath trailing command →
        // main relays it to the (already-open) overlay to seed the first turn
        // instead of re-popping. Main owns the overlay-vs-panel decision.
        try {
          window.electronAPI?.notifyVoiceWake?.({
            wakeWord: data?.wake_word || '',
            stage: data?.stage || 'open',
            command: data?.command || '',
          })
        } catch {
          // The bridge is absent outside Electron; the wake still reaches the panel.
        }
      },
      onEvent: (data) => {
        const kind = data.kind || 'log'
        const d = data.data || {}
        const ts = d.ts || Date.now() / 1000
        // Background subagent events: update the Tasks panel AND surface an
        // owner-labeled line in the Events stream so progress is attributable.
        // Also fire a focus-aware OS notification on completion.
        if (BG_TASK_KINDS.has(kind)) {
          dispatch({ type: 'BG_TASK', kind, payload: d, envelope: data })
          if (kind === 'async_task_completed') {
            try {
              // Preload exposes the IPC as ``showNotification`` (preload.js:35
              // → ipcMain ``notify:show`` handler in main/notifications.js).
              window.electronAPI?.showNotification?.({
                title: d.ok ? 'Task finished' : 'A task could not finish',
                body: (d.summary || '').slice(0, 200),
              })
            } catch {
              // The bridge is absent outside Electron; the task list still updates.
            }
          }
          dispatch({
            type: 'EVENT_LINE',
            line: { kind: 'bg_task', text: taskLine(kind, d), ts, raw: data },
          })
          return
        }
        // Token fragments are the model's streaming reply — rendered in the
        // chat view, not the activity log. Skip them so Events stays readable.
        if (kind === 'token') return
        const isLog = LOG_KINDS.has(kind)
        // Logs are gated by the Titlebar toggle; events always flow.
        if (isLog && !logsFlag.enabled) return
        let text = ''
        if (kind === 'tool_call') text = `${d.name || ''}(${fmtArgs(d.args)})`
        else if (kind === 'tool_result')
          text = `${d.name || ''}: ${String(d.preview ?? '')
            .replace(/\s+/g, ' ')
            .slice(0, 200)}`
        else if (kind === 'timeline') text = d.line || d.text || d.summary || ''
        else if (kind === 'system_metrics') text = fmtMetrics(d)
        else if (kind === 'http_log')
          text = `${d.method} ${d.path} → ${d.status} (${d.duration_ms}ms)`
        else if (kind === 'app_log') text = d.message || ''
        else text = d.text || d.message || kind

        dispatch({
          type: isLog ? 'LOG_LINE' : 'EVENT_LINE',
          line: {
            kind,
            text,
            ts,
            raw: data,
            // Structured fields the panel renders as columns and filters on.
            // Flattening these into the text was what made a log line
            // unreadable and unfilterable.
            level: kind === 'app_log' ? d.level || 'INFO' : null,
            logger: kind === 'app_log' ? d.logger || '' : null,
            // The SSE envelope carries these; dropping them made every line
            // unattributable to a task or conversation.
            taskId: data.task_id || null,
            sessionId: data.session_id || null,
          },
        })
      },
    })
    clientRef.current = client
    client.connect()
    return () => client.disconnect()
  }, [])

  // Update tray badge when pending count changes
  useEffect(() => {
    window.electronAPI?.setProposalCount(state.pendingCount)
  }, [state.pendingCount])

  const removeProposal = (id) => dispatch({ type: 'REMOVE_PROPOSAL', id })
  const removeAsk = (id) => dispatch({ type: 'REMOVE_ASK', id })

  return (
    <SSEContext.Provider value={{ ...state, removeProposal, removeAsk }}>
      {children}
    </SSEContext.Provider>
  )
}

export function useSSE() {
  return useContext(SSEContext)
}
