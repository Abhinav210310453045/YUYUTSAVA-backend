// A question being answered, as pure functions: what was asked, what has been
// chosen so far, and the one string that goes back. An ask resolves to a single
// string on every surface, so the agent, the Inbox and a resume after a restart
// all treat a form's answer like any other.

// Asks raised before questions had a structure carry only `question` and `options`.
export function questionsOf(ask) {
  const iv = ask?.interrupt_value || {}
  if (iv.questions?.length) return iv.questions
  const options = (ask?.options || iv.options || []).map((label) => ({ label }))
  return [{ question: iv.question || ask?.body || '', options }]
}

export const blankAnswers = (questions) => questions.map(() => ({ picked: [], typed: '' }))

export function pick(answer, label, multi) {
  if (!multi) return { picked: [label], typed: '' }
  const on = answer.picked.includes(label)
  const picked = on ? answer.picked.filter((l) => l !== label) : [...answer.picked, label]
  return { ...answer, picked }
}

// Typing your own answer replaces a single choice, and adds to several.
export const typeIn = (answer, typed, multi) => ({ picked: multi ? answer.picked : [], typed })

export const answerText = ({ picked, typed }) =>
  [...picked, typed.trim()].filter(Boolean).join(', ')

const labelOf = (question) => question.header || question.question

// One line per question when there are several, the form the CLI uses too.
export function composeAnswer(questions, answers) {
  if (questions.length === 1) return answerText(answers[0])
  return questions
    .map((q, i) => `${labelOf(q)}: ${answerText(answers[i]) || 'no answer'}`)
    .join('\n')
}

export const firstUnanswered = (answers) => answers.findIndex((a) => !answerText(a))
