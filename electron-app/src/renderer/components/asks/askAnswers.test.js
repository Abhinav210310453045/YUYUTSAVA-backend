import { describe, expect, it } from 'vitest'
import {
  answerText,
  blankAnswers,
  composeAnswer,
  firstUnanswered,
  pick,
  questionsOf,
  typeIn,
} from './askAnswers'

const blank = { picked: [], typed: '' }

describe('questionsOf', () => {
  it('takes the questions as the agent wrote them', () => {
    const questions = [{ question: 'One?' }, { question: 'Two?' }]
    expect(questionsOf({ interrupt_value: { questions } })).toBe(questions)
  })

  it('reads an ask from before questions had a structure', () => {
    const [q] = questionsOf({
      options: ['Yes', 'No'],
      interrupt_value: { type: 'user_question', question: 'Sure?' },
    })
    expect(q.question).toBe('Sure?')
    expect(q.options).toEqual([{ label: 'Yes' }, { label: 'No' }])
  })

  it('falls back to the body, and to no options', () => {
    expect(questionsOf({ body: 'What now?' })[0]).toEqual({ question: 'What now?', options: [] })
  })
})

describe('choosing', () => {
  it('holds one choice, and swaps it', () => {
    const first = pick(blank, 'A', false)
    expect(first.picked).toEqual(['A'])
    expect(pick(first, 'B', false).picked).toEqual(['B'])
  })

  it('toggles several', () => {
    const both = pick(pick(blank, 'A', true), 'B', true)
    expect(both.picked).toEqual(['A', 'B'])
    expect(pick(both, 'A', true).picked).toEqual(['B'])
  })

  it('lets a typed answer replace a single choice, or add to several', () => {
    expect(typeIn({ picked: ['A'], typed: '' }, 'mine', false)).toEqual({
      picked: [],
      typed: 'mine',
    })
    expect(typeIn({ picked: ['A'], typed: '' }, 'mine', true).picked).toEqual(['A'])
  })

  it('drops the typed answer when a single choice is made', () => {
    expect(pick({ picked: [], typed: 'mine' }, 'A', false).typed).toBe('')
  })
})

describe('the answer that goes back', () => {
  it('is the choice alone for one question', () => {
    expect(composeAnswer([{ question: 'Q?' }], [{ picked: ['A'], typed: '' }])).toBe('A')
    expect(answerText({ picked: ['A', 'B'], typed: ' mine ' })).toBe('A, B, mine')
  })

  it('is a line per question, by header, when there are several', () => {
    const questions = [{ question: 'Which db?', header: 'Database' }, { question: 'Which port?' }]
    const answers = [
      { picked: ['Postgres'], typed: '' },
      { picked: [], typed: '5432' },
    ]
    expect(composeAnswer(questions, answers)).toBe('Database: Postgres\nWhich port?: 5432')
  })

  it('says so when one of several was left blank', () => {
    const questions = [{ question: 'One?' }, { question: 'Two?' }]
    expect(composeAnswer(questions, blankAnswers(questions))).toBe(
      'One?: no answer\nTwo?: no answer',
    )
  })

  it('finds what is still to answer', () => {
    expect(firstUnanswered([{ picked: ['A'], typed: '' }, blank])).toBe(1)
    expect(firstUnanswered([{ picked: ['A'], typed: '' }])).toBe(-1)
  })
})
