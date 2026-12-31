# The public demo

This is separate from aboleth itself. It's for showing aboleth to people, and everything in its diary is made up. **To
keep a diary of your own, you don't need this folder**: follow [the main README](../README.md) instead.

The demo borrows aboleth's code and page, but nothing else. It has its own container and port, it's given no keys,
folders or settings from a real aboleth, and it never reads or writes a real diary. aboleth uses nothing from here.

## Run it

From the top folder of the repo:

    docker compose -f demo/compose.yaml up -d --build

It's on port 8722. To update it, `git pull` and run that again. Without the `-f demo/compose.yaml`, you'd start the real
aboleth instead.

## What's in here

- `story.py` is the person: their life, friends, places and turns of phrase. All of it is invented.
- `generate.py` turns that into a diary from September 2022 to today, the same way each time.
- `run.py` serves it. Each visitor's changes go in a copy that only they see, everything is kept in memory, and at 05:00
  it restarts with a new diary that ends that day. Ask, Monzo, Discord, the phone and reminders are off.

`run.py` changes a few words of the page. If one of those isn't there any more after an update, the demo won't start, and
its log says which.
