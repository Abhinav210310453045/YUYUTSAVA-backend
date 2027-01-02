"""``yuyutsava setup``: a first run is a model, web search if wanted, and it works.

What must hold:

* only what was chosen is checked. Someone who keeps their chats on this computer
  never reads about Postgres or Docker, whatever is or is not running there;
* a choice that does not work is followed by **one** question, what needs nothing
  first, and never leaves a setting pointing at something that is not running;
* nothing on the machine is started or spent without a yes;
* Esc goes back, and leaving says what is so.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test.support.prompter import ESC, Script
from yuyutsava.cli.setup_wizard.full import SECTIONS, SERVER_SECTIONS, FullSetup, Services
from yuyutsava.config import checks
from yuyutsava.config.catalog import config_groups, group
from yuyutsava.config.checks import Check
from yuyutsava.config.env_file import EnvFile
from yuyutsava.config.source import env_source, settings_source

BACKEND, DSN = "YUYUTSAVA_STORAGE_BACKEND", "YUYUTSAVA_PG_DSN"
HERE, POSTGRES = "On this computer", "In a Postgres database"


class Containers:
    """Docker that does what the test says, and records what it was asked."""

    def __init__(self, *, engine: bool = True, starts: bool = True, launchable: bool = True):
        self._engine, self._starts, self._launchable = engine, starts, launchable
        self.started: list[str] = []
        self.launched = 0

    def engine(self) -> Check:
        problem = "" if self._engine else "Docker is installed but its engine is not responding"
        return Check("Docker", problem=problem, fix="Start Docker Desktop.")

    def engine_launch_command(self) -> str:
        return "Docker Desktop.exe" if self._launchable else ""

    def launch_engine(self) -> Check:
        self.launched += 1
        self._engine = True
        return self.engine()

    def start(self, service: str) -> Check:
        self.started.append(service)
        return Check(service, problem="" if self._starts else "the port is taken")

    def command(self, service: str) -> str:
        return f"docker compose up -d {service}"


class _Setup(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patcher = patch.dict(os.environ, {"YUYUTSAVA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("TAVILY_API_KEY", "EXA_API_KEY", BACKEND, DSN):
            os.environ.pop(name, None)
        self.models_ran = 0
        self.checked: list[tuple[str, dict]] = []
        self.containers = Containers()

    def wizard(self, ui: Script, *, down: tuple[str, ...] = (), env_files=()) -> FullSetup:
        """*down* are the probes that fail, until what they need is started."""

        def check(name: str, **options: object) -> Check:
            self.checked.append((name, options))
            if name in down and name not in self.containers.started and "right" not in str(options):
                return Check(name.capitalize(), problem="it is not answering", fix="Start it.")
            return checks.run(name) if name == "sqlite" else Check(name.capitalize())

        def models() -> bool:
            self.models_ran += 1
            return True

        return FullSetup(
            ui,
            Services(
                models=models,
                check=check,
                containers=self.containers,
                source=settings_source,
                env_files=lambda: list(env_files),
            ),
        )

    def storage(self, *answers: object, down: tuple[str, ...] = ("postgres",)) -> Script:
        ui = Script(*answers)
        self.wizard(ui, down=down).section("storage")
        self.assertEqual(ui.answers, [], "it asked less than expected")
        return ui

    def written(self) -> dict[str, str]:
        return settings_source().values()


class KeepingChatsOnThisComputer(_Setup):
    """From a Windows user's screen: SQLite chosen, and then only Postgres and Docker."""

    def test_is_one_question_and_never_mentions_the_other(self) -> None:
        self.containers = Containers(engine=False)
        ui = self.storage(HERE)
        self.assertEqual(len(ui.questions), 1)
        after = ui.screen.split("✓", 1)[1].lower()
        for word in ("postgres", "docker", "container", "sqlite", "dsn"):
            self.assertNotIn(word, after)
        self.assertIn(f"kept on this computer, in {self.home}", ui.screen)
        self.assertEqual([name for name, _ in self.checked], ["sqlite"])
        self.assertEqual((self.containers.launched, self.containers.started), (0, []))

    def test_when_it_cannot_work_it_says_why_and_never_picks_the_other(self) -> None:
        def full(name: str, **_: object) -> Check:
            return Check("Keeping chats here", problem="the disk is full", fix="Free some space.")

        ui = Script(HERE, "Go on anyway")
        setup = self.wizard(ui)
        setup.s.check = full
        setup.section("storage")
        self.assertIn("the disk is full", ui.screen)
        self.assertIn("Free some space.", ui.screen)
        after = ui.screen.split("✓", 1)[1].lower()
        self.assertNotIn("postgres", after)
        self.assertNotIn("docker", after)


class Postgres(_Setup):
    def test_one_that_runs_asks_nothing_more(self) -> None:
        self.storage(POSTGRES, down=())
        self.assertEqual(self.written()[BACKEND], "postgres")

    def test_one_that_does_not_gives_one_question_with_the_easy_way_first(self) -> None:
        self.containers = Containers(engine=False)
        ui = self.storage(POSTGRES, "On this computer instead")
        self.assertEqual(len(ui.questions), 2)
        options = ui.screen.split("What would you like to do?")[1]
        self.assertLess(options.index("On this computer instead"), options.index("Start it"))
        self.assertIn("docker compose up -d postgres", options)
        self.assertEqual(self.written().get(BACKEND, "sqlite"), "sqlite")
        self.assertEqual((self.containers.launched, self.containers.started), (0, []))

    def test_it_is_started_with_docker_when_that_is_chosen(self) -> None:
        self.containers = Containers(engine=False)
        self.storage(POSTGRES, "Start it for me")
        self.assertEqual((self.containers.launched, self.containers.started), (1, ["postgres"]))
        self.assertEqual(self.written()[BACKEND], "postgres")

    def test_a_start_that_fails_asks_again(self) -> None:
        self.containers = Containers(starts=False)
        ui = self.storage(POSTGRES, "Start it for me", "On this computer instead")
        self.assertIn("the port is taken", ui.screen)
        self.assertEqual(self.written().get(BACKEND, "sqlite"), "sqlite")

    def test_without_docker_that_choice_is_not_offered(self) -> None:
        self.containers = Containers(engine=False, launchable=False)
        ui = self.storage(POSTGRES, "On this computer instead")
        self.assertNotIn("Start it for me", ui.screen)

    def test_one_somewhere_else_is_asked_for_until_it_answers(self) -> None:
        ui = self.storage(
            POSTGRES, "I have one somewhere else", "postgres://typo", "postgres://right"
        )
        self.assertIn("Try again", ui.screen)
        self.assertEqual(self.written(), {BACKEND: "postgres", DSN: "postgres://right"})

    def test_esc_goes_back_to_the_first_question(self) -> None:
        self.storage(POSTGRES, ESC, HERE)
        self.assertEqual(self.written().get(BACKEND, "sqlite"), "sqlite")


class EveryAnswerOfEverySection(_Setup):
    """No answer may be checked as if it were another one."""

    def test_a_probe_belongs_to_what_was_chosen(self) -> None:
        for found in config_groups():
            for var in found.vars:
                for option in var.options if var.type == "select" else ():
                    if var.checks:
                        self.assertEqual(var.check_for(option), var.checks.get(option, ""))
                if var.type == "toggle":
                    self.assertEqual((var.check_for("0"), var.service_for("0")), ("", ""), var.key)
                self.assertEqual(var.check_for("") if not var.checks else "", "", var.key)

    def test_no_to_tracing_checks_nothing(self) -> None:
        ui = Script(False)
        self.wizard(ui, down=("langfuse",)).section("observability")
        self.assertEqual((self.checked, len(ui.questions)), ([], 1))
        self.assertEqual(self.written()["LANGFUSE_ENABLED"], "0")

    def test_yes_to_tracing_that_is_not_running_can_be_left(self) -> None:
        ui = Script(True, "Not now")
        self.wizard(ui, down=("langfuse",)).section("observability")
        self.assertEqual(self.containers.started, [])

    def test_every_section_it_names_is_a_real_one(self) -> None:
        for name in (*SECTIONS, *SERVER_SECTIONS):
            if name != "models":
                self.assertTrue(group(name).vars, name)

    def test_a_section_nobody_has_heard_of_says_so(self) -> None:
        ui = Script()
        self.wizard(ui).section("nothing-like-this")
        self.assertIn("nothing-like-this", ui.screen)


class WebSearch(_Setup):
    def test_it_is_one_choice_and_a_key(self) -> None:
        ui = Script("Tavily", "tvly-key")
        self.wizard(ui).section("search")
        self.assertEqual(self.written(), {"TAVILY_API_KEY": "tvly-key"})
        self.assertNotIn("tvly-key", ui.screen)
        self.assertEqual(self.checked, [("tavily", {"key": "tvly-key"})], "a credit was spent")

    def test_not_now_writes_nothing(self) -> None:
        self.wizard(Script("Not now")).section("search")
        self.assertEqual(self.written(), {})

    def test_esc_at_the_key_chooses_again(self) -> None:
        self.wizard(Script("Tavily", ESC, "Exa", "exa-1")).section("search")
        self.assertEqual(self.written(), {"EXA_API_KEY": "exa-1"})

    def test_a_key_that_only_looks_right_is_not_said_to_work(self) -> None:
        with patch.object(checks.httpx, "post", side_effect=AssertionError("it was sent")):
            found = checks.run("tavily", key="tvly-x")
        self.assertTrue(found.ok)
        self.assertNotIn("works", found.good)


class TheWholeRun(_Setup):
    def test_a_first_run_is_a_model_and_web_search_and_nothing_else(self) -> None:
        self.containers = Containers(engine=False)
        ui = Script("Not now")
        self.assertTrue(self.wizard(ui, down=("postgres", "kroki")).run())
        self.assertEqual((ui.answers, self.models_ran, len(ui.questions)), ([], 1, 1))
        self.assertFalse(env_source().exists, "a new user never gets a .env")
        for word in ("docker", "postgres", "container", "kroki", "langfuse", "ollama"):
            self.assertNotIn(word, ui.screen.lower())
        self.assertIn(str(self.home), ui.said[-1])

    def test_with_a_settings_file_of_their_own_a_person_chooses_where_they_go(self) -> None:
        theirs = self.home / "project.env"
        theirs.write_text("SOMETHING=1\n")
        ui = Script(str(theirs), "Tavily", "tvly-key")
        self.wizard(ui, env_files=(EnvFile(theirs, "this project's", exists=True),)).run()
        self.assertEqual(env_source(theirs).values()["TAVILY_API_KEY"], "tvly-key")

    def test_one_section_can_be_run_again_on_its_own(self) -> None:
        self.wizard(Script("Not now")).run(["search"])
        self.assertEqual(self.models_ran, 0)

    def test_leaving_part_way_says_where_chats_are_kept(self) -> None:
        setup = self.wizard(Script())
        self.assertEqual(setup.in_force(), "Your chats are kept on this computer.")
        settings_source().write({BACKEND: "postgres"})
        self.assertEqual(setup.in_force(), "Your chats are kept in a Postgres database.")


if __name__ == "__main__":
    unittest.main()
