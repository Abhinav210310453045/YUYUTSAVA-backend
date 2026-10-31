// The History page's reading of the session list: which chats, in what order, and
// what to call them.
export const ORIGINS = [
  { value: 'all', label: 'All' },
  { value: 'ui', label: 'Typed' },
  { value: 'voice', label: 'Voice' },
  { value: 'cli', label: 'Terminal' },
]

const SHOWN_ORIGINS = new Set(['ui', 'voice', 'cli'])
const CHAT_PREVIEW_MARKER = '(interactive chat)'
const DAY = 86400

const preview = (session) => {
  const text = (session.task_preview || '').trim()
  return text === CHAT_PREVIEW_MARKER ? '' : text
}

// A chat is named by its first message. Older rows only have their latest.
export const chatTitle = (session) => session.title || preview(session) || 'Untitled chat'

export function chatDetail(session) {
  const text = preview(session)
  return text === chatTitle(session) ? '' : text
}

// A session with no messages never had a real turn: it is a chat not started yet,
// or one about to be swept, and opening it can hit a dead id. So it isn't listed.
export function chatsShown(sessions, origin = 'all', query = '') {
  const words = query.trim().toLowerCase()
  return sessions.filter((session) => {
    if (!session.message_count || !SHOWN_ORIGINS.has(session.origin)) return false
    if (origin !== 'all' && session.origin !== origin) return false
    if (!words) return true
    return `${session.title} ${session.task_preview}`.toLowerCase().includes(words)
  })
}

const startOfDay = (date) =>
  new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime() / 1000

const time = (seconds) =>
  new Date(seconds * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
const weekday = (seconds) => new Date(seconds * 1000).toLocaleDateString([], { weekday: 'long' })
const date = (seconds) =>
  new Date(seconds * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' })

// The timeline, newest first. A chat's `when` reads right for its group: a time
// today, a day this week, a date after that.
export function historyGroups(sessions, now = new Date()) {
  const today = startOfDay(now)
  const groups = [
    { title: 'Today', from: today, when: time },
    { title: 'Yesterday', from: today - DAY, when: time },
    { title: 'This week', from: today - 6 * DAY, when: weekday },
    { title: 'Earlier', from: -Infinity, when: date },
  ].map((group) => ({ ...group, sessions: [] }))

  const newest = [...sessions].sort((a, b) => b.updated_at - a.updated_at)
  for (const session of newest) {
    const group = groups.find((g) => session.updated_at >= g.from)
    group.sessions.push({ ...session, when: group.when(session.updated_at) })
  }
  return groups.filter((group) => group.sessions.length)
}
