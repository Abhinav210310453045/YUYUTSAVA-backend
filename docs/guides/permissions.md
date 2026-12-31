# Permissions and the sandbox

What agents may do without asking you, how to answer when they ask, and how to take an
answer back.

## What asks

| Where | Read | Change | Delete or rename |
|---|---|---|---|
| Your project, the folder you opened | Yes | Yes | **Asks** |
| Files in it that run later: `.git/hooks`, `.git/config`, `.vscode`, `.envrc` | Yes | Asks | Asks |
| Everything else on your computer | Asks | Asks | Asks |
| Private: `.env`, keys, `~/.ssh`, `~/.aws`, browser data | Asks **every time** | Asks every time | Asks every time |
| System folders, and YUYUTSAVA's own settings and keys | Never | Never | Never |

| Action | |
|---|---|
| A command in the sandbox | Runs without asking |
| The same, with a website to reach or a folder to delete in | Asks |
| A command outside the sandbox | Asks, with the whole command |
| A command as administrator | Asks every time |
| A connector's (MCP) tool | Asks the first time |
| A skill that came with the project | Asks the first time, and when it changed |

If nobody is there to answer, the answer is no.

## Answering

The question shows everything that is about to happen. *The agent says* is the agent's own
explanation, and can be wrong.

| Terminal | App | Lasts |
|---|---|---|
| `y` | Allow once | This one time |
| `s` | Allow in this chat | This chat, also when you open it again |
| `p` | Always in this project | Until you take it back |
| `n` | Don't allow | The agent is told not to try another way |

*If you allow more than once* says exactly what `s` and `p` cover. For a plain command that is
the next one like it: `npm install *`. Joined commands, `rm`, `sudo` and `python -c` are only
ever remembered word for word.

**Several tools of a connector at once.** In the terminal, `s read` allows the tools that only
read, `s all` all that don't delete, and `s get_issue add_comment` the ones you name. In the
app, pick a group or tick them. *Only reads* and *can delete* are the connector's own words.
A tool it adds later asks again.

**Several things at once.** An agent can ask for all a task needs in one question. Tick what
you allow, or answer with numbers: `s 1 3`.

## Seeing and taking back

In the app: **Settings → Permissions**. In a terminal:

```bash
yuyutsava permissions
```

```bash
yuyutsava permissions remove r_1a2b3c4d5e
```

| Command | What it does |
|---|---|
| `yuyutsava permissions --all` | Every project and chat |
| `yuyutsava permissions folder ~/Documents/report` | Let agents read a folder outside the project. `--write` lets them change files there |
| `yuyutsava permissions level careful` | Ask before every change and command. Also `read_only` and `standard` |
| `yuyutsava permissions bundle save npm` | Keep what is allowed in this project under a name |
| `yuyutsava permissions bundle use npm` | Allow the same in another project |
| `yuyutsava permissions log` | The latest decisions |

In a chat, `/permissions` shows what counts there.

They are saved in `~/.yuyutsava/access/`, which no agent can read or change. If another program
changes a file there, it is not used until you look at it and run
`yuyutsava permissions confirm`. That counts for your own edits too.

## The sandbox

A command in the sandbox sees your project and the programs on your computer. It doesn't see
your other files or your keys, and has no internet except the websites you allowed for it.

| System | What it uses | What you do |
|---|---|---|
| Mac | Built in | Nothing |
| Linux, WSL2 | bubblewrap | Install it, see below |
| Windows | Docker, or YUYUTSAVA inside WSL2 | See below |

`yuyutsava permissions` says which one you have. **Without one, every command asks** and runs
with all of your rights.

A command that needs more says so before it runs, and you get one question. Many programs save
a file by putting a new one in its place, which counts as deleting. So the first `npm install`
or code formatter in a project asks.

On a Linux without Landlock (before version 5.13) and in Docker on a Mac or Windows, the system
can't tell changing from deleting. There, commands can only read the project until you allow
them a folder.

### Linux

```bash
sudo apt install bubblewrap
```

Other systems call the package `bubblewrap` too.

### Ubuntu

Ubuntu 23.10 and later stop programs from making a sandbox. This allows it for bubblewrap only:

```bash
sudo tee /etc/apparmor.d/bwrap > /dev/null <<'EOF'
abi <abi/4.0>,
include <tunables/global>
profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
  include if exists <local/bwrap>
}
EOF
```

```bash
sudo systemctl reload apparmor
```

### Docker

```bash
yuyutsava config set YUYUTSAVA_EXECUTION docker
```

```bash
yuyutsava permissions
```

The second prints the command that makes the image, if you don't have it yet. Commands then run
in Linux, without the programs installed on your computer.

## What this does not protect against

- **A command you allow outside the sandbox** can do everything you can.
- **A website you allow** can be sent files from your project.
- **A connector itself.** Its calls ask; its own program runs with your rights. Only add ones
  you trust.
- **Files the agent writes in your project** run when you run them yourself. Look at changes to
  build files and tests before you do.
