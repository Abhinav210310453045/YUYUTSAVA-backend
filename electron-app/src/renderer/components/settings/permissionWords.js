// How the saved permissions are put into words on their page.

export const LEVELS = [
  { value: 'read_only', label: 'Read only', about: 'Changes nothing and runs nothing.' },
  { value: 'careful', label: 'Careful', about: 'Asks before every change and command.' },
  {
    value: 'standard',
    label: 'Standard',
    about: 'Works in your project. Asks before deleting, and before anything outside it.',
  },
]

export const levelNamed = (value) => LEVELS.find((l) => l.value === value) || LEVELS[2]

const folderName = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path

export function fileTitle(file, project) {
  if (file.scope === 'everywhere') return 'Everywhere'
  if (file.scope === 'chat') return 'One chat'
  return file.about === project ? 'This project' : folderName(file.about)
}

const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1)

export const ruleLabel = (rule) =>
  rule.decision === 'deny' ? `Never ${rule.says}` : capital(rule.says)

export const folderLabel = (folder) =>
  `${folder.change ? 'Read and change' : 'Read'} files in ${folder.path}`

// This project first, then everywhere, other projects, and single chats last.
export function inOrder(files, project) {
  const rank = (f) =>
    f.scope === 'project' && f.about === project
      ? 0
      : ['everywhere', 'project', 'chat'].indexOf(f.scope) + 1
  return [...files].sort((a, b) => rank(a) - rank(b))
}
