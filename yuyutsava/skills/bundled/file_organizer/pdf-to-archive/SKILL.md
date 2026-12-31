---
name: pdf-to-archive
description: |
  Move a newly downloaded PDF into ~/Archive/<year>/<month>/.
  Use when fs.changed event has ext=pdf and kind=created.
compatibility: Requires ~/Archive directory (created if missing)
search_words: document file store organize folder sort paper invoice receipt
---

## What to do

1. Use `fetch_event` to get the full event payload (path, size, name).
2. Use `tr_read_file` to verify the file exists and check its size.
3. Determine the destination: ~/Archive/{year}/{month}/{filename}
   where year/month come from today's date.
4. Make the folder and move the file in ONE `tr_execute` call, so the user
   is asked once: `mkdir -p <folder> && mv -n <src> <folder>/`. (These
   folders are outside the sandbox.)
5. Return a one-line summary: "Moved {name} → ~/Archive/{year}/{month}/".

## Tools used

fetch_event, tr_read_file, tr_execute

## Gotchas

- If a file with the same name exists at destination, append _2, _3, etc.
- Do not move files still being written (size=0 or .part extension).
