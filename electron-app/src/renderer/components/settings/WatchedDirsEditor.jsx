import React, { useEffect, useState } from 'react'
import { Plus } from '@phosphor-icons/react'
import { Alert, Field, Setting, Tile } from '../ui'

const lastPart = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path

export default function WatchedDirsEditor() {
  const [roots, setRoots] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    window.electronAPI
      ?.getDaemonConfig('events')
      .then((cfg) => {
        setRoots(cfg?.sources?.fs?.params?.roots || [])
        setError(null)
      })
      .catch((e) => setError(e?.body?.message || e?.message || 'They could not be loaded.'))
      .finally(() => setLoading(false))
  }, [])

  // Add and remove both answer with the new list.
  async function change(call) {
    setBusy(true)
    try {
      const res = await call()
      if (res) setRoots(res.roots || [])
      setError(null)
    } catch (e) {
      setError(e?.body?.message || e?.message || 'That did not work.')
    } finally {
      setBusy(false)
    }
  }

  const add = () =>
    change(async () => {
      const path = await window.electronAPI?.pickDirectory()
      return path ? window.electronAPI?.addWatchedDir(path) : null
    })

  return (
    <Setting title="Watched folders" about="New files here can start work on their own.">
      {loading && <p className="settings__note">Loading</p>}
      {error && <Alert title="Watched folders could not change.">{error}</Alert>}
      {!loading && roots.length === 0 && <p className="settings__note">No folders yet.</p>}
      {roots.map((path) => (
        <Field key={path} label={lastPart(path)} hint={path}>
          <Tile
            size="s"
            disabled={busy}
            onClick={() => change(() => window.electronAPI?.removeWatchedDir(path))}
          >
            Remove
          </Tile>
        </Field>
      ))}
      <div>
        <Tile size="s" disabled={busy} onClick={add}>
          <Plus aria-hidden />
          Add a folder
        </Tile>
      </div>
    </Setting>
  )
}
