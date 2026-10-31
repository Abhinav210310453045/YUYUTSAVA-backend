import { useCallback, useEffect, useState } from 'react'
import { clamp } from '../../lib/resize'

const KEY = 'ui_shell'
// Under this the sidebar's labels would squeeze the page they sit beside.
const NARROW = '(max-width: 1100px)'
const DOCK_DEFAULT = 260
const DOCK_MIN = 120

function load() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || {}
  } catch {
    return {}
  }
}

// The dock may take at most this much, so the page it sits under stays usable.
export const dockLimit = () => Math.round(window.innerHeight * 0.4)
export const fitDock = (height) => clamp(height, DOCK_MIN, dockLimit())

// How the frame is arranged, remembered across launches: whether the sidebar is
// folded, and whether the bottom panel is open, on which tab and how tall.
export function useShellLayout() {
  const [state, setState] = useState(() => ({
    rail: false,
    dockOpen: false,
    dockTab: 'activity',
    dockHeight: DOCK_DEFAULT,
    ...load(),
  }))
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW).matches)

  useEffect(() => {
    const query = window.matchMedia(NARROW)
    const onChange = (e) => setNarrow(e.matches)
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(state))
    } catch {
      // It just won't be remembered.
    }
  }, [state])

  const patch = useCallback((changes) => setState((s) => ({ ...s, ...changes })), [])
  const toggleRail = useCallback(() => setState((s) => ({ ...s, rail: !s.rail })), [])
  const toggleDock = useCallback(() => setState((s) => ({ ...s, dockOpen: !s.dockOpen })), [])
  const showDockTab = useCallback((tab) => patch({ dockOpen: true, dockTab: tab }), [patch])

  return {
    ...state,
    rail: state.rail || narrow,
    toggleRail,
    toggleDock,
    showDockTab,
    setDockHeight: useCallback((dockHeight) => patch({ dockHeight }), [patch]),
  }
}
