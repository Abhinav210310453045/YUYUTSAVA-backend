// Live previews are real pages in frames, and dozens at once would stall the app.
// So a preview claims a slot, and one that scrolls away hands it to the next in line.
export function createSlots(max) {
  let used = 0
  const waiting = []
  return {
    claim(grant) {
      if (used < max) {
        used += 1
        grant()
      } else {
        waiting.push(grant)
      }
    },
    // `held` says it had a slot: one still in line just leaves the line.
    release(grant, held) {
      const place = waiting.indexOf(grant)
      if (place >= 0) waiting.splice(place, 1)
      if (!held) return
      used -= 1
      const next = waiting.shift()
      if (next) {
        used += 1
        next()
      }
    },
  }
}
