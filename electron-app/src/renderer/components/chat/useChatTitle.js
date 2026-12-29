import { useEffect } from 'react'

const TITLE_LENGTH = 60

// Tells the frame what the chat on show is about: how its first message starts, or the
// name of the file it was.
export function useChatTitle(first, active, onTitle) {
  const line = (first?.text || first?.files?.[0]?.name || '').split('\n')[0]
  useEffect(() => {
    if (!active) return
    onTitle?.(line.length > TITLE_LENGTH ? `${line.slice(0, TITLE_LENGTH).trimEnd()}…` : line)
  }, [active, line, onTitle])
}
