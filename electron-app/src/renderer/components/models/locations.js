// The places a Google model can run, as GET /models/catalog lists them.

// The picker's own value for "let me type one"; never sent to the daemon.
export const OTHER = '\u2026'

export const locationField = (catalog) =>
  catalog.find((form) => form.type === 'vertex')?.settings.find((s) => s.name === 'location')

export const isListed = (field, value) => !value || field.choices.some((c) => c.value === value)

export const locationOptions = (field, unset = '') => [
  ...(unset ? [{ value: '', label: unset }] : []),
  ...field.choices.map(({ value, label, hint }) => ({
    value,
    label: hint ? `${label}, ${hint}` : label,
  })),
  { value: OTHER, label: field.other },
]

export const locationLabel = (field, value) =>
  field?.choices.find((c) => c.value === value)?.label || value
