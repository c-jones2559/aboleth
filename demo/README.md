# The public demo

aboleth with a made-up diary, for showing people. It needs no keys and never looks at a real diary.

    docker compose -f demo/compose.yaml up -d --build

It's on port 8722. To update it, `git pull` and run that again.

- `story.py` is the person: their life, friends, places and turns of phrase. All of it is invented.
- `generate.py` turns that into a diary from September 2022 to today, the same way each time.
- `run.py` serves it. Each visitor's changes go in a copy that only they see, everything is kept in memory, and at 05:00
  it restarts with a new diary that ends that day. Ask, Monzo, Discord, the phone and reminders are off.

`run.py` changes a few words of the page. If one of those isn't there any more after an update, the demo won't start, and
its log says which.
