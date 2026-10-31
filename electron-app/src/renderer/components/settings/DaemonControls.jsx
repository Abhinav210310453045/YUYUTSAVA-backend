import React from 'react'
import { Field, Setting, Tile } from '../ui'
import { unsavedLabel } from './tabs'

// The background service's status and controls, and the bar that holds changes
// waiting to be saved or to take effect.

export function ServiceStatus({ status, busy, onStart, onStop, onRestart }) {
  return (
    <Setting title="Background service" about="The part of YUYUTSAVA that keeps running.">
      <Field label="Status" hint={`Port ${status?.port ?? '7654'}`}>
        <b className="settings__state">{status?.running ? 'Running' : 'Stopped'}</b>
      </Field>
      {status?.running ? (
        <Field label="Restart or stop it">
          <div className="settings__acts">
            <Tile size="s" disabled={busy} onClick={onRestart}>
              Restart
            </Tile>
            <Tile size="s" disabled={busy} onClick={onStop}>
              Stop
            </Tile>
          </div>
        </Field>
      ) : (
        <Field label="Start it">
          <Tile size="s" disabled={busy} onClick={onStart}>
            Start
          </Tile>
        </Field>
      )}
    </Setting>
  )
}

function restartWords({ keys, noResume }, labelOf) {
  const what = keys.map(labelOf).join(', ')
  const running = noResume
    ? 'Anything running will start again from the beginning.'
    : 'Anything running picks up where it left off.'
  return `Restart to use your changes to ${what}. ${running}`
}

// One place for all of it: changes to save, a restart they need, or that it's done.
export function SaveBar({ form }) {
  const { reloadPrompt, dirtyKeys, saved, daemonBusy } = form
  if (reloadPrompt) {
    return (
      <div className="savebar">
        <span>{restartWords(reloadPrompt, form.labelOf)}</span>
        <Tile variant="quiet" size="s" disabled={daemonBusy} onClick={form.dismissReload}>
          Later
        </Tile>
        <Tile variant="primary" size="s" disabled={daemonBusy} onClick={form.applyReload}>
          Restart now
        </Tile>
      </div>
    )
  }
  if (dirtyKeys.length) {
    return (
      <div className="savebar">
        <span>{unsavedLabel(dirtyKeys.length, form.needsRestart)}</span>
        <Tile variant="quiet" size="s" onClick={form.reset}>
          Reset
        </Tile>
        <Tile variant="primary" size="s" onClick={form.save}>
          Save
        </Tile>
      </div>
    )
  }
  if (saved) {
    return (
      <div className="savebar" role="status">
        <span>Saved</span>
      </div>
    )
  }
  return null
}
