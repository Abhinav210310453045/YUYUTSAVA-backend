import React, { useEffect, useState } from 'react'
import { getMcpStatus, getSkills } from '../../api/client'
import { Field, Setting } from '../ui'
import { helperName } from './RuntimeToggles'

const TOOL_STATE = { connected: 'Connected', failed: 'Could not start' }

// Reads something once. Null while it loads, false if it couldn't be read.
function useOnce(read) {
  const [value, setValue] = useState(null)
  useEffect(() => {
    let alive = true
    read()
      .then((result) => alive && setValue(result))
      .catch(() => alive && setValue(false))
    return () => {
      alive = false
    }
  }, [read])
  return value
}

function Status({ value, empty, children }) {
  if (value === null) return <p className="settings__note">Loading</p>
  if (value === false) return <p className="settings__note">This could not be read right now.</p>
  if (value.length === 0) return <p className="settings__note">{empty}</p>
  return children
}

function toolHint(server) {
  if (server.error) return server.error
  if (server.tools) return `${server.tools} tool${server.tools === 1 ? '' : 's'}`
  return ''
}

const readSkills = () => getSkills()
const readTools = () => getMcpStatus().then((status) => status.servers)

// What agents can draw on today. To look at, not to change: skills and tools are
// added through their own files.
export default function ToolsSettings() {
  const skills = useOnce(readSkills)
  const tools = useOnce(readTools)
  return (
    <>
      <Setting title="Skills" about="Ways of working your agents can pick up when they need them.">
        <Status value={skills} empty="No skills yet.">
          {skills &&
            skills.map((skill) => (
              <Field
                key={skill.name}
                label={helperName(skill.name)}
                title={skill.name}
                hint={(skill.description || '').split(/(?<=\.)\s/)[0]}
              >
                <span className="settings__state">
                  {skill.scope === 'bundled' ? 'Built in' : 'Yours'}
                </span>
              </Field>
            ))}
        </Status>
      </Setting>
      <Setting title="Connected tools" about="Add-on tools running now.">
        <Status value={tools} empty="No add-on tools are connected.">
          {tools &&
            tools.map((server) => (
              <Field key={server.name} label={server.name} hint={toolHint(server)}>
                <span className="settings__state">
                  {TOOL_STATE[server.state] || 'Not connected'}
                </span>
              </Field>
            ))}
        </Status>
      </Setting>
    </>
  )
}
