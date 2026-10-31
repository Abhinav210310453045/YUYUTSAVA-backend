import React from 'react'
import { CaretLeft } from '@phosphor-icons/react'
import { useNav } from '../../nav/NavProvider'
import { Tile } from '../ui'

// Pops the ACTIVE TAB's stack: back never jumps between tabs, so it's disabled at
// a tab's home view rather than teleporting you somewhere else. Bare in the top
// bar; `labelled` where a word reads better than a lone arrow.
export default function BackButton({ variant = 'icon', label = 'Back', title }) {
  const { canGoBack, pop } = useNav()
  const tip = title || `${label} (⌘[)`
  const labelled = variant === 'labelled'
  return (
    <Tile
      variant={labelled ? 'tile' : 'quiet'}
      size="s"
      square={!labelled}
      onClick={pop}
      disabled={!canGoBack}
      title={tip}
      aria-label={tip}
    >
      <CaretLeft aria-hidden />
      {labelled && label}
    </Tile>
  )
}
