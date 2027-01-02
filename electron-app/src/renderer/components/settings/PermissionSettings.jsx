import React, { useCallback, useEffect, useState } from 'react'
import { getPermissions, removePermission, setPermissionLevel } from '../../api/client'
import { Field, Segmented, Setting, Tile } from '../ui'
import { fileTitle, folderLabel, inOrder, LEVELS, levelNamed, ruleLabel } from './permissionWords'

// What agents may do without asking, and taking it back. Allowing something is not
// here on purpose: that is the answer to a question, which shows all of it.
export default function PermissionSettings() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  const run = useCallback((request, failed) => {
    setError('')
    return request.then(setData).catch(() => setError(failed))
  }, [])

  useEffect(() => {
    run(getPermissions(), 'Your permissions could not be read right now.')
  }, [run])

  if (!data) return <p className="settings__note">{error || 'Loading'}</p>

  const level = levelNamed(data.level)
  const files = inOrder(data.files, data.project).filter(
    (f) => f.rules.length || f.folders.length || f.problem,
  )
  return (
    <>
      <Setting title="How careful" about={`For ${data.project}. ${level.about}`}>
        <Segmented
          label="How careful"
          options={LEVELS}
          value={level.value}
          onChange={(value) =>
            run(setPermissionLevel(value), 'That could not be saved. Try again in a moment.')
          }
        />
      </Setting>
      <Setting
        title="Sandbox"
        about="Commands in it reach your project and nothing else of yours, so they run without asking."
      >
        <p className="settings__note">
          {data.sandbox}
          {!data.sandboxed && ' Until then every command asks and runs with all of your rights.'}
        </p>
      </Setting>
      {files.length === 0 && (
        <Setting
          title="Allowed"
          about="When an agent asks and you allow it for a chat or a project, it is listed here."
        >
          <p className="settings__note">Nothing yet.</p>
        </Setting>
      )}
      {files.map((file) => (
        <Setting
          key={file.file}
          title={fileTitle(file, data.project)}
          about={file.scope === 'project' ? file.about : undefined}
        >
          {file.problem && (
            <p className="settings__note">
              Not used: {file.problem}. Look at it with <code>yuyutsava permissions confirm</code>{' '}
              in a terminal.
            </p>
          )}
          {file.folders.map((folder) => (
            <Field key={folder.path} label={folderLabel(folder)} />
          ))}
          {file.rules.map((rule) => (
            <Field key={rule.id} label={ruleLabel(rule)}>
              <Tile
                size="s"
                onClick={() =>
                  run(removePermission(rule.id), 'That could not be taken back. Try again.')
                }
              >
                Take back
              </Tile>
            </Field>
          ))}
        </Setting>
      ))}
      {error && <p className="settings__note">{error}</p>}
    </>
  )
}
