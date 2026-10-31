import React from 'react'

// A settings group: what it is on the left, its controls on the right.
export default function Setting({ title, about, children }) {
  return (
    <section className="ui-setting">
      <div>
        <h3>{title}</h3>
        {about && <p className="ui-setting__about">{about}</p>}
      </div>
      <div className="ui-setting__control">{children}</div>
    </section>
  )
}
