import { createContext } from 'react'

// Sends a message to the agent whose words something is part of. Null where there is
// no chat to send it in, such as the Artifacts page.
export const AskAgent = createContext(null)
