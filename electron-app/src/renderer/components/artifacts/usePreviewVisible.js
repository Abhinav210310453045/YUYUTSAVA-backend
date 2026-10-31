import { useEffect, useState } from 'react'
import { createSlots } from './liveSlots'

const MAX_LIVE = 12
// Starts a preview a little before it scrolls into view.
const NEARBY = '200px'
const slots = createSlots(MAX_LIVE)

function watch(element, onChange) {
  const observer = new IntersectionObserver(([entry]) => onChange(entry.isIntersecting), {
    rootMargin: NEARBY,
  })
  observer.observe(element)
  return () => observer.disconnect()
}

// Whether this live preview may run: it's near the screen and holds a slot.
export function useLiveSlot(ref) {
  const [live, setLive] = useState(false)
  useEffect(() => {
    if (!ref.current) return undefined
    let held = false
    const grant = () => {
      held = true
      setLive(true)
    }
    const leave = () => {
      slots.release(grant, held)
      held = false
      setLive(false)
    }
    const stop = watch(ref.current, (visible) => (visible ? slots.claim(grant) : leave()))
    return () => {
      stop()
      leave()
    }
  }, [ref])
  return live
}

// Whether this has ever been near the screen, for work worth doing once.
export function useSeen(ref) {
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    if (!ref.current) return undefined
    return watch(ref.current, (visible) => visible && setSeen(true))
  }, [ref])
  return seen
}
