import { describe, expect, it } from 'vitest'
import { createSlots } from './liveSlots'

const claimant = () => {
  const seat = { live: 0 }
  seat.grant = () => {
    seat.live += 1
  }
  return seat
}

describe('createSlots', () => {
  it('never lets more than the limit in', () => {
    const slots = createSlots(2)
    const [a, b, c] = [claimant(), claimant(), claimant()]
    for (const seat of [a, b, c]) slots.claim(seat.grant)
    expect([a.live, b.live, c.live]).toEqual([1, 1, 0])
  })

  it('hands a freed slot to the next in line', () => {
    const slots = createSlots(1)
    const [a, b] = [claimant(), claimant()]
    slots.claim(a.grant)
    slots.claim(b.grant)
    slots.release(a.grant, true)
    expect(b.live).toBe(1)
  })

  it('takes one out of the line without freeing a slot', () => {
    const slots = createSlots(1)
    const [a, b, c] = [claimant(), claimant(), claimant()]
    slots.claim(a.grant)
    slots.claim(b.grant)
    slots.release(b.grant, false)
    slots.claim(c.grant)
    expect([b.live, c.live]).toEqual([0, 0])
    slots.release(a.grant, true)
    expect([b.live, c.live]).toEqual([0, 1])
  })
})
