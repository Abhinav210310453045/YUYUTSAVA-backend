import React, { useState, useEffect, useCallback } from 'react'
import {
  getSetupState,
  moveSettingsTo,
  runSetupCheck,
  startSetupService,
  startDockerEngine,
} from '../../api/setup'
import { Alert, Field, Setting, Tile } from '../ui'

// Does this part of the setup actually work, and can it be made to?
//
// These are for running YUYUTSAVA as a server, and nothing on this computer needs
// them. The Settings form renders every setting from the daemon's catalog, but a
// form cannot say whether what is in it works: a Postgres DSN looks the same
// whether or not the container is running.
//
// Nothing here runs on its own. Checks and starts happen when asked for, the
// exact command is shown before it runs, and a failure is a problem and a fix,
// never a stack trace. It is the same catalog, the same probes and the same
// compose commands `yuyutsava setup` uses in a terminal.

const ABOUT = 'YUYUTSAVA works without these. They are for running it as a server.'

const sentence = (text = '') => text.charAt(0).toUpperCase() + text.slice(1)

function Result({ check }) {
  if (!check) return null
  if (check.ok) {
    return (
      <p className="settings__note">
        {sentence(check.name)} is working{check.note ? `: ${check.note}` : '.'}
      </p>
    )
  }
  return (
    <Alert
      title={`${sentence(check.name)} is not working${check.problem ? `: ${check.problem}` : '.'}`}
    >
      {check.fix}
    </Alert>
  )
}

function Button({ onClick, busy, children, title }) {
  return (
    <Tile size="s" onClick={onClick} disabled={busy} title={title}>
      {busy ? 'Working' : children}
    </Tile>
  )
}

function Service({ service, onStarted }) {
  const [check, setCheck] = useState(null)
  const [busy, setBusy] = useState('')
  // The command is shown before anything runs it, so "Start" is a decision and
  // not a surprise — the same bargain the terminal wizard makes.
  const [confirming, setConfirming] = useState(false)

  const probe = async () => {
    setBusy('check')
    try {
      setCheck(await runSetupCheck(service.name))
    } catch (e) {
      setCheck({ name: service.name, ok: false, problem: String(e.message || e), fix: '' })
    } finally {
      setBusy('')
    }
  }

  const start = async () => {
    setConfirming(false)
    setBusy('start')
    try {
      const result = await startSetupService(service.name)
      setCheck(result)
      if (result.ok) onStarted?.()
    } catch (e) {
      setCheck({ name: service.name, ok: false, problem: String(e.message || e), fix: '' })
    } finally {
      setBusy('')
    }
  }

  return (
    <>
      <Field
        label={sentence(service.name)}
        hint={`${sentence(service.purpose)}.`}
        title={service.needed_by?.join(', ')}
      >
        <div className="settings__acts">
          <Button onClick={probe} busy={busy === 'check'}>
            Check
          </Button>
          <Button onClick={() => setConfirming(true)} busy={busy === 'start'}>
            Start
          </Button>
        </div>
      </Field>
      {confirming && (
        <div className="settings__confirm">
          <p>This will run:</p>
          <code className="settings__mono">{service.command}</code>
          <div className="settings__acts">
            <Button onClick={start}>Run it</Button>
            <Button onClick={() => setConfirming(false)}>Cancel</Button>
          </div>
        </div>
      )}
      <Result check={check} />
    </>
  )
}

function WhereSettingsLive({ source, onMoved }) {
  const [busy, setBusy] = useState(false)
  if (!source) return null
  const other = source.active.kind === 'settings' ? 'env' : 'settings'
  const otherPath = source.choices.find((one) => one.kind === other)?.path

  const move = async () => {
    setBusy(true)
    try {
      await moveSettingsTo(other)
      onMoved?.()
    } finally {
      setBusy(false)
    }
  }

  return (
    <Setting title="Where settings are kept" about="The file YUYUTSAVA reads when it starts.">
      <code className="settings__mono">{source.active.path}</code>
      {source.overlapping?.length > 0 && (
        <Alert title={`${source.overlapping.join(', ')} are set in both files.`}>
          The one above wins, and the others are ignored.
        </Alert>
      )}
      {otherPath && (
        <div>
          <Button onClick={move} busy={busy} title={otherPath}>
            Move them to {other === 'settings' ? 'settings.toml' : '.env'}
          </Button>
        </div>
      )}
    </Setting>
  )
}

export default function SetupStatus() {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setState(await getSetupState())
      setError('')
    } catch (e) {
      setError(String(e.message || e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const launch = async () => {
    setBusy(true)
    try {
      await startDockerEngine()
      await load()
    } finally {
      setBusy(false)
    }
  }

  if (error) {
    return (
      <Setting title="For servers" about={ABOUT}>
        <Alert title="The background service did not answer.">
          Start it above, or run <code>yuyutsava config check</code> in a terminal.
        </Alert>
      </Setting>
    )
  }
  if (!state) return null

  return (
    <>
      <WhereSettingsLive source={state.source} onMoved={load} />
      <Setting title="For servers" about={ABOUT}>
        <Field label="Docker">
          <div className="settings__acts">
            {!state.engine.ok && state.engine_launch_command && (
              <Button onClick={launch} busy={busy} title={state.engine_launch_command}>
                Start Docker Desktop
              </Button>
            )}
            <Button onClick={load}>Check again</Button>
          </div>
        </Field>
        {!state.engine.ok && (
          <p className="settings__note">Docker isn’t running. Only the services below need it.</p>
        )}
        {state.services.map((service) => (
          <Service key={service.name} service={service} onStarted={load} />
        ))}
      </Setting>
    </>
  )
}
