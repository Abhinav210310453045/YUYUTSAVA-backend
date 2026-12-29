// A model that didn't answer, as the daemon reports it (`llm/desk.Case.wire`): what to
// show and what each button sends. The turn is still running behind it, so every frame
// says how things stand now, and `over` takes the prompt away.

// What the user can say. Pinned to the daemon's by
// test/daemon/web/test_model_trouble_ui_contract.py.
export const ANSWERS = Object.freeze(['use', 'keep', 'stop'])

export const isOver = (trouble) => !trouble || trouble.state === 'over'

// The model to offer first, and the rest behind "Other models".
export function offers(trouble) {
  const [first = null, ...others] = trouble.suggestions || []
  return { first, others }
}

const secondsUntil = (epoch, now) => Math.max(1, Math.round(epoch - now / 1000))

// So pressing "Try again" is seen to have done something when the answer is the same.
function tried(tries) {
  if (!tries) return ''
  return `Tried ${tries === 1 ? 'again' : `${tries} more times`}, with the same result`
}

// What is happening with the model right now, in one line. `now` is in milliseconds.
export function progress(trouble, now) {
  const { label } = trouble.model
  if (trouble.state === 'switching') return `Asking ${label}`
  if (trouble.trying) return `Trying ${label} again`
  if (trouble.next_try == null) return tried(trouble.tries)
  const seconds = secondsUntil(trouble.next_try, now)
  const wait = `Trying ${label} again in ${seconds} ${seconds === 1 ? 'second' : 'seconds'}`
  return trouble.tries ? `${wait}, try ${trouble.tries + 1}` : wait
}
