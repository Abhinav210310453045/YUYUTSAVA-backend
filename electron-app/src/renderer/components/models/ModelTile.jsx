import React, { useCallback, useEffect, useState } from 'react'
import { Check } from '@phosphor-icons/react'
import { getSessionModels, modelChoices, modelLabel, setSessionModels } from '../../api/models'
import { useModels } from '../../hooks/useModels'
import { Popover, Tile } from '../ui'

// Which model this chat runs on, by name. A change applies from the next message,
// never mid-turn, and is kept with the chat, so it stays when the chat is resumed
// here or in the terminal. After a change, if helpers still run on another model,
// one line offers to move them too.
export default function ModelTile({ sessionId }) {
  const { status } = useModels()
  const [mine, setMine] = useState(null) // GET /models/sessions/{id}
  const [open, setOpen] = useState(false)
  const [nudge, setNudge] = useState(null) // { model, behind }
  const [problem, setProblem] = useState('')
  const close = useCallback(() => setOpen(false), [])

  useEffect(() => {
    if (!sessionId || !status?.configured) return
    getSessionModels(sessionId)
      .then(setMine)
      .catch(() => setMine(null))
  }, [sessionId, status])

  if (!status?.configured) return null
  // Until the chat has connected, it will run on the default: show that, so the
  // box doesn't change shape as it connects.
  const effective = mine?.effective || status.default

  async function choose(model) {
    setProblem('')
    setNudge(null)
    try {
      const next = await setSessionModels(sessionId, model, mine.subagents)
      setMine(next)
      const helpers =
        next.subagents['*'] || status.tasks.find((t) => t.name === 'subagent')?.reference
      if (model && helpers && helpers !== next.effective) {
        setNudge({ model: next.effective, behind: helpers })
      } else {
        setOpen(false)
      }
    } catch (e) {
      setProblem(e.message)
    }
  }

  async function moveHelpers() {
    setMine(await setSessionModels(sessionId, mine.model, { '*': nudge.model }))
    setNudge(null)
    setOpen(false)
  }

  return (
    <span className="ui-anchor">
      <Tile
        size="s"
        disabled={!mine}
        title="The model this chat runs on"
        onClick={() => setOpen((o) => !o)}
      >
        {modelLabel(effective)}
      </Tile>
      <Popover open={open} onClose={close} align="right">
        <h3>This chat runs on</h3>
        <div className="ui-pop__hint">A change applies from your next message.</div>
        {modelChoices(status).map((ref) => (
          <button key={ref} type="button" className="ui-opt" onClick={() => choose(ref)}>
            {modelLabel(ref)}
            {ref === effective && (
              <em>
                <Check aria-hidden />
              </em>
            )}
          </button>
        ))}
        {mine?.model && (
          <>
            <hr />
            <button type="button" className="ui-opt" onClick={() => choose('')}>
              Use my default
            </button>
          </>
        )}
        {nudge && (
          <>
            <hr />
            <div className="ui-pop__hint">Helpers still use {modelLabel(nudge.behind)}.</div>
            <button type="button" className="ui-opt" onClick={moveHelpers}>
              Move them too
            </button>
          </>
        )}
        {problem && <div className="ui-pop__hint">{problem}</div>}
      </Popover>
    </span>
  )
}
