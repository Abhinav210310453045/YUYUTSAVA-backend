// A permission question from the gateway, in terms the card can draw. Everything
// it says was written by the daemon, hidden characters already spelled out.

export const isPermission = (ask) => ask?.interrupt_value?.type === 'permission'

// What a remembered answer would allow, in the daemon's own words.
export const coversOf = (iv) => (iv.choices || []).find((c) => c.covers)?.covers || ''

// The other tools of an MCP server that can be allowed along with the one asked
// about. One the server says can delete is left out of "all": it has to be ticked.
export function toolGroups(iv) {
  const tools = iv.server_tools || []
  const reading = tools.filter((t) => t.read_only && !t.deletes).map((t) => t.name)
  const all = tools.filter((t) => !t.deletes).map((t) => t.name)
  const groups = [{ value: 'one', label: 'Only this tool', tools: [] }]
  if (reading.length > 1) {
    groups.push({ value: 'read', label: `Its ${reading.length} reading tools`, tools: reading })
  }
  if (all.length > reading.length && all.length > 1) {
    groups.push({ value: 'all', label: `All ${all.length} that don't delete`, tools: all })
  }
  if (tools.length > 1) groups.push({ value: 'some', label: 'Let me choose', tools: null })
  return groups
}

// The server's own name for the tool the question is about. Every yes includes it.
export const askedTool = (iv) => (iv.tool || '').split('__').slice(1).join('__')

// What was asked for ahead of time, and what is ticked to begin with: everything
// but the ones with a warning.
export const itemsOf = (iv) => iv.items || []
export const tickedFirst = (iv) =>
  itemsOf(iv)
    .filter((i) => !i.warning)
    .map((i) => i.id)

// The reply for a button. A plain word, unless something was picked.
export function replyFor(answer, pick) {
  if (answer === 'approve' || answer === 'reject' || !pick?.length) return answer
  return JSON.stringify({ answer, pick })
}
