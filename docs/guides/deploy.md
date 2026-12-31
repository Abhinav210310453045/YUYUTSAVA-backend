# Running YUYUTSAVA on a server

On your own computer you need none of this. YUYUTSAVA keeps its chats, memory
and TODOs in files under `~/.yuyutsava`, and every feature works: long-term
memory, recall of old chats, TODO search and saved results included.

Postgres is for a machine that runs YUYUTSAVA all day, where you want a database
you can back up, watch and restore with the tools you already use.

| | On your computer | On a server |
|---|---|---|
| Storage | SQLite files | Postgres 15+ with [pgvector](https://github.com/pgvector/pgvector) |
| Finding old things | by their words, helped by synonyms saved with each item | by meaning, with an embedding model; or by words |
| Needs running | nothing | the database, and the embedding model if you use one |

**One person per install.** YUYUTSAVA has no accounts yet: everyone who can reach
the server and knows its token shares one memory, one set of chats and one TODO
list.

## 1. The database

With Docker, from the YUYUTSAVA checkout:

```bash
docker compose up -d postgres
```

This starts a container called `yuyutsava-db` on `127.0.0.1:5435`, with the user,
password and database name all `yuyutsava`. Only this machine can reach it. If you
change the password in `docker-compose.yml`, set the new address in step 2 too.

With a Postgres of your own, create a database, and make sure its user may run
`CREATE EXTENSION vector`.

## 2. Point YUYUTSAVA at it

```bash
yuyutsava setup --section storage
```

It asks which storage to use, checks that the database answers, and offers to
start the container if it doesn't. For a database somewhere else, set its address:

```bash
yuyutsava config set YUYUTSAVA_PG_DSN postgresql://user:password@host:5432/yuyutsava
```

The tables are created on the first start. Chats, memory and TODOs are not copied
from SQLite: the server starts empty, and your files stay where they are.

If Postgres is down, a chat in the terminal stops with a message saying so. The
background service starts on SQLite instead and says that; to make it refuse to
start:

```bash
yuyutsava config set YUYUTSAVA_STORAGE_REQUIRE 1
```

## 3. Embeddings, or not

With Postgres, YUYUTSAVA finds things by meaning. That needs an embedding model:
any OpenAI-compatible `/embeddings` address that returns 768 numbers per text. The
default is `nomic-embed-text` on an [Ollama](https://ollama.com) on the same
machine:

```bash
ollama pull nomic-embed-text
```

If you would rather not run one, turn it off. Postgres then finds things by their
words, the way SQLite does:

```bash
yuyutsava config set YUYUTSAVA_EMBEDDINGS 0
```

Every feature works both ways. While the embedding model can't be reached, search
goes by words and picks up again when it's back.

## 4. Who can reach it

YUYUTSAVA listens on `127.0.0.1` only. To open it to other machines:

```bash
yuyutsava config set YUYUTSAVA_DAEMON_HOST 0.0.0.0
```

Every request then needs a token. One is made on the next start and kept in
`~/.yuyutsava/api_token`; set `YUYUTSAVA_API_TOKEN` to choose your own. Put it behind
something that adds HTTPS: the token and your chats are otherwise readable on the
network.

If that HTTPS runs on the same machine, tell YUYUTSAVA the name people type. Other
names are refused, and everyone who comes in under this one needs the token:

```bash
yuyutsava config set YUYUTSAVA_ALLOWED_HOSTS yuyutsava.example.com
```

## Optional services

| Service | What it adds | Set it up |
|---|---|---|
| Kroki | PlantUML and D2 diagrams | `yuyutsava setup --section diagrams` |
| Langfuse | a record of every model call | `yuyutsava setup --section observability` |

## Going back

```bash
yuyutsava config set YUYUTSAVA_STORAGE_BACKEND sqlite
```

Nothing in Postgres is deleted. Set it to `postgres` again and everything is there.
