import React from 'react'

// A list row, as a button when it does something. `title` and `detail` truncate,
// so a long one can't push `meta` off the row.
export default function Row({ icon, title, detail, meta, onClick }) {
  const Tag = onClick ? 'button' : 'div'
  return (
    <Tag className="ui-row" onClick={onClick} {...(onClick ? { type: 'button' } : {})}>
      {icon}
      <span className="ui-row__body">
        <b>{title}</b>
        {detail && <small>{detail}</small>}
      </span>
      {meta && <span className="ui-row__meta">{meta}</span>}
    </Tag>
  )
}
