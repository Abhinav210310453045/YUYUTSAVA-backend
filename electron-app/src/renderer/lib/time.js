const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

// "5 min ago", from a number of seconds.
export function ago(seconds) {
  const s = Math.max(0, seconds)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${plural(Math.floor(s / 3600), 'hour')} ago`
  return `${plural(Math.floor(s / 86400), 'day')} ago`
}

// The same, for a moment in unix seconds. Empty for one nobody recorded.
export const agoFrom = (unixSeconds) => (unixSeconds ? ago(Date.now() / 1000 - unixSeconds) : '')
