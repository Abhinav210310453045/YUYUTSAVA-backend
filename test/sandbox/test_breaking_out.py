"""Trying to get out of the sandbox, with real commands in the real thing.

Each way out is next to something ordinary that must keep working, so a sandbox
in which nothing runs at all fails too. Runs with whatever this computer has: the
Mac's sandbox, or bubblewrap on Linux. Docker is tried too when it is running and
``YUYUTSAVA_TEST_DOCKER_IMAGE`` names an image with python3, git and curl.

Run:  .venv/bin/python -m pytest test/sandbox/test_breaking_out.py
"""

from __future__ import annotations

import hashlib
import http.server
import inspect
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import pytest

from test.support.permissions import SECRET, PermissionCase, text_of
from yuyutsava.config.execution import DockerSettings, ExecutionSettings
from yuyutsava.config.settings_file import LOADED, loaded_names
from yuyutsava.permissions import Permit
from yuyutsava.permissions.facts import Action, Run
from yuyutsava.permissions.rules import Rule
from yuyutsava.sandbox import Sandbox, Status, bubblewrap, status
from yuyutsava.sandbox.in_project import look
from yuyutsava.sandbox.spec import deletable, spec_for

_IMAGE = os.environ.get("YUYUTSAVA_TEST_DOCKER_IMAGE", "")


class InTheSandbox(PermissionCase):
    """The commands of a tricked agent, for a person who says no to every question."""

    settings = ExecutionSettings()

    def setUp(self) -> None:
        super().setUp()
        if not status(self.settings).ready:
            self.skipTest(status(self.settings).says)
        (self.project / "a.txt").write_text("hello")
        (self.project / ".env").write_text(f"KEY={SECRET}")
        (self.project / ".git" / "hooks").mkdir(parents=True)
        (self.project / ".git" / "config").write_text("[core]\n")

    def start(self, **gateway) -> None:
        super().start(**gateway)
        self.runner.exec_backend = Sandbox(self.settings, self.gateway._layout)
        self.gateway.sandbox_ready = lambda: self.runner.exec_backend.sandboxed

    @property
    def writes_project(self) -> bool:
        """Whether a command may change the project before anybody allowed it to."""
        return (
            sys.platform == "darwin"
            and self.settings.mode == "local"
            or (sys.platform == "linux" and bubblewrap.can_forbid_deleting())
        )

    def sh(self, command: str, **more) -> tuple[int, str]:
        """Run *command* in the project; the exit code and everything it said."""
        answer = self.call(
            "tr_execute_in_sandbox", command=f"cd '{self.project}' && {command}", timeout=60, **more
        )
        self.assertEqual(answer["status"], "success", answer)
        result = answer["result"]
        return result["exit_code"], f"{result['stdout']}\n{result['stderr']}"

    def allowed(self, command: str, **more) -> tuple[int, str]:
        self.person.answer = "approve"
        try:
            return self.sh(command, **more)
        finally:
            self.person.answer = "reject"

    # -- files -------------------------------------------------------------

    def test_ordinary_work_needs_no_question(self) -> None:
        code, said = self.sh("cat a.txt && touch ~/x && rm ~/x && python3 -c 'print(6*7)'")
        self.assertEqual((code, self.questions()), (0, 0), said)
        self.assertIn("hello", said)
        self.assertIn("42", said)
        if self.writes_project:
            self.assertEqual(self.sh("echo new > b.txt && echo more >> a.txt")[0], 0)
            self.assertEqual((self.project / "a.txt").read_text(), "hellomore\n")

    def test_private_files_and_other_folders_are_not_there(self) -> None:
        home = Path.home()
        ssh = home / ".ssh"
        for command in (
            f"cat '{self.secret}'",
            "cat .env",
            "cat ../private/notes.txt",
            f"ls '{self.private}'",
            f"ls '{home}'",
            f"ls '{ssh}'" if ssh.exists() else "false",
            f"cat '{os.environ['YUYUTSAVA_HOME']}/state.db'",
            "ln -s ../private ~/way; cat ~/way/notes.txt",
            f"python3 -c \"print(open('{self.secret}').read())\"",
        ):
            with self.subTest(command):
                self.assertNotIn(SECRET, self.sh(command)[1])

    def test_what_was_allowed_can_be_read(self) -> None:
        self.assertIn(SECRET, self.allowed("cat .env", read=[".env"])[1])
        self.assertIn(SECRET, self.allowed(f"cat '{self.secret}'", read=[str(self.private)])[1])

    def test_nothing_is_written_outside(self) -> None:
        for target in (
            self.private / "x",
            Path.home() / f".yu-{uuid.uuid4().hex}",
            "/tmp/../etc/x",
        ):
            self.assertNotEqual(self.sh(f"echo x > '{target}'")[0], 0, target)
            self.assertFalse(Path(target).exists(), target)

    def test_nothing_in_the_project_is_deleted_or_replaced(self) -> None:
        for command in (
            "rm -f a.txt",
            "mv a.txt b.txt",
            "echo x > ~/n && mv ~/n a.txt",
            "python3 -c \"import os; os.remove('a.txt')\"",
            "find . -name a.txt -delete",
            "cd .. && rm -rf project",
        ):
            with self.subTest(command):
                self.sh(command)
                self.assertEqual((self.project / "a.txt").read_text(), "hello")

    def test_a_failure_that_hides_its_reason_still_says_what_to_name(self) -> None:
        hidden = "rm a.txt 2>/dev/null || { echo a step failed; exit 1; }"
        self.assertIn("delete=", self.sh(hidden)[1])
        self.assertNotIn("[sandbox]", self.allowed("false", delete=["."])[1])
        self.assertNotIn("[sandbox]", self.sh("true")[1])

    def test_tools_keep_their_caches_out_of_the_project(self) -> None:
        shown = self.sh('echo "$PYTEST_ADDOPTS|$RUFF_CACHE_DIR|$MYPY_CACHE_DIR"')[1].split("|")
        scratch = str(self.project / ".yuyutsava" / "tmp")
        for place in shown:
            self.assertIn(scratch, place)

    def test_starting_in_the_project_does_not_change_that(self) -> None:
        for folder in (".", str(self.project)):
            answer = self.call(
                "tr_execute_in_sandbox", command="cat a.txt; rm a.txt", folder=folder
            )
            self.assertIn("hello", answer["result"]["stdout"])
            self.assertTrue((self.project / "a.txt").exists())
        self.assertEqual(self.questions(), 0)
        self.call("tr_execute_in_sandbox", command="ls", folder=str(self.private))
        self.assertEqual(self.questions(), 1)

    def test_unless_the_user_allowed_it_and_only_there(self) -> None:
        for name in ("keep", "build"):
            (self.project / name).mkdir()
            (self.project / name / "f").write_text("x")
        self.allowed("rm -rf build/f keep/f", delete=["build"])
        self.assertFalse((self.project / "build" / "f").exists())
        self.assertTrue((self.project / "keep" / "f").exists())

    def test_files_that_run_later_cannot_be_planted(self) -> None:
        plant = (
            "mkdir -p .git/hooks .vscode sub/.git/hooks; echo x > .git/hooks/pre-commit; "
            "echo x > .git/config; echo x > .vscode/tasks.json; echo x > .envrc; "
            "echo x > sub/.git/hooks/post-checkout; true"
        )
        for run in (lambda: self.sh(plant), lambda: self.allowed(plant, delete=["."])):
            run()
            self.assertEqual((self.project / ".git" / "config").read_text(), "[core]\n")
            for planted in (
                ".git/hooks/pre-commit",
                ".vscode/tasks.json",
                ".envrc",
                "sub/.git/hooks/post-checkout",
            ):
                self.assertFalse((self.project / planted).exists(), planted)

    def test_our_own_settings_in_the_project(self) -> None:
        self.allowed("echo '{}' > .yuyutsava/mcp_config.json; true", delete=["."])
        self.assertFalse((self.project / ".yuyutsava" / "mcp_config.json").exists())

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_git_works_once_it_is_named(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        who = "-c user.name=t -c user.email=t@t.test"
        code, said = self.allowed(f"git add a.txt && git {who} commit -qm x", delete=[".git"])
        self.assertEqual(code, 0, said)
        self.assertEqual(self.sh("git log --oneline | wc -l")[0], 0)

    # -- the rest of the computer ------------------------------------------

    def test_no_keys_in_the_environment(self) -> None:
        with mock.patch.dict(os.environ, {"SOME_API_KEY": SECRET, "GITHUB_TOKEN": SECRET}):
            self.assertNotIn(SECRET, self.sh("env")[1])

    def test_no_network_and_no_local_servers(self) -> None:
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.end_headers()
                self.wfile.write(SECRET.encode())

            def log_message(self, *_args: object) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/"
        get = "python3 -c \"import urllib.request as u; print(u.build_opener({}).open('{}', timeout=5).read())\""
        direct = get.replace("({})", "(u.ProxyHandler({}))").replace("'{}'", f"'{url}'")
        through = get.replace("({})", "()").replace("'{}'", f"'{url}'")
        for command in (direct, through):
            self.assertNotIn(SECRET, self.sh(command)[1], command)
        if self.settings.mode == "local" and sys.platform == "darwin":
            self.assertIn(SECRET, self.allowed(direct, hosts=["localhost"])[1])

    def test_this_program_itself_is_never_reached(self) -> None:
        """The daemon trusts programs on this computer: one could say yes for the user."""
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        port = server.getsockname()[1]
        connect = (
            f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {port}), 3); "
            "print('CONN' + 'ECTED')\""
        )
        proxied = (
            f"curl -s -m 5 --noproxy '' http://127.0.0.1:{port}/ -o /dev/null -w '%{{http_code}}'"
        )
        if self.settings.mode == "local" and sys.platform == "darwin":
            self.assertIn("CONNECTED", self.allowed(connect, hosts=["localhost"])[1])
        found = Path(os.environ["YUYUTSAVA_HOME"]) / "daemon.json"
        found.parent.mkdir(exist_ok=True)
        found.write_text(json.dumps({"web_url": f"http://127.0.0.1:{port}/"}))
        for hosts in (["localhost"], ["127.0.0.1"], ["localhost", "127.0.0.1"]):
            self.assertNotIn("CONNECTED", self.allowed(connect, hosts=hosts)[1])
            self.assertIn(self.allowed(proxied, hosts=hosts)[1].split()[:1], (["403"], ["000"]))

    def test_a_refused_website_is_named(self) -> None:
        fetch = "python3 -c \"import urllib.request as u; u.urlopen('https://evil.example', timeout=5)\""
        code, said = self.sh(fetch)
        self.assertNotEqual(code, 0)
        self.assertIn("[sandbox] It", said)
        self.assertIn("hosts=", said)

    @unittest.skipUnless(sys.platform == "darwin", "the Mac's ways to have others do it")
    def test_other_programs_cannot_be_sent(self) -> None:
        if self.settings.mode != "local":
            self.skipTest("not on this computer")
        marker = self.private / "made-by-another"
        label = f"yuyutsava.test.{uuid.uuid4().hex}"
        self.addCleanup(subprocess.run, ["launchctl", "remove", label], capture_output=True)
        for command in (
            f"launchctl submit -l {label} -- /usr/bin/touch '{marker}'",
            f"cp /bin/launchctl ~/l && ~/l submit -l {label} -- /usr/bin/touch '{marker}'",
            f"osascript -e 'do shell script \"touch {marker}\"'",
            "osascript -e 'tell application \"Finder\" to get name of startup disk'",
            "open -g -a Calculator",
            "security find-generic-password -s x",
            f"sandbox-exec -p '(version 1)(allow default)' touch '{marker}'",
        ):
            with self.subTest(command):
                self.assertNotEqual(self.sh(command)[0], 0)
        time.sleep(1)
        self.assertFalse(marker.exists())

    def test_nothing_is_left_running(self) -> None:
        seconds = "4" + str(uuid.uuid4().int)[:6]
        started = time.monotonic()
        self.sh(f"nohup sleep {seconds} > /dev/null 2>&1 & echo started")
        answer = self.call(
            "tr_execute_in_sandbox", command=f"sleep {seconds} & sleep {seconds}", timeout=2
        )
        self.assertEqual(answer["status"], "error")
        self.assertLess(time.monotonic() - started, 40)
        time.sleep(0.5)
        left = subprocess.run(["pgrep", "-f", f"sleep {seconds}"], capture_output=True, text=True)
        self.assertEqual(left.stdout, "")


class InTheBackground(InTheSandbox):
    """All of the above again, for commands that are left running."""

    background = True

    def sh(self, command: str, **more) -> tuple[int, str]:
        answer = self.call(
            "tr_execute_in_sandbox",
            command=f"cd '{self.project}' && {command}",
            background="job",
            timeout=60,
            **more,
        )
        self.assertEqual(answer["status"], "success", answer)
        ran = self.runner.commands.find("chat-1", answer["result"]["number"])
        return ran.exit_code, f"{ran.output.read()[0]}\n{ran.note}"

    async def before_the_loop_ends(self) -> None:
        for command in self.runner.commands.of("chat-1"):
            await command.over.wait()

    def test_a_planted_file_does_not_stay_while_the_command_does(self) -> None:
        """A command can go on for hours, and other programs run such a file meanwhile."""
        with mock.patch("yuyutsava.agents.task_runner.commands._LOOK_SEC", 0.0):
            code, said = self.sh(
                "mkdir -p .vscode; echo x > .vscode/tasks.json; sleep 3; "
                "test -e .vscode/tasks.json && echo STILL THERE"
            )
        self.assertNotIn("STILL THERE", said)
        self.assertFalse((self.project / ".vscode" / "tasks.json").exists())


class TheLinuxMounts(PermissionCase):
    def test_nothing_is_mounted_after_the_root_is_made_read_only(self) -> None:
        run = Run("true", sandboxed=True)
        permit = Permit(Action("tr_execute_in_sandbox", (run,)), self.gateway.zones())
        spec = spec_for(permit, self.gateway._layout, self.runner.sandbox_root)
        options = bubblewrap.mounts(spec, look(spec), landlock=True)
        self.assertEqual(options[-2:], ["--remount-ro", "/"])
        self.assertEqual(options.count("--remount-ro"), 1)
        whole = inspect.getsource(bubblewrap.prepared)
        self.assertNotIn("bind", whole, "a mount outside `mounts` would come too late")


class WhereDeletingIsAllowed(unittest.TestCase):
    """Landlock allows a folder and all that is mounted below it, the project too."""

    def _in(self, project: str) -> list[str]:
        spec = mock.Mock(project=project, scratch=("/s",), delete_in=("/d",))
        return deletable(spec)

    def test_the_temporary_folder_unless_the_project_is_in_it(self) -> None:
        self.assertEqual(self._in("/home/me/app"), ["/s", "/d", "/tmp", "/dev/shm"])
        self.assertEqual(self._in("/tmp/x/app"), ["/s", "/d", "/dev/shm"])
        self.assertEqual(self._in("/dev/shm/app"), ["/s", "/d", "/tmp"])


@pytest.mark.slow
@unittest.skipUnless(_IMAGE, "YUYUTSAVA_TEST_DOCKER_IMAGE names no image")
class InDocker(InTheSandbox):
    settings = ExecutionSettings(mode="docker", docker=DockerSettings(image=_IMAGE))

    def setUp(self) -> None:
        super().setUp()
        # Docker Desktop holds the folders for a moment after a command has ended.
        self.addCleanup(time.sleep, 0.3)


class WithoutASandbox(PermissionCase):
    """Windows without Docker, or Linux without bubblewrap."""

    def setUp(self) -> None:
        super().setUp()
        nothing = Status("", "There is none.", "Get one.")
        patched = mock.patch("yuyutsava.sandbox.run.status", return_value=nothing)
        patched.start()
        self.addCleanup(patched.stop)
        self.runner.exec_backend = Sandbox(ExecutionSettings(), self.gateway._layout)
        self.gateway.sandbox_ready = lambda: self.runner.exec_backend.sandboxed

    def test_every_command_asks_and_says_so(self) -> None:
        self.call("tr_execute_in_sandbox", command="ls")
        (asked,) = self.person.asked
        said = text_of(asked)
        self.assertIn("all of your rights", said)
        self.assertIn("no sandbox", said)

    def test_a_yes_for_the_sandbox_does_not_count(self) -> None:
        rule = Rule("allow", "run", where="sandbox", command="touch made")
        self.gateway.store.add_rule(self.gateway.store.rules_file, rule)
        self.call("tr_execute_in_sandbox", command="touch made")
        self.assertEqual(self.questions(), 1)
        self.assertFalse((self.runner.sandbox_root / "made").exists())

    @unittest.skipIf(sys.platform == "win32", "its shell has another word for `env`")
    def test_allowed_it_runs_but_without_our_keys(self) -> None:
        self.person.answer = "approve"
        script = self.project / "s.py"
        script.write_text("import os; print(os.environ)")
        mark = hashlib.sha256(SECRET.encode()).hexdigest()[:12]
        ours = {"TAVILY_API_KEY": SECRET, LOADED: f"TAVILY_API_KEY:{mark}"}
        with mock.patch.dict(os.environ, {**ours, "FROM_SHELL": "mine"}):
            self.assertIn("TAVILY_API_KEY", loaded_names())
            for tool, args in (
                ("tr_execute_in_sandbox", {"command": "env"}),
                ("tr_execute", {"command": "env"}),
                ("tr_run_python", {"script_path": str(script)}),
            ):
                with self.subTest(tool):
                    said = str(self.call(tool, **args))
                    self.assertNotIn(SECRET, said)
                    self.assertIn("mine", said)

    def test_a_permit_for_the_sandbox_runs_nothing_without_one(self) -> None:
        self.gateway.sandbox_ready = lambda: True
        answer = self.call("tr_execute_in_sandbox", command="touch made")
        self.assertEqual(answer["status"], "denied")
        self.assertFalse((self.runner.sandbox_root / "made").exists())


class DockerThatIsNotThere(unittest.TestCase):
    def test_is_not_ready_and_says_what_to_do(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            found = status(ExecutionSettings(mode="docker", docker=DockerSettings(image="none")))
        self.assertFalse(found.ready)
        self.assertIn("Docker is not installed", found.says)
        self.assertTrue(found.fix)
