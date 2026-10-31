import React from 'react'

// The frame of every list page: a real title, one line on what is here, and any
// actions. `wide` is for pages laid out in columns.
export default function PageShell({ title, summary, actions, wide = false, children }) {
  return (
    <div className={`ui-page${wide ? ' ui-page--wide' : ''}`}>
      <div className="ui-page__inner">
        <header className="ui-page__head">
          <div>
            <h1>{title}</h1>
            {summary && <p>{summary}</p>}
          </div>
          {actions && <div className="ui-page__actions">{actions}</div>}
        </header>
        {children}
      </div>
    </div>
  )
}
