import { useCallback, useEffect, useRef, useState } from 'react'

// How close to the bottom still counts as "following the output".
const NEAR_BOTTOM_PX = 80

// Follow the output until the user scrolls up, and again once they are back at the
// bottom. `messages` gets a new identity on every smoother tick (~60 Hz), so pinning
// scrollTop regardless would yank them back on the next frame. `deps` are what grows
// the thread.
export function useFollowOutput(deps) {
  const scrollRef = useRef(null)
  const [atBottom, setAtBottom] = useState(true)
  const lastTop = useRef(0)
  const onScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const near = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_BOTTOM_PX
    const up = el.scrollTop < lastTop.current
    lastTop.current = el.scrollTop
    // A picture that has just loaded pushes the bottom away. That is not leaving it.
    setAtBottom((was) => near || (was && !up))
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el && atBottom) el.scrollTop = el.scrollHeight
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, atBottom])

  // Things change size on their own too: a picture loading, a popup opening above the
  // composer, a window being resized. Someone following the output stays with it.
  const following = useRef(atBottom)
  following.current = atBottom
  useEffect(() => {
    const el = scrollRef.current
    if (!el) return undefined
    const stay = new ResizeObserver(() => {
      if (following.current) el.scrollTop = el.scrollHeight
    })
    stay.observe(el)
    if (el.firstElementChild) stay.observe(el.firstElementChild)
    return () => stay.disconnect()
  }, [])

  const jumpToLatest = useCallback(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
    setAtBottom(true)
  }, [])

  return { scrollRef, atBottom, onScroll, jumpToLatest }
}
