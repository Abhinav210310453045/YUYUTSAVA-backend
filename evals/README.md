# Public evals

How good is YUYUTSAVA at real work, next to other agents using the same model? These
files answer that with [Terminal-Bench 2.1](https://www.tbench.ai): 89 tasks done in a
terminal, each checked by its own tests. [Harbor](https://github.com/harbor-framework/harbor)
runs them, each in a new container.

Nothing here is part of the package people install.

| File | What it is |
|---|---|
| `yuyutsava_agent.py` | Puts YUYUTSAVA in the container, gives it the task, reads the tokens it used |
| `deepagents_baseline/` | Plain Deep Agents, the library YUYUTSAVA is built on, at the same versions |
| `tasks/hello/` | A tiny task of our own, for the free test |
| `fake_model.py` | A stand-in for a model. It costs nothing |
| `compare.py` | Turns Harbor's results into one table |

You need Docker running and [uv](https://docs.astral.sh/uv/). Every command is run from
the repository's main folder.

## The free test

It shows that everything is connected. No model is paid for.

Build the wheel to test:

```bash
python scripts/build_release.py
```

Start the fake model, and leave it running:

```bash
python evals/fake_model.py --run "echo hello > hello.txt"
```

In a second terminal, run the task:

```bash
PYTHONPATH=evals OPENAI_COMPATIBLE_API_KEY=free OPENAI_COMPATIBLE_BASE_URL=http://host.docker.internal:8765/v1 uvx --python 3.12 --from harbor==0.32.0 harbor run -p evals/tasks/hello -a yuyutsava_agent:YuyutsavaAgent -m openai_compatible/fake --ak wheel=dist/yuyutsava-1.0.0rc4-py3-none-any.whl -o evals/jobs --job-name free
```

The mean should be `1.000`. `host.docker.internal` is Docker Desktop's name for your
computer, so on Linux without it this test needs that computer's own address.

The tests for these files:

```bash
PYTHONPATH=evals uvx --python 3.12 --from pytest --with harbor==0.32.0 pytest evals/tests
```

## Ten real tasks

Use a Linux machine with an Intel or AMD processor and a fast connection, here and for
the full run. The task images are made for one. On a Mac with Apple silicon and a home
connection, only four official solutions had passed when nine were done: some downloads
took so long that the tests gave up.

Run the official solutions first. They use no model, and show which tasks can be passed
at all on this computer today:

```bash
uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench-sample@2.0 -a oracle -n 2 -o evals/jobs --job-name official-sample
```

**The next one uses a paid model.** `OPENAI_API_KEY` has to be set in the terminal.

```bash
PYTHONPATH=evals uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench-sample@2.0 -a yuyutsava_agent:YuyutsavaAgent -m openai/gpt-6-luna --ak wheel=dist/yuyutsava-1.0.0rc4-py3-none-any.whl -n 2 -o evals/jobs --job-name sample
```

```bash
python evals/compare.py evals/jobs/sample --official evals/jobs/official-sample
```

## With Gemini on Google Cloud

Any command here can use Gemini and bill it to a Google Cloud project. Instead of a key
it signs in with a file, which each container is lent to read.

That file has to belong to a service account made for this, whose only role is
**Vertex AI User**. Your own Google login is refused: the agent could read it, and act as
you. Save the file as `google-login.json` in your home folder and delete the service
account when you are done.

`VERTEX_PROJECT` has to be set to the project's id in the terminal. **This uses a paid
model.** YUYUTSAVA on the ten tasks:

```bash
PYTHONPATH=evals uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench-sample@2.0 -a yuyutsava_agent:YuyutsavaAgent -m vertex_ai/gemini-3.5-flash --ak wheel=dist/yuyutsava-1.0.0rc4-py3-none-any.whl --ae VERTEX_PROJECT=$VERTEX_PROJECT --ae VERTEX_LOCATION=global --mounts '[{"type":"bind","source":"'$HOME'/google-login.json","target":"/google/login.json","read_only":true}]' -n 2 -o evals/jobs --job-name sample-gemini
```

Plain Deep Agents takes the same `--ae` and `--mounts`. Terminus 2 calls the model from
your computer and not from the container, so it needs neither. It reads
`VERTEXAI_PROJECT`, `VERTEXAI_LOCATION` and `GOOGLE_APPLICATION_CREDENTIALS` from the
terminal, and Harbor needs one more library for it: `uvx --with google-auth`.

## The full run

**This uses a paid model, 801 times over.** Three agents, 89 tasks, three tries each.

The official solutions again, then the three agents:

```bash
uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench/terminal-bench-2-1 -a oracle -n 4 -o evals/jobs --job-name official
```

```bash
PYTHONPATH=evals uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench/terminal-bench-2-1 -a yuyutsava_agent:YuyutsavaAgent -m openai/gpt-6-luna --ak wheel=dist/yuyutsava-1.0.0rc4-py3-none-any.whl -k 3 -n 4 -o evals/jobs --job-name yuyutsava
```

```bash
uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench/terminal-bench-2-1 -a langgraph -m openai/gpt-6-luna --ak project_path=evals/deepagents_baseline -k 3 -n 4 -o evals/jobs --job-name deepagents
```

```bash
uvx --python 3.12 --from harbor==0.32.0 harbor run -d terminal-bench/terminal-bench-2-1 -a terminus-2 -m openai/gpt-6-luna --ak reasoning_effort=medium -k 3 -n 4 -o evals/jobs --job-name terminus
```

```bash
python evals/compare.py evals/jobs/yuyutsava evals/jobs/deepagents evals/jobs/terminus --official evals/jobs/official
```

`--price` adds the cost, from the model's prices per million tokens for input, cached
input and output.

## Settings

The same for every task, and published with any score:

- Medium thinking, which is what YUYUTSAVA uses when nobody chooses. The other two are
  set to match.
- A new `YUYUTSAVA_HOME` for each task, with memory off, so nothing is carried over.
- Background tasks off. Without the daemon they are off anyway.
- SQLite, and no key for web search.
- `--no-permission-check`, because nobody is there to answer.

## Rules

- Versions, model and settings are fixed before the full run. The 89 tasks are not used
  for tuning.
- YUYUTSAVA gets no special prompt.
- A crash or a run out of time is a failure, even if the task's tests pass. Harbor's own
  mean counts those tests, so it can be higher than ours.
- A task the official solution fails too is broken, and is left out for every agent. The
  ones left out are named with the score.
- `compare.py` points out any run that mentions the benchmark's own pages, where the
  answers are. Read those before publishing.
- A gap of under 5 points is a tie.
- The same model is not enough to compare with a published score: the time limits,
  machines and versions have to match too.

## Good to know

- `evals/jobs/` holds every step of every task and stays out of git. Look through it
  with `uvx --python 3.12 --from harbor==0.32.0 harbor view evals/jobs`.
- The key is given to one command and written to no file. The agent could still print
  it, as with any agent, so use a key with a spending limit.
- YUYUTSAVA's file tools refuse `/root` and `/etc`, where some tasks work. It has to use
  commands there.
- YUYUTSAVA makes a `.yuyutsava` folder where it works. A task that allows no extra
  files could fail because of it.
