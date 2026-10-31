import React from 'react'

export default function Section({ title, children }) {
  return (
    <section className="ui-section">
      {title && <h2>{title}</h2>}
      {children}
    </section>
  )
}
