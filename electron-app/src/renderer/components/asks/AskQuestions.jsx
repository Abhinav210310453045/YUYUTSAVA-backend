import React, { useMemo, useState } from 'react'
import { Tile } from '../ui'
import {
  answerText,
  blankAnswers,
  composeAnswer,
  firstUnanswered,
  pick,
  questionsOf,
  typeIn,
} from './askAnswers'

function Option({ number, option, chosen, multi, disabled, onPick }) {
  return (
    <button
      type="button"
      className="ask-form__option"
      role={multi ? 'checkbox' : 'radio'}
      aria-checked={chosen}
      disabled={disabled}
      onClick={onPick}
    >
      <kbd>{number}</kbd>
      <span>
        <b>{option.label}</b>
        {option.description && <small>{option.description}</small>}
      </span>
    </button>
  )
}

// Asks the agent's questions: one at a time, or as tabs when it asked several. Any
// question can be answered in your own words.
export default function AskQuestions({ ask, answering = false, onAnswer }) {
  const questions = useMemo(() => questionsOf(ask), [ask])
  const [answers, setAnswers] = useState(() => blankAnswers(questions))
  const [tab, setTab] = useState(0)
  const question = questions[tab]
  const answer = answers[tab]
  const options = question.options || []
  const multi = !!question.multi_select
  const several = questions.length > 1

  const change = (next) => setAnswers((all) => all.map((a, i) => (i === tab ? next : a)))
  const choose = (label) => change(pick(answer, label, multi))
  const next = firstUnanswered(answers)
  const later = several && next !== -1 && next !== tab
  const ready = several ? firstUnanswered(answers) === -1 : !!answerText(answer)
  const send = () => !answering && ready && onAnswer?.(ask, composeAnswer(questions, answers))
  const advance = () => (later && answerText(answer) ? setTab(next) : send())

  const onKeyDown = (e) => {
    const typing = e.target.tagName === 'INPUT'
    // A focused button answers Enter itself: Skip must stay Skip.
    if (e.key === 'Enter' && e.target.tagName !== 'BUTTON') {
      e.preventDefault()
      advance()
    } else if (!typing && options[Number(e.key) - 1]) {
      choose(options[Number(e.key) - 1].label)
    }
  }

  return (
    <div className="ask-form" tabIndex={-1} onKeyDown={onKeyDown}>
      {several && (
        <div className="ask-form__tabs" role="tablist">
          {questions.map((q, i) => (
            <button
              key={i}
              type="button"
              role="tab"
              aria-selected={i === tab}
              data-done={!!answerText(answers[i])}
              onClick={() => setTab(i)}
            >
              {q.header || `Question ${i + 1}`}
            </button>
          ))}
          <span>
            {tab + 1} of {questions.length}
          </span>
        </div>
      )}
      <p className="selectable ask-form__question">{question.question}</p>
      {options.length > 0 && (
        <div className="ask-form__options" role={multi ? 'group' : 'radiogroup'}>
          {options.map((option, i) => (
            <Option
              key={option.label}
              number={i + 1}
              option={option}
              multi={multi}
              chosen={answer.picked.includes(option.label)}
              disabled={answering}
              onPick={() => choose(option.label)}
            />
          ))}
        </div>
      )}
      <input
        className="ui-input"
        aria-label="Your answer"
        placeholder={options.length ? 'Something else' : 'Type your answer'}
        value={answer.typed}
        disabled={answering}
        onChange={(e) => change(typeIn(answer, e.target.value, multi))}
      />
      <div className="ask-form__foot">
        <Tile
          variant="quiet"
          size="s"
          disabled={answering}
          onClick={() => onAnswer?.(ask, 'reject')}
        >
          Skip
        </Tile>
        <Tile
          variant="primary"
          size="s"
          disabled={answering || !answerText(answer)}
          onClick={advance}
        >
          {later ? 'Next' : 'Send answer'}
        </Tile>
      </div>
    </div>
  )
}
