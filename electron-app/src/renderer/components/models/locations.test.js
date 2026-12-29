import { describe, expect, it } from 'vitest'
import { OTHER, isListed, locationField, locationLabel, locationOptions } from './locations'

const field = {
  name: 'location',
  choices: [
    { value: 'global', label: 'Global', hint: 'the most models' },
    { value: 'us', label: 'United States', hint: '' },
  ],
  other: 'A single region',
}

describe('where a Google model runs', () => {
  it('is asked the way the catalog says', () => {
    const catalog = [
      { type: 'groq', settings: [] },
      { type: 'vertex', settings: [{ name: 'project' }, field] },
    ]
    expect(locationField(catalog)).toBe(field)
    expect(locationField([])).toBeUndefined()
  })

  it('offers the places by name, then any region', () => {
    expect(locationOptions(field, 'Same as vertex').map((o) => [o.value, o.label])).toEqual([
      ['', 'Same as vertex'],
      ['global', 'Global, the most models'],
      ['us', 'United States'],
      [OTHER, 'A single region'],
    ])
    expect(locationOptions(field)[0].value).toBe('global')
  })

  it('knows a typed region from a listed place', () => {
    expect([isListed(field, 'us'), isListed(field, ''), isListed(field, 'asia-south1')]).toEqual([
      true,
      true,
      false,
    ])
    expect([locationLabel(field, 'us'), locationLabel(field, 'asia-south1')]).toEqual([
      'United States',
      'asia-south1',
    ])
  })
})
