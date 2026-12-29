import { useEffect, useState } from 'react'
import { fetchText } from '../api/client'
import { drawDiagram } from '../lib/diagram'
import { useTheme } from './useTheme'

// The diagram whose source is at `src`: `drawing` once drawn, or its `source` and the
// `problem` when it can't be, or `gone` when there is nothing there to read. Drawn again
// when the window's colours change.
export function useDiagram(src) {
  const { pair } = useTheme()
  const [state, setState] = useState({})

  useEffect(() => {
    let stale = false
    const show = (next) => !stale && setState(next)
    fetchText(src).then(
      (source) =>
        drawDiagram(source, pair).then(
          (drawing) => show({ drawing }),
          (problem) => show({ source, problem }),
        ),
      () => show({ gone: true }),
    )
    return () => {
      stale = true
    }
  }, [src, pair])

  return state
}
