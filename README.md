# aboleth

A page for writing a daily diary, saved as plain markdown.

## Run it

With Docker, in this folder:

    cp .env.example .env     # then set a password and your rough location
    mkdir -p diary           # make it yourself, or Docker makes it owned by root
    docker compose up -d --build

Without Docker, using Python 3.10 or newer and nothing else:

    ABOLETH_PASSWORD=something python3 server.py

Then open `http://<your server>:8721`. On an iPhone, use Share > Add to Home Screen.

This serves plain HTTP. Keep it on your home network or a VPN such as Tailscale, or put it
behind a reverse proxy with HTTPS. Don't open the port to the internet as it is.

## Where things are saved

    diary/
      activities.md            the things you can tap
      2026/01/15/entry.md      what you wrote
      2026/01/16/day.md        only there if you tapped "I've slept" before dawn

An entry looks like this:

    ---
    day: 2026-01-15
    written: 2026-01-15 21:10
    updated: 2026-01-15 21:14
    rating: 7
    song: Clair de Lune
    people: [alex, sam]
    games: [chess, tetris]
    activities: [walk, music]
    goals: [read a page]
    ---

    Went for a walk by the river, then cooked dinner.

You can edit these files by hand. Extra fields you add at the top are kept when the page saves.
Back up the `diary` folder; it is the only thing that matters.

## Activities and goals

Each `## ` heading in `activities.md` is a group on the page, and each `- ` line under it is
something to tap. An emoji at the start of a line becomes its icon, otherwise it gets its first
letter. A `### ` heading makes a smaller group inside a group. Folding is remembered per device.

    ## People
    - 🎻 alex (aka Al, Lex)
    ### Band
    - sam (hidden)

Names in `(aka ...)` count as the same person or thing everywhere, so renaming something on the
page keeps its old name there. `(hidden)` things are off the page but still in the catalogue, the
magnifying glass on each group, which lists and searches everything in it. All of this can be
changed from the page too, with "Edit activities and goals".

The group called `Goals` is different: it shows as a daily checklist with streaks. To carry on a
streak from another app, put its length and the last day it covers after the name:

    ## Goals
    - 📖 read a page [12 days to 2026-01-14]

If you take a group out of `activities.md`, days that used it keep their data in `entry.md`, but
the page stops showing it.

## Without a signal

Open the page once over HTTPS while online, and from then on it opens and works offline. Browsers
don't allow this over plain HTTP. The last 30 days and your lists are kept on each device.

What you write offline stays on the device and is sent the next time the page is open with a
connection. iPhones don't let web pages sync while closed. If the same day was changed in two
places, both versions are joined into one entry and the page tells you.

Clearing Safari's website data or deleting the home screen icon also deletes anything not sent yet.

## When a day starts

A new day starts when you sleep, or at dawn if you don't. Between midnight and dawn the page stays
on the previous day until you tap "I've slept".

## Tests

    python3 -m unittest discover tests
    node --test tests/test_merge.js
