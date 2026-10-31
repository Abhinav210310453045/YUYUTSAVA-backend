// Where the backend keeps what it writes, in a dev checkout and in a packaged app.
//
// A dev checkout writes beside its source, as it always has. A packaged app must
// not: its backend folder sits inside the installed app, which can be read-only
// and is replaced by every update. So everything that has to outlive the app, or
// that the backend writes as it runs, goes in the user's data folder instead.
const path = require('path')

function backendPaths({ packaged, root, userData }) {
  if (!packaged) return { envDir: path.join(root, '.venv'), workspace: root, cwd: root, env: {} }
  const envDir = path.join(userData, 'backend-venv')
  return {
    envDir,
    workspace: path.join(userData, 'workspace'),
    // langgraph writes its state to the working directory as soon as it is imported.
    cwd: path.join(userData, 'backend-run'),
    env: {
      // `uv sync` and `uv run` both use this in place of `<project>/.venv`.
      UV_PROJECT_ENVIRONMENT: envDir,
      // Python would otherwise write __pycache__ next to the modules it imports.
      PYTHONPYCACHEPREFIX: path.join(userData, 'backend-pycache'),
    },
  }
}

// The Python inside an environment folder.
function envPython(envDir, platform = process.platform) {
  return platform === 'win32'
    ? path.join(envDir, 'Scripts', 'python.exe')
    : path.join(envDir, 'bin', 'python')
}

module.exports = { backendPaths, envPython }
