import React, { useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import { foldRun } from '../../conversations/turns'
import { TODO_TOOL } from '../../conversations/steps'
import BackgroundBlock from '../tasks/BackgroundBlock'
import StepsBlock from './StepsBlock'
import ToolBlock from './ToolBlock'

// A tool's block, whichever kind of step it is.
export function ToolStep({ tool, ...rest }) {
  if (tool.name === TODO_TOOL) return <StepsBlock tool={tool} />
  const Block = tool.name === 'start_async_task' ? BackgroundBlock : ToolBlock
  return <Block tool={tool} {...rest} />
}

// Tools the agent used one after another. A long run keeps its latest on show,
// the same while it runs and after, so nothing jumps when the turn ends.
export default function ToolRun({ tools, live, onOpenTasks }) {
  const [all, setAll] = useState(false)
  const { earlier, recent } = foldRun(tools)
  const count = earlier.length
  return (
    <div className="tool-run">
      {count > 0 && !all && (
        <button type="button" className="tool-run__earlier" onClick={() => setAll(true)}>
          <CaretRight aria-hidden />
          {count} earlier {count === 1 ? 'step' : 'steps'}
        </button>
      )}
      {(all ? tools : recent).map((tool) => (
        <ToolStep key={tool.key} tool={tool} live={live} onOpenTasks={onOpenTasks} />
      ))}
    </div>
  )
}
