import { useCallback, useRef } from 'react'
import { flushSync } from 'react-dom'

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

// The chat box's one move: from the middle of the home to the foot of the thread.
// Named only while it happens, because a view transition snapshots whatever is
// named, and this box has to keep working as itself the rest of the time. Runs the
// change directly whenever a transition can't: `run` always happens exactly once,
// though with a transition that is on a later frame, so nothing can wait on it here.
export function useGlide(enabled) {
  const ref = useRef(null)
  const glide = useCallback(
    (run) => {
      const box = ref.current
      if (!enabled || !box || !document.startViewTransition || reducedMotion()) {
        run()
        return
      }
      box.style.viewTransitionName = 'composer'
      const transition = document.startViewTransition(() => flushSync(run))
      const done = () => {
        box.style.viewTransitionName = ''
      }
      transition.ready.catch(done)
      transition.finished.catch(() => {}).finally(done)
    },
    [enabled],
  )
  return { ref, glide }
}
