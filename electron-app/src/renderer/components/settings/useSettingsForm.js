import { useEffect, useMemo, useRef, useState } from 'react'
import { getConfigSchema } from '../../api/client'
import { useViewState } from '../../nav/useViewState'
import { FALLBACK_SCHEMA } from './fallbackSchema'
import { changedKeys } from './tabs'

const SAVED_NOTE_MS = 4000

// The settings form, kept apart from how it is drawn: what's saved, what's been
// changed, and the background service that has to restart for most of it.
export function useSettingsForm() {
  // The edit buffer outlives navigation: stepping out to check something and
  // coming back must not silently discard half-made changes.
  const [settings, setSettings] = useViewState('settings', {})
  const [initial, setInitial] = useViewState('initial', {})
  const [schema, setSchema] = useState(null)
  const [loading, setLoading] = useState(true)
  const [saved, setSaved] = useState(false)
  const [daemonStatus, setDaemonStatus] = useState(null)
  const [daemonBusy, setDaemonBusy] = useState(false)
  const [reloadPrompt, setReloadPrompt] = useState(null) // { keys: [...], noResume: bool }

  const dirtyKeys = useMemo(() => changedKeys(settings, initial), [settings, initial])
  // Read by the load effect, which must refresh the baseline without stomping edits.
  const dirtyRef = useRef(false)
  dirtyRef.current = dirtyKeys.length > 0

  useEffect(() => {
    Promise.all([
      window.electronAPI?.getSettings() || Promise.resolve({}),
      window.electronAPI?.getDaemonStatus() || Promise.resolve(null),
      getConfigSchema().catch(() => FALLBACK_SCHEMA),
    ]).then(([s, status, sch]) => {
      if (!dirtyRef.current) setSettings(s || {})
      setInitial(s || {})
      setDaemonStatus(status)
      setSchema(sch && Array.isArray(sch.groups) && sch.groups.length ? sch : FALLBACK_SCHEMA)
      setLoading(false)
    })

    // Poll status so externally-started/stopped daemons reflect in the UI.
    const id = setInterval(async () => {
      const status = await window.electronAPI?.getDaemonStatus()
      if (status) setDaemonStatus(status)
    }, 3000)
    return () => clearInterval(id)
  }, [setInitial, setSettings])

  // key → reload_class / label lookups built from the active schema.
  const { reloadClassOf, labelOf } = useMemo(() => {
    const rc = new Map()
    const lb = new Map()
    for (const g of schema?.groups || []) {
      for (const v of g.vars) {
        rc.set(v.key, v.reload_class || 'restart_resume')
        lb.set(v.key, v.label || v.key)
      }
    }
    return {
      reloadClassOf: (k) => rc.get(k) || 'restart_resume',
      labelOf: (k) => lb.get(k) || k,
    }
  }, [schema])

  async function refreshStatus() {
    setDaemonStatus(await window.electronAPI?.getDaemonStatus())
  }

  function noteSaved() {
    setSaved(true)
    setTimeout(() => setSaved(false), SAVED_NOTE_MS)
  }

  function onChange(key, val) {
    setSettings((prev) => ({ ...prev, [key]: val }))
  }

  async function save() {
    // Only what changed: the rest may come from another file, or be a default.
    await window.electronAPI?.saveSettings(
      Object.fromEntries(dirtyKeys.map((key) => [key, settings[key] ?? ''])),
    )
    const restartKeys = dirtyKeys.filter((k) => reloadClassOf(k) !== 'hot')
    const noResume = restartKeys.some((k) => reloadClassOf(k) === 'restart_no_resume')
    setInitial({ ...settings }) // new baseline
    await refreshStatus()
    if (restartKeys.length && daemonStatus?.running)
      setReloadPrompt({ keys: restartKeys, noResume })
    else noteSaved()
  }

  function reset() {
    setSettings({ ...initial })
  }

  // Runs one of the service's lifecycle calls, then reads what it did.
  async function lifecycle(call, settleMs) {
    setDaemonBusy(true)
    await call?.()
    setTimeout(async () => {
      await refreshStatus()
      setDaemonBusy(false)
    }, settleMs)
  }

  async function applyReload() {
    setReloadPrompt(null)
    await lifecycle(window.electronAPI?.restartDaemon, 2500)
    noteSaved()
  }

  return {
    settings,
    schema,
    loading,
    saved,
    dirtyKeys,
    needsRestart: dirtyKeys.some((k) => reloadClassOf(k) !== 'hot'),
    labelOf,
    daemonStatus,
    daemonBusy,
    reloadPrompt,
    onChange,
    save,
    reset,
    applyReload,
    dismissReload: () => setReloadPrompt(null),
    startDaemon: () => lifecycle(window.electronAPI?.startDaemon, 1500),
    stopDaemon: () => lifecycle(window.electronAPI?.stopDaemon, 1500),
    restartDaemon: () => lifecycle(window.electronAPI?.restartDaemon, 2000),
  }
}
