import React from 'react'
import Markdown from '../chat/Markdown'
import ThinkingLine from '../chat/ThinkingLine'
import { ToolStep } from '../chat/ToolRun'
import Working from '../chat/Working'
import { useTaskTranscript } from './useTaskTranscript'

// What a background task has said and done, as it happens: its result once it has
// one, then its own words and its tools in the order they came. `stalled`: its model
// isn't answering, which is said above this.
export default function TaskActivity({
  taskId,
  live,
  stalled = false,
  summary = '',
  showAnswer = true,
}) {
  const transcript = useTaskTranscript(taskId, live)
  if (!transcript) return <p className="tasks__empty">Loading its steps</p>
  const { steps, answer } = transcript
  const result = showAnswer ? answer || summary : ''
  return (
    <div className="task-activity">
      {result && (
        <div className="tasks__result">
          <Markdown>{result}</Markdown>
        </div>
      )}
      {steps.map((step, i) => {
        if (step.tool) return <ToolStep key={i} tool={step.tool} live={live} />
        if (step.thought) return <ThinkingLine key={i} thought={step.thought} />
        return (
          <div className="tasks__said" key={i}>
            <Markdown>{step.text}</Markdown>
          </div>
        )
      })}
      {live && !stalled && <Working />}
      {!live && !stalled && !result && steps.length === 0 && (
        <p className="tasks__empty">Its steps are no longer available.</p>
      )}
    </div>
  )
}
