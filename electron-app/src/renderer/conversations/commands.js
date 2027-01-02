// What `/` does in the chat box: the commands the app has, and what a line means.
// The daemon has its own list for the terminal, and a test holds the two together
// (test/daemon/web/test_commands_ui_contract.py). Terminal-only commands such as
// /quit have no meaning in a window, so they are not here.

export const COMMANDS = Object.freeze([
  { name: '/new', about: 'Start a new chat' },
  { name: '/retry', about: 'Run your last message again' },
  { name: '/model', usage: '<name>', about: 'Change the model this chat runs on' },
  { name: '/think', usage: '<level>', about: 'Change how hard this chat thinks' },
  { name: '/context', about: 'See how much this chat can still hold' },
  { name: '/usage', about: 'See what your agents have used' },
  { name: '/permissions', about: 'See what your agents may do, and take it back' },
  { name: '/tasks', about: 'See this chat’s background tasks' },
  { name: '/todos', about: 'Open your TODOs' },
  { name: '/artifacts', about: 'Open what your agents have made' },
  { name: '/inbox', about: 'See what is waiting on you' },
  { name: '/history', about: 'Open your past chats' },
  { name: '/skills', about: 'See what your agents can do' },
  { name: '/settings', about: 'Open Settings' },
  { name: '/voice', about: 'Talk instead of typing' },
  { name: '/help', about: 'Show this list' },
])

const named = (name) => COMMANDS.find((command) => command.name === name.toLowerCase())

const bare = (text) => text.toLowerCase().replace(/^\//, '')

// What starts with the text first, then what merely contains it.
function ranked(items, text, key) {
  const wanted = bare(text)
  const has = items.filter((item) => bare(key(item)).includes(wanted))
  const starts = has.filter((item) => bare(key(item)).startsWith(wanted))
  return [...starts, ...has.filter((item) => !starts.includes(item))]
}

// What to offer for the line so far, as `{ value, about, usage, takesArgs }`. Past a
// command's name it offers that command's choices, from *argsOf*.
export function suggestions(draft, argsOf = () => []) {
  if (!draft.startsWith('/') || draft.includes('\n')) return []
  const space = draft.indexOf(' ')
  if (space < 0) {
    return ranked(COMMANDS, draft, (command) => command.name).map((command) => ({
      value: command.name,
      about: command.about,
      usage: command.usage,
      takesArgs: !!command.usage,
    }))
  }
  const name = draft.slice(0, space)
  if (!named(name)) return []
  return ranked(argsOf(name), draft.slice(space + 1).trim(), (arg) => arg.value).map((arg) => ({
    value: `${name} ${arg.value}`,
    about: arg.about,
  }))
}

// What a sent line means: a command, or a word that looks like one and is not, or
// `null` for a message. A path is a message, and so is a sentence that starts with one.
export function parseCommand(text) {
  const line = text.trim()
  if (!line.startsWith('/')) return null
  const [head, ...rest] = line.split(/\s+/)
  const command = named(head)
  if (command) return { name: command.name, arg: rest.join(' ') }
  return rest.length === 0 && /^\/[\w-]+$/.test(head) ? { unknown: head } : null
}
