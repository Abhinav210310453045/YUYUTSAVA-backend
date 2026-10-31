import React from 'react'
import { useProfile } from '../../hooks/useProfile'
import { Tile } from '../ui'

function greeting(hour) {
  if (hour < 12) return 'morning'
  return hour < 18 ? 'afternoon' : 'evening'
}

export function ChatHello({ headline }) {
  const { name } = useProfile()
  return (
    <div className="chat-hello chat__column">
      <h1>
        Good {greeting(new Date().getHours())}, {name}
      </h1>
      <p>{headline}</p>
    </div>
  )
}

export function ChatStarters({ starters, onPick }) {
  if (!starters?.length) return null
  return (
    <div className="chat-starters chat__column">
      {starters.map((text) => (
        <Tile key={text} size="s" onClick={() => onPick(text)}>
          {text}
        </Tile>
      ))}
    </div>
  )
}
