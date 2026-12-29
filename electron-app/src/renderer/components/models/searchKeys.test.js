import { describe, expect, it } from 'vitest'
import { searchKeys } from './searchKeys'

describe('the web search keys setup asks for', () => {
  it('are the secret fields of the Search group, and no others', () => {
    const schema = {
      groups: [
        { name: 'Storage', vars: [{ key: 'YUYUTSAVA_PG_DSN', secret: true }] },
        { name: 'Search', vars: [{ key: 'TAVILY_API_KEY', secret: true }, { key: 'LIMIT' }] },
      ],
    }
    expect(searchKeys(schema).map((field) => field.key)).toEqual(['TAVILY_API_KEY'])
  })

  it('are none when the catalog could not be read', () => {
    expect(searchKeys(null)).toEqual([])
  })
})
