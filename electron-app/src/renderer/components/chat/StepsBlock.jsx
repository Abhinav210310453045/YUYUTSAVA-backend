import React, { useState } from 'react'
import { CaretRight, Check } from '@phosphor-icons/react'
import { stepProgress, stepsOf } from '../../conversations/steps'
import './toolBlock.css'

// The agent's list of steps: one line saying what it is on and how far along it is,
// opening to the whole list. It has no IN or OUT: the list is the point, and what the
// tool hands back is the same list, as raw data.
export default function StepsBlock({ tool }) {
  const [open, setOpen] = useState(false)
  const steps = stepsOf(tool.args)
  const { done, total, now } = stepProgress(steps)
  return (
    <div className="tool" data-open={open}>
      <button
        type="button"
        className="tool__row"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="tool__word">STEPS</span>
        <span className="tool__target">{now}</span>
        <span className="tool__outcome">
          {done} of {total}
        </span>
        <CaretRight aria-hidden />
      </button>
      {open && (
        <ol className="steps">
          {steps.map((step, i) => (
            <li key={i} data-state={step.state}>
              <span className="steps__mark" aria-hidden>
                {step.state === 'done' && <Check weight="bold" />}
              </span>
              <span>{step.text}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
