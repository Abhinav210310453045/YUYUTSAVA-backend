import { useEffect, useMemo, useState } from 'react'
import { getModelHealth, modelChoices, modelLabel } from '../api/models'
import { useModels } from './useModels'

// The models a picker offers, each with how it has done lately. That is asked for each
// time one opens: "worked 4 minutes ago" goes stale.
export function useModelOptions(open) {
  const { status } = useModels()
  const [health, setHealth] = useState([])
  useEffect(() => {
    if (!open) return undefined
    let stale = false
    getModelHealth()
      .then((rows) => !stale && setHealth(rows))
      .catch(() => {}) // an older daemon: the names are enough to choose by
    return () => {
      stale = true
    }
  }, [open])
  return useMemo(() => modelOptions(status, health), [status, health])
}

export function modelOptions(status, health) {
  const known = new Map(health.map((row) => [row.reference, row]))
  return modelChoices(status).map((ref) => ({
    ref,
    label: modelLabel(ref),
    note: known.get(ref)?.note || '',
    ok: !!known.get(ref)?.ok,
  }))
}
