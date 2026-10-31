import React from 'react'

// Something went wrong: what happened, then what to do about it.
export default function Alert({ title, children }) {
  return (
    <div className="ui-alert" role="alert">
      <i className="ui-hazard" aria-hidden />
      <div>
        <b>{title}</b>
        {children}
      </div>
    </div>
  )
}
