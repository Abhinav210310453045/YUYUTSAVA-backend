import { useSyncExternalStore } from 'react'
import { getPair, presets, setPair, subscribe } from '../lib/themeStore'

// The colour pair in use, kept in step across every control and window.
export function useTheme() {
  const pair = useSyncExternalStore(subscribe, getPair)
  return { pair, setPair, presets }
}
