import { useSyncExternalStore } from 'react'
import { getPair, getTextScale, presets, setPair, setTextScale, subscribe } from '../lib/themeStore'

// The colour pair and text size in use, kept in step across every control and window.
export function useTheme() {
  const pair = useSyncExternalStore(subscribe, getPair)
  const textScale = useSyncExternalStore(subscribe, getTextScale)
  return { pair, setPair, presets, textScale, setTextScale }
}
