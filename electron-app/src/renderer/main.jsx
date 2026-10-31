import React from 'react'
import { createRoot } from 'react-dom/client'
import { IconContext } from '@phosphor-icons/react'
// Self-hosted faces. Bundled by Vite and served from 'self', so the strict CSP
// needs no external font hosts.
import '@fontsource-variable/schibsted-grotesk'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import './styles/globals.css'
import './lib/themeStore'
import App from './App'
import ErrorBoundary from './components/common/ErrorBoundary'
import { SSEProvider } from './hooks/useSSE.jsx'
import { initBase } from './api/client'

const ICONS = { weight: 'bold', size: '1.1em' }

initBase().then(() => {
  createRoot(document.getElementById('root')).render(
    <IconContext.Provider value={ICONS}>
      <ErrorBoundary>
        <SSEProvider>
          <App />
        </SSEProvider>
      </ErrorBoundary>
    </IconContext.Provider>,
  )
})
