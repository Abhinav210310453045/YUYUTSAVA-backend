"""YUYUTSAVA as an agent Harbor can test.

Harbor starts a container for each task, and this puts YUYUTSAVA in it, gives it the
task and reads what the run used. It is the program anyone installs, with nothing
changed for the test and no prompt of its own.

Runs in Harbor's environment, not YUYUTSAVA's. See ``evals/README.md``.
"""

from __future__ import annotations

import os
import shlex
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.paths import EnvironmentPaths

#: The Python uv installs it with. The task's own Python is left alone.
PYTHON = "3.12"

#: The providers that take a key, and how each one's settings start. The last is any
#: server that speaks OpenAI's format, such as fake_model.py.
PROVIDERS = {
    "openai": "OPENAI",
    "openrouter": "OPENROUTER",
    "openai_compatible": "OPENAI_COMPATIBLE",
}

#: Harbor's name for Gemini on Google Cloud, which signs in with a file and not a key.
#: The file is lent to the container with ``--mounts``, at this path.
VERTEX = "vertex_ai"
GOOGLE_LOGIN = "/google/login.json"

#: The same for every task, and published with the score.
SETTINGS = {
    "YUYUTSAVA_MEMORY_ENABLED": "0",  # nothing carries over from task to task
    "YUYUTSAVA_ASYNC_SUBAGENTS": "0",  # one process, as without the daemon
    "YUYUTSAVA_STORAGE_BACKEND": "sqlite",
    "PYTHON_DOTENV_DISABLED": "1",  # a task's own .env is not ours to read
}

#: uv's own installer, with whichever of the two the task's image has.
GET_UV = "{ curl -LsSf %(url)s || wget -qO- %(url)s; } | sh" % {
    "url": "https://astral.sh/uv/install.sh"
}

#: Harbor keeps this folder, so a run that is cut off still leaves its token counts.
LOGS = EnvironmentPaths.agent_dir
HOME = LOGS / "home"


class YuyutsavaAgent(BaseInstalledAgent):
    """The YUYUTSAVA command line, given one task and nobody to ask."""

    def __init__(self, *args: Any, wheel: str | None = None, **kwargs: Any) -> None:
        """*wheel* is a wheel on this computer to test in place of a PyPI version."""
        super().__init__(*args, **kwargs)
        self._wheel = Path(wheel).expanduser().resolve() if wheel else None

    @staticmethod
    def name() -> str:
        return "yuyutsava"

    def get_version_command(self) -> str:
        return 'export PATH="$HOME/.local/bin:$PATH"; yuyutsava --version'

    def parse_version(self, stdout: str) -> str:
        return stdout.strip().split()[-1]

    async def install(self, environment: BaseEnvironment) -> None:
        # Only when it has neither: an old image's package server can be missing files.
        found = await environment.exec("command -v curl || command -v wget")
        if found.return_code != 0:
            await self.ensure_system_dependencies(environment, ("curl",))
        package = f"yuyutsava=={self._version}" if self._version else "yuyutsava"
        if self._wheel:
            package = f"/installed-agent/{self._wheel.name}"
            await environment.upload_file(self._wheel, package)
        await self.exec_as_agent(
            environment,
            f"{GET_UV}; "
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"uv tool install --python {PYTHON} {shlex.quote(package)}",
        )

    def model_env(self) -> dict[str, str]:
        """The model and its key, for this one command and written to no file."""
        provider, _, model = (self.model_name or "").partition("/")
        if provider not in (*PROVIDERS, VERTEX) or not model:
            known = ", ".join((*PROVIDERS, VERTEX))
            raise ValueError(f"Give the model as provider/name. The providers are: {known}.")
        if provider == VERTEX:
            return {
                "LLM_PROVIDER": "vertex",
                "VERTEX_MODEL": model,
                "GOOGLE_APPLICATION_CREDENTIALS": GOOGLE_LOGIN,
            }
        prefix = PROVIDERS[provider]
        env = {"LLM_PROVIDER": provider, f"{prefix}_MODEL": model}
        for setting in (f"{prefix}_API_KEY", f"{prefix}_BASE_URL"):
            if os.environ.get(setting):
                env[setting] = os.environ[setting]
        return env

    @with_prompt_template
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        env = {**SETTINGS, "YUYUTSAVA_HOME": str(HOME), **self.model_env()}
        if GOOGLE_LOGIN in env.values():
            await self._check_google_login(environment)
        await self.exec_as_agent(
            environment,
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"yuyutsava --no-permission-check --verbose -- {shlex.quote(instruction)} "
            f"</dev/null >{LOGS}/steps.txt 2>&1",
            env=env,
        )

    async def _check_google_login(self, environment: BaseEnvironment) -> None:
        """Refuse a person's own login: the agent could read it and be them."""
        found = await environment.exec(f"grep -q '\"service_account\"' {GOOGLE_LOGIN}")
        if found.return_code != 0:
            raise ValueError(
                f"{GOOGLE_LOGIN} is not a service account's file. Make a service account that "
                "can only use the models, and lend its file with --mounts."
            )

    def populate_context_post_run(self, context: AgentContext) -> None:
        used = read_usage(self.logs_dir / "home" / "state.db")
        if used is not None:
            context.n_input_tokens = used["input"]
            context.n_output_tokens = used["output"]
            context.n_cache_tokens = used["cached"]
            context.metadata = {"model_calls": used["calls"]}


def read_usage(database: Path) -> dict[str, int] | None:
    """What a run used, or ``None`` when it never reached a model.

    Read from a copy: a run that was cut off can still be writing.
    """
    if not database.exists():
        return None
    with tempfile.TemporaryDirectory() as folder:
        for part in database.parent.glob(f"{database.name}*"):
            shutil.copy(part, folder)
        with closing(sqlite3.connect(Path(folder) / database.name)) as db:
            try:
                row = db.execute(
                    "SELECT COUNT(*), SUM(input_tokens), SUM(output_tokens), "
                    "SUM(cache_read_tokens) FROM llm_usage"
                ).fetchone()
            except sqlite3.OperationalError:  # it stopped before the table was made
                return None
    if not row[0]:
        return None
    return {"calls": row[0], "input": row[1] or 0, "output": row[2] or 0, "cached": row[3] or 0}
