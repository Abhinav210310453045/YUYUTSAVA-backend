import { describe, expect, it } from 'vitest'
import { modelLabel } from './models'

describe('modelLabel', () => {
  it('is what people call the model', () => {
    expect(modelLabel('vertex/gemini-3.5-flash')).toBe('Gemini 3.5 Flash')
    expect(modelLabel('vertex/gemini-3.5-flash-lite')).toBe('Gemini 3.5 Flash Lite')
    expect(modelLabel('openai/gpt-oss-120b-maas@global')).toBe('GPT OSS 120B Maas')
  })

  it('handles a short name someone gave a model', () => {
    expect(modelLabel('flash')).toBe('Flash')
  })

  it('survives having nothing to show', () => {
    expect(modelLabel('')).toBe('')
    expect(modelLabel(undefined)).toBe('')
  })
})
