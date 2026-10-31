import React from 'react'

export default function Working({ label = 'Working' }) {
  return (
    <div className="work">
      <i aria-hidden />
      <span>{label}</span>
    </div>
  )
}
