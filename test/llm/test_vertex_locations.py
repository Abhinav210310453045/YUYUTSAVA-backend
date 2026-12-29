"""Which address serves each kind of Vertex location, for each model family."""

from __future__ import annotations

import unittest
from unittest import mock

from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.factory import model_handle
from yuyutsava.llm.providers.vertex import maas_endpoint, vertex_host
from yuyutsava.llm.target import ModelTarget, target_for

HOSTS = {
    "global": "aiplatform.googleapis.com",
    "us": "aiplatform.us.rep.googleapis.com",
    "eu": "aiplatform.eu.rep.googleapis.com",
    "asia-south1": "asia-south1-aiplatform.googleapis.com",
}


def _target(model: str, location: str) -> ModelTarget:
    config = load_text(
        'version = 1\n[defaults]\nmodel = "m"\n'
        '[providers.v]\ntype = "vertex"\nproject = "p"\nlocation = "global"\n'
        'auth = { method = "access_token", token = "secret:k" }\n'
        f'[models.m]\nprovider = "v"\nid = "{model}"\nlocation = "{location}"\n'
    )
    return target_for(config, "m", secrets={"secret:k": Secret("fake")}, unavailable={})


class TheAddress(unittest.TestCase):
    def test_follows_the_kind_of_location(self) -> None:
        for location, host in HOSTS.items():
            with self.subTest(location):
                self.assertEqual(vertex_host(location), host)
                self.assertTrue(maas_endpoint("p", location).startswith(f"https://{host}/"))

    def test_is_what_a_gemini_chat_calls(self) -> None:
        with mock.patch.dict("os.environ"):
            for location, host in HOSTS.items():
                with self.subTest(location):
                    model = model_handle(_target("gemini-4-neon", location), temperature=0.1).model
                    options = model.client._api_client._http_options
                    self.assertEqual(options.base_url, f"https://{host}/")
                    self.assertEqual(model.location, location)

    def test_is_tidied_however_it_was_typed(self) -> None:
        self.assertEqual(_target("gemini-4-neon", " US ").location, "us")


if __name__ == "__main__":
    unittest.main()
