// How Settings is laid out. The daemon's catalog names the groups; this file says
// which tab each lives on and how to say it to someone new. A group nobody has
// placed lands on System, so a new one can never go missing.
export const DEFAULT_TAB = 'general'

export const TABS = [
  { value: 'general', label: 'General', about: 'The basics.', groups: ['Notifications'] },
  {
    value: 'appearance',
    label: 'Appearance',
    about: 'Pick two colours. Everything else is worked out from them.',
  },
  {
    value: 'models',
    label: 'Models',
    about: 'Which AI does the work.',
    groups: ['Model Routing'],
  },
  {
    value: 'voice',
    label: 'Voice',
    about: 'Talk to YUYUTSAVA, and hear it answer.',
    groups: ['Voice'],
  },
  {
    value: 'agents',
    label: 'Agents & tools',
    about: 'What your agents can do.',
    groups: ['Search', 'Diagrams'],
  },
  {
    value: 'memory',
    label: 'Memory',
    about: 'What YUYUTSAVA remembers, and what it pays attention to.',
    groups: ['Memory & Embeddings', 'Context'],
  },
  {
    value: 'permissions',
    label: 'Permissions',
    about: 'What your agents may do without asking you.',
  },
  { value: 'usage', label: 'Usage', about: 'How much your agents have used.' },
  {
    value: 'system',
    label: 'System',
    about: 'For technical users. The defaults work for most people.',
  },
]

const HOMES = new Map(TABS.flatMap((tab) => (tab.groups || []).map((g) => [g, tab.value])))

export const tabOfGroup = (name) => HOMES.get(name) || 'system'

export const tabNamed = (value) => TABS.find((tab) => tab.value === value) || TABS[0]

// Fields that read better apart from the rest of their catalog group.
const CARVED = [
  {
    keys: ['YUYUTSAVA_ASYNC_SUBAGENTS'],
    tab: 'agents',
    title: 'Background tasks',
    about: 'Agents keep working while you do something else. Needs a restart to change.',
    field: { label: 'Run tasks in the background', help: '' },
  },
  {
    keys: ['WAKE_WORDS', 'WAKE_THRESHOLD'],
    tab: 'voice',
    title: 'Wake words',
    about: 'Say one of these to start talking.',
  },
]
const CARVED_KEYS = new Set(CARVED.flatMap((part) => part.keys))

// The catalog marks fine tuning most people never touch: one click away, in a popup.
const shown = (vars) => ({
  vars: vars.filter((v) => !v.advanced),
  more: vars.filter((v) => v.advanced),
})

// The order a tab lists its groups in, not the catalog's.
const byTabOrder = (groups) => (a, b) => groups.indexOf(a.name) - groups.indexOf(b.name)

// A tab's settings from the catalog, carved-out parts first.
export function sectionsFor(tab, groups = []) {
  const vars = groups.flatMap((group) => group.vars)
  const carved = CARVED.filter((part) => part.tab === tab).map((part) => ({
    title: part.title,
    about: part.about,
    carved: true,
    ...shown(vars.filter((v) => part.keys.includes(v.key)).map((v) => ({ ...v, ...part.field }))),
  }))
  const rest = groups
    .filter((group) => tabOfGroup(group.name) === tab)
    .sort(byTabOrder(tabNamed(tab).groups || []))
    .map((group) => ({
      title: group.title || group.name,
      about: group.about,
      ...shown(group.vars.filter((v) => !CARVED_KEYS.has(v.key))),
    }))
  return [...carved, ...rest].filter((section) => section.vars.length || section.more.length)
}

const ON = new Set(['1', 'true', 'yes', 'on'])

// Settings are text, and the backend takes several spellings of "on". Unset means
// the catalog's default.
export const isOn = (value, fallback = '') =>
  ON.has(
    String(value || fallback)
      .trim()
      .toLowerCase(),
  )

// Which saved settings differ from what's in the form.
export const changedKeys = (form, saved) =>
  Object.keys({ ...saved, ...form }).filter((key) => (form[key] ?? '') !== (saved[key] ?? ''))

export function unsavedLabel(count, needsRestart) {
  const changes = `${count} unsaved change${count === 1 ? '' : 's'}`
  return needsRestart ? `${changes}, needs a restart` : changes
}
