import { describe, expect, it } from 'vitest'
import { modelOptions } from './useModelOptions'

const status = {
  configured: true,
  models: [{ name: 'flash' }, { name: 'lite' }],
  default: 'flash',
  tasks: [{ name: 'chat', reference: 'vertex/gemini-3.1-pro' }],
}

describe('modelOptions', () => {
  it('says how each model has done lately', () => {
    const health = [
      { reference: 'flash', ok: true, refused: false, note: 'worked 4 minutes ago' },
      { reference: 'lite', ok: false, refused: true, note: "can't be used, tried just now" },
    ]
    expect(modelOptions(status, health)).toEqual([
      { ref: 'flash', label: 'Flash', note: 'worked 4 minutes ago', ok: true },
      { ref: 'lite', label: 'Lite', note: "can't be used, tried just now", ok: false },
      { ref: 'vertex/gemini-3.1-pro', label: 'Gemini 3.1 Pro', note: '', ok: false },
    ])
  })

  it('still offers them when nothing is known', () => {
    expect(modelOptions(status, []).map((model) => model.ref)).toHaveLength(3)
    expect(modelOptions(null, [])).toEqual([])
  })
})
