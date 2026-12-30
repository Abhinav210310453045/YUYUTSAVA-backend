"""Plain Deep Agents: the library YUYUTSAVA is built on, with nothing added.

The versions in ``requirements.txt`` are the ones in YUYUTSAVA's ``uv.lock``, and the
model is asked to think as hard, so the difference between the two scores is YUYUTSAVA
itself. Harbor's ``langgraph`` agent runs it, and gives it the model and its key.
"""

import os

from deepagents import create_deep_agent
from deepagents.backends import LocalShellBackend
from google.oauth2.service_account import Credentials
from langchain.chat_models import init_chat_model
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI

#: What YUYUTSAVA asks for when nobody chose a level.
EFFORT = "medium"


#: Where ``--mounts`` puts the login file for Gemini on Google Cloud.
GOOGLE_LOGIN = "/google/login.json"


def gemini(name: str) -> ChatGoogleGenerativeAI:
    """Gemini on Google Cloud, with the settings YUYUTSAVA sends for ``EFFORT``."""
    return ChatGoogleGenerativeAI(
        model=name,
        vertexai=True,
        project=os.environ["VERTEX_PROJECT"],
        location=os.environ["VERTEX_LOCATION"],
        credentials=Credentials.from_service_account_file(
            GOOGLE_LOGIN, scopes=["https://www.googleapis.com/auth/cloud-platform"]
        ),
        thinking_level=EFFORT,
        include_thoughts=True,
    )


def thinking(base_url: str | None) -> dict:
    """The settings YUYUTSAVA sends for ``EFFORT``, to the same place."""
    if base_url is None or "api.openai.com" in base_url:
        return {
            "use_responses_api": True,
            "reasoning": {"effort": EFFORT, "summary": "auto"},
            "include": ["reasoning.encrypted_content"],
            "store": False,
        }
    if "openrouter.ai" in base_url:
        return {"extra_body": {"reasoning": {"effort": EFFORT}}}
    return {}  # a server of your own, such as fake_model.py


def agent(config: RunnableConfig):
    given = config.get("configurable", {}).get("model_kwargs", {})
    name = os.environ["HARBOR_MODEL"]
    if name.startswith("vertex_ai:"):
        model = gemini(name.removeprefix("vertex_ai:"))
    elif name.startswith("openai:"):  # and OpenRouter, which speaks its format
        model = init_chat_model(name, **{**given, **thinking(given.get("base_url"))})
    else:
        raise ValueError(f"{name}: this is set up for OpenAI, OpenRouter and vertex_ai models.")
    return create_deep_agent(
        model=model,
        backend=LocalShellBackend(root_dir=os.getcwd(), virtual_mode=False, inherit_env=True),
    )
