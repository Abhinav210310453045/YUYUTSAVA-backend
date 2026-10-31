import React from 'react'
import { Plus } from '@phosphor-icons/react'
import { Tile } from '../ui'

export default function NewSessionButton({ onClick, title = 'Start a new chat' }) {
  return (
    <Tile size="s" onClick={onClick} title={title}>
      <Plus aria-hidden />
      New chat
    </Tile>
  )
}
