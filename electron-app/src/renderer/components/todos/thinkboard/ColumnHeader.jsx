import React from 'react'

// A board column's label and count.
export default function ColumnHeader({ label, count }) {
  return (
    <h3 className="todo-col__head">
      {label}
      {count > 0 && <span className="num">{count}</span>}
    </h3>
  )
}
