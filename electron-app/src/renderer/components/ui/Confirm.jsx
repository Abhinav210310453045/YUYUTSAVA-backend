import React, { useState } from 'react'
import Dialog from './Dialog'
import Tile from './Tile'

// Asks before something that can't be undone. `onConfirm` may be async; if it fails
// the question stays, and says so.
export default function Confirm({ open, title, detail, action = 'Delete', onConfirm, onClose }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  const close = () => {
    setFailed(false)
    onClose()
  }

  async function confirm() {
    setBusy(true)
    setFailed(false)
    try {
      await onConfirm()
      onClose()
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onClose={close} label={title} className="ui-confirm">
      <h2>{title}</h2>
      {detail && <p>{detail}</p>}
      {failed && <p>It could not be deleted. Try again.</p>}
      <div className="ui-confirm__acts">
        <Tile variant="quiet" size="s" disabled={busy} onClick={close}>
          Keep
        </Tile>
        <Tile variant="primary" size="s" disabled={busy} onClick={confirm}>
          {action}
        </Tile>
      </div>
    </Dialog>
  )
}
