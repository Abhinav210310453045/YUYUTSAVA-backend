import { useEffect, useSyncExternalStore } from 'react'
import { artifactUrl, deleteArtifact, deleteTodoAttachment, deleteVisual } from '../../api/client'

// What has been deleted, so a chat that showed something can say so instead of
// leaving a broken frame. Remembered for this window; a chat opened later asks.
const gone = new Set()
const listeners = new Set()

function markGone(id) {
  gone.add(id)
  listeners.forEach((listener) => listener())
}

function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

// Each thing on the Artifacts page goes back to wherever it was made.
export async function deleteItem(item) {
  if (item.visual) await deleteVisual(item.id)
  else if (item.cardId) await deleteTodoAttachment(item.cardId, item.id)
  else await deleteArtifact(item.id)
  markGone(item.id)
}

export function deleteDetail(item) {
  if (item.visual) return 'It goes from everywhere the agent saved it. Your downloads stay.'
  if (item.cardId) return 'It goes from the TODO it is attached to. Your downloads stay.'
  return 'Chats that showed it will say it was deleted. Your downloads stay.'
}

// Whether a record a chat shows has been deleted. Only the answer's status matters,
// so the file itself is never read.
export function useGone(record) {
  const id = record.attachment_id
  const known = useSyncExternalStore(subscribe, () => gone.has(id))

  useEffect(() => {
    if (!record.url || known) return undefined
    const stop = new AbortController()
    fetch(artifactUrl(record.url), { signal: stop.signal })
      .then((res) => {
        if (res.status === 404) markGone(id)
        stop.abort()
      })
      .catch(() => {})
    return () => stop.abort()
  }, [id, record.url, known])

  return known
}
