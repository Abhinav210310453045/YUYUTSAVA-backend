import { useEffect, useMemo, useState } from 'react'
import { getFileRules } from '../api/attachments'
import { modelLabel } from '../api/models'
import { detailOf, problemsOf, roomLeft } from '../conversations/fileRules'
import { Uploads } from '../conversations/uploads'
import { useModels } from './useModels'
import { useSessionModels } from './useSessionModels'

const bringsFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files')

// What the chat's model can be sent. Undefined until that is known, null when nobody
// can say, which leaves refusing to the model.
function useFileRules(reference, revision) {
  const [known, setKnown] = useState({})
  useEffect(() => {
    let stale = false
    const learn = (rules) => !stale && setKnown({ reference, rules })
    getFileRules(reference).then(learn, () => learn(null))
    return () => {
      stale = true
    }
  }, [reference, revision])
  return known.reference === reference ? known.rules : undefined
}

// Files dropped anywhere on a chat. Handled here, a drop doesn't also reach what the
// chat sits in, such as a TODO's board.
function useDrop(add) {
  const [dragging, setDragging] = useState(false)
  const over = (e) => {
    if (!bringsFiles(e)) return
    e.preventDefault()
    e.stopPropagation()
    setDragging(true)
  }
  const onDragLeave = (e) => {
    if (!e.currentTarget.contains(e.relatedTarget)) setDragging(false)
  }
  const onDrop = (e) => {
    if (!bringsFiles(e)) return
    over(e)
    setDragging(false)
    add(e.dataTransfer.files)
  }
  return { dragging, dropProps: { onDragEnter: over, onDragOver: over, onDragLeave, onDrop } }
}

// The files on the message being written: added by paste, drop or the + menu, checked
// against the model the chat runs on, and checked again when that changes.
//
//   tiles    what to show: each file with its `detail` line and `problem`
//   ready    the files to send with the message
//   blocked  something is still being made ready, or can't be sent
export function useAttachments({ sessionId, usage, messages }) {
  const [files, setFiles] = useState([])
  const [uploads] = useState(() => new Uploads(setFiles))
  const { status } = useModels()
  const [mine] = useSessionModels(sessionId, status)
  const reference = mine?.effective || status?.default || ''
  const rules = useFileRules(reference, status?.revision)

  const tiles = useMemo(() => {
    const left = roomLeft(usage, messages, rules?.window || Infinity)
    const problems = problemsOf(files, rules, { model: modelLabel(reference), left })
    return files.map((f) => ({ ...f, detail: detailOf(f), problem: problems[f.key] || '' }))
  }, [files, rules, usage, messages, reference])

  const add = (list) => uploads.add(list)
  const onPaste = (e) => {
    // Text copied from an office program comes with a picture of itself.
    if (!e.clipboardData.files.length || e.clipboardData.types.includes('text/plain')) return
    e.preventDefault()
    add(e.clipboardData.files)
  }

  const sendable = tiles.filter((f) => f.state === 'ready' && !f.problem)
  return {
    tiles,
    ready: sendable.map(({ id, kind, name, tokens }) => ({ id, kind, name, tokens })),
    blocked: sendable.length < tiles.length || (tiles.length > 0 && rules === undefined),
    add,
    remove: (key) => uploads.remove(key),
    sent: (sentFiles) => uploads.sent(sentFiles.map((f) => f.id)),
    onPaste,
    ...useDrop(add),
  }
}
