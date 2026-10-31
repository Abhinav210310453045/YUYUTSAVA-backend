import React from 'react'
import { Tile } from '../ui'

// The last line of defence: one render error, even one bad frame from the stream,
// would otherwise leave an empty window with no way back. Sits outside every
// provider, so it can't depend on any of them.
export default class ErrorBoundary extends React.Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('app crashed:', error, info?.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="crash" role="alert">
        <h1>Something went wrong</h1>
        <p>Your chats and files are safe. Reloading usually fixes this.</p>
        <Tile variant="primary" onClick={() => window.location.reload()}>
          Reload
        </Tile>
        <details>
          <summary>What happened</summary>
          <pre className="selectable">{String(error?.stack || error)}</pre>
        </details>
      </div>
    )
  }
}
