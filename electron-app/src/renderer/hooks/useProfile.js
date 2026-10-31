import { useSyncExternalStore } from 'react'
import { getName, setName, subscribe } from '../lib/profileStore'

export function useProfile() {
  return { name: useSyncExternalStore(subscribe, getName), setName }
}
