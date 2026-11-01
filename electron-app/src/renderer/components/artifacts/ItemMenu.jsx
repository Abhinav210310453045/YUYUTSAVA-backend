import React from 'react'
import { DotsThree } from '@phosphor-icons/react'
import { Menu } from '../ui'

// The dots on something on the Artifacts page, and what they open. `menu` comes from
// the tile or row around it, so a right-click anywhere on that opens the same list.
export default function ItemMenu({ item, menu, onOpen, onDelete }) {
  const items = [
    { id: 'open', label: 'Open', letter: 'O', onPick: () => onOpen(item) },
    { id: 'delete', label: 'Delete', letter: 'D', danger: true, onPick: () => onDelete(item) },
  ]
  return (
    <>
      <button
        type="button"
        className="art__more"
        aria-label={`More for ${item.title}`}
        onClick={menu.open}
      >
        <DotsThree weight="bold" aria-hidden />
      </button>
      <Menu at={menu.at} onClose={menu.close} items={items} label={`Actions for ${item.title}`} />
    </>
  )
}
