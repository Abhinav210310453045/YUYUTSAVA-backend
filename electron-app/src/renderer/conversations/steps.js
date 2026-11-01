// The agent's list of steps for a turn, from its `write_todos` calls. A step is
// done, in hand, or still to do.

const STATES = { completed: 'done', in_progress: 'current' }

export const TODO_TOOL = 'write_todos'

export const stepsOf = (args) =>
  (Array.isArray(args?.todos) ? args.todos : []).map((step) => ({
    text: String(step?.content ?? step ?? ''),
    state: STATES[step?.status] || 'todo',
  }))

// How far along it is, and what it is on now: the step in hand, else the next.
export function stepProgress(steps) {
  const done = steps.filter((step) => step.state === 'done').length
  const current = steps.find((step) => step.state !== 'done' && step.state !== 'todo')
  const next = current || steps.find((step) => step.state === 'todo') || steps[steps.length - 1]
  return { done, total: steps.length, now: next?.text || '' }
}
