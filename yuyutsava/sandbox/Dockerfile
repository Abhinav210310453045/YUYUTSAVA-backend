# The image for commands in Docker mode (`YUYUTSAVA_EXECUTION=docker`). It needs
# python3: YUYUTSAVA's own helper runs in it (inside.py), and so do agents' scripts.
# `yuyutsava permissions` prints the command that builds it from this folder.
FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        grep \
    && rm -rf /var/lib/apt/lists/*
