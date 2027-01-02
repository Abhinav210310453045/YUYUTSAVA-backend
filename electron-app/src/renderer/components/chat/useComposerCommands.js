import { useCallback, useEffect, useMemo, useState } from 'react'
import { modelChoices, modelLabel, setSessionModels, setSessionThinking } from '../../api/models'
import { parseCommand, suggestions } from '../../conversations/commands'
import { commandAction } from '../../conversations/noticeActions'
import { useModels } from '../../hooks/useModels'
import { useSessionModels } from '../../hooks/useSessionModels'
import { LEVELS } from '../models/ThinkTile'
import { useNav } from '../../nav/NavProvider'

// Where a command opens: a tab, and a Settings page where it has one.
const VIEWS = {
  '/usage': ['settings', { tab: 'usage' }],
  '/permissions': ['settings', { tab: 'permissions' }],
  '/todos': ['todos'],
  '/artifacts': ['artifacts'],
  '/inbox': ['proposals'],
  '/history': ['sessions'],
  '/skills': ['settings', { tab: 'agents' }],
  '/settings': ['settings'],
  '/voice': ['voice'],
}
// Commands that open a control in the chat box when nothing follows them.
const TILES = { '/model': 'model', '/think': 'think', '/context': 'context' }

// The `/` list: what to show for the line so far, the keys that drive it, and what
// each command does. *onNotice* runs /new and /retry, the two a notice also offers.
export function useComposerCommands({ draft, setDraft, sessionId, onNotice, onTasks }) {
  const { status } = useModels()
  const { switchTab } = useNav()
  const [mine, publish] = useSessionModels(sessionId, status)
  const [index, setIndex] = useState(0)
  const [dismissed, setDismissed] = useState(null) // the line Esc closed the list on
  const [note, setNote] = useState(null) // { text, unknown? }
  const [tile, setTile] = useState({ name: '', nonce: 0 })

  const argsOf = useCallback(
    (name) => {
      if (name === '/think') return LEVELS.map(({ id, about }) => ({ value: id, about }))
      if (name !== '/model') return []
      return modelChoices(status).map((ref) => ({ value: ref, about: modelLabel(ref) }))
    },
    [status],
  )
  const list = useMemo(
    () => (draft === dismissed ? [] : suggestions(draft, argsOf)),
    [draft, dismissed, argsOf],
  )
  useEffect(() => {
    setIndex(0)
    setNote(null)
  }, [draft])

  async function setThinking(arg) {
    const level = LEVELS.find(({ id }) => id === arg.toLowerCase())
    if (!level) return setNote({ text: `There is no thinking level called ${arg}.` })
    publish(await setSessionThinking(sessionId, level.id))
    return setNote({ text: `This chat thinks at ${level.name} from your next message.` })
  }

  async function setModel(arg) {
    const wanted = arg.toLowerCase()
    const ref = modelChoices(status).find(
      (each) =>
        each.toLowerCase().includes(wanted) || modelLabel(each).toLowerCase().includes(wanted),
    )
    if (!ref) return setNote({ text: `There is no model called ${arg}.` })
    publish(await setSessionModels(sessionId, ref, mine?.subagents))
    return setNote({ text: `This chat runs on ${modelLabel(ref)} from your next message.` })
  }

  function run({ name, arg }) {
    setDraft('')
    if (name === '/help') return setDraft('/')
    if (commandAction(name)) return onNotice(commandAction(name))
    if (name === '/tasks') return onTasks?.()
    if (arg && name === '/think') return setThinking(arg).catch((e) => setNote({ text: e.message }))
    if (arg && name === '/model') return setModel(arg).catch((e) => setNote({ text: e.message }))
    if (TILES[name]) return setTile(({ nonce }) => ({ name: TILES[name], nonce: nonce + 1 }))
    return switchTab(...VIEWS[name])
  }

  // A line sent from the box. Returns whether that was the end of it.
  function submit(text) {
    const line = parseCommand(text)
    if (!line) return false
    if (line.unknown) setNote({ text: `No command called ${line.unknown}.`, unknown: text })
    else run(line)
    return true
  }

  // Runs on every key in the box. Returns whether it used the key.
  function onKeyDown(e) {
    if (list.length === 0) return false
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    const picked = list[Math.min(index, list.length - 1)]
    if (step) setIndex((i) => (i + step + list.length) % list.length)
    else if (e.key === 'Tab') setDraft(picked.takesArgs ? `${picked.value} ` : picked.value)
    else if (e.key === 'Escape') setDismissed(draft)
    else if (e.key === 'Enter' && !e.shiftKey) submit(picked.value)
    else return false
    e.preventDefault()
    return true
  }

  return {
    list,
    index,
    note,
    tile,
    onKeyDown,
    submit,
    pick: (item) => submit(item.value),
    clearNote: () => setNote(null),
  }
}
