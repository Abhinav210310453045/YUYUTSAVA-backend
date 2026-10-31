import React, { useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import { isHousekeeping, summarize } from '../../conversations/toolLabels'

export function Working({ label = 'Working' }) {
  return (
    <div className="work">
      <i aria-hidden />
      <span>{label}</span>
    </div>
  )
}

// A turn's tool calls, folded into one line of plain words. The real tool names and
// results are one click away, for whoever wants them.
export default function ActivityGroup({ steps, live }) {
  const [open, setOpen] = useState(false)
  if (steps.length === 0) return live ? <Working /> : null
  const last = steps[steps.length - 1]
  const worked = steps.filter((s) => !isHousekeeping(s.name))
  return (
    <div className="activity" data-open={open}>
      {live ? (
        <Working label={last.live} />
      ) : (
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          <CaretRight aria-hidden />
          {summarize((worked.length ? worked : steps).map((s) => s.done))}
        </button>
      )}
      {!live && (
        <div className="activity__steps">
          <div>
            {steps.map((step, i) => (
              <div className="activity__step" key={i}>
                <span>{step.done}</span>
                <code title={step.text || step.result || undefined}>{step.text || step.name}</code>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
