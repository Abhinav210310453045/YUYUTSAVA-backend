import React, { useState } from 'react'
import { continueBackgroundTask } from '../../api/client'
import { useModelOptions } from '../../hooks/useModelOptions'
import ModelOptions from '../models/ModelOptions'
import { Alert, Tile } from '../ui'

// A task that stopped because its model didn't answer. It carries on from where it
// stopped, so nothing it finished is done again, and on another model if you pick one.
export default function ContinueTask({ task }) {
  const options = useModelOptions(true)
  const [listing, setListing] = useState(false)
  const [asked, setAsked] = useState(false)
  const [problem, setProblem] = useState(false)
  const working = options.find((model) => model.ok)

  const carryOn = (model) => {
    setProblem(false)
    setAsked(true)
    // It leaves this view by itself: the daemon says the task is running.
    continueBackgroundTask(task.task_id, model?.ref).catch(() => {
      setAsked(false)
      setProblem(true)
    })
  }

  return (
    <div className="tasks__block">
      <Alert title="This task could not finish.">{task.error || task.summary}</Alert>
      <div className="tasks__actions tasks__continue">
        {working && (
          <Tile size="s" variant="primary" disabled={asked} onClick={() => carryOn(working)}>
            Continue with {working.label}
          </Tile>
        )}
        <Tile
          size="s"
          variant={working ? 'tile' : 'primary'}
          disabled={asked}
          onClick={() => carryOn()}
        >
          Try again
        </Tile>
        {options.length > 1 && (
          <Tile size="s" aria-expanded={listing} onClick={() => setListing((on) => !on)}>
            Other models
          </Tile>
        )}
      </div>
      {listing && <ModelOptions models={options} onPick={carryOn} />}
      <p className="tasks__meta">It carries on from where it stopped.</p>
      {problem && (
        <Alert title="It could not be continued.">Open its chat and ask for it again.</Alert>
      )}
    </div>
  )
}
