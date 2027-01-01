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

## The demo is separate

The `demo` folder is for showing aboleth to people, at https://aboleth-demo.cjones.cymru. It runs on its own, with a
made-up diary, and never touches a real one. You don't need it to run aboleth: nothing here uses that folder, and you can
delete it. Everything else in this README is about aboleth itself. The demo has [its own README](demo/README.md).

## Where things are saved

    diary/
      activities.md            the things you can tap
      timeline.md              where you lived and what you were doing
      contacts.md              which accounts belong to who, if you link any
      2026/01/15/entry.md      what you wrote
      2026/01/16/day.md        when the day started, if you slept before dawn
      2026/01/15/summary.md    what Claude wrote about the day, if you set that up
      2026/weeks/2026-W03.md   and about the week, the month (2026/01/summary.md)
      2026/summary.md          and the year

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

## The tabs

**Log** is where you write and tap things. **Day** shows the whole of the same day to read: your log,
then sleep, weather, calendar, places, spending, music, films, games and anything else collected for it. Any other
`.md` file you put in a day's folder shows up there too.

Tap anything collected on the Day tab to add a note to it, such as what a payment was for. Notes are kept in
`annotations.md` in the day's folder, under the line they were put on, and work without a signal. A line can
change later, such as a payment that settles for more, and its note follows it. If the line goes away, the
note stays at the end of that list. Ask and the summaries can read notes, but the summaries don't get those on Discord, WhatsApp or Instagram lines.

**Stats** has four pages: Overview, Trends, [Achievements](#achievements) and [Contacts](#contacts). Tapping it goes back to the last one you had open.

**Overview** shows a week, month or year in the colours of its ratings: how each day went, the best and
hardest days, goals, sleep, steps, places, spending, music and the rest. People, games and activities are
bubbles, bigger for more days, and greener or redder when those days were rated above or below the
average. They stay grey with fewer than three rated days. Tap a day in the month or year to open it. Weeks start on Monday. It's worked out from
the files each time, so days you fill in later count. "Out of" counts start from your first entry, and
leave out today until you've written something.

**Trends** looks for what goes with better and worse days, what turns up together, and what changes with
the weather. It has a page for each kind of data: what you do, weather, sleep, health, Discord, WhatsApp, Instagram, music,
films and TV, Steam, places, spending, plans, code and files, and the time of week or year. Each one asks a
question, such as "Are days better when you talk to people?", and says when there's no clear answer or not
enough days yet. A day without a file only counts as a day with none of it if that source has a file
within two weeks before and after. The topics are listed in `topics.py`. Each day is compared with others in the same month, so a
good or bad year doesn't make everything in it look good or bad. Something needs at least 15 days, and
only links that stand out from luck are shown, allowing for how many were tried in every topic together. They are patterns, not
causes. It also shows how many days got each rating, with a normal curve that has the same average and
spread; Overview does the same for a year. The sums are in `trends.py`.

Groups are three to eight things that turn up on the same days, shown as big as they hold together. Two people who only meet through a
third thing don't count: each two have to go together even with the third allowed for, or all of them
have to be there on at least half the days any of them is. They need 15 days all together, and nearly
identical groups are shown once.

Tap an activity, person, game or place there, or search for one, to see the trends for just that: how
those days and the days after are rated, how often it comes up over time, what it turns up with, and
how it changes with the weather, sleep, steps and the calendar. It says so when nothing is clear, or
when there are too few days to tell. The bubbles in Overview open the same page.

**Ask** answers questions about your life, such as "when did I first move to uni?". It's off until you
[set it up](#ask).

**Settings** says how each source is doing and holds the choices described [below](#settings).

On a touchscreen, swipe left or right to move between days on Log and Day, between weeks, months or
years on Overview, and between topics in Trends. A swipe stops at today, and the arrows still go past
it. In Trends, swiping right from a single activity or person goes back to the list. Swipes that start on a graph, a
row that scrolls sideways or the very edge of the screen are left alone.

Refreshing the page keeps you where you were: the same tab, day and place on it. Opening aboleth
again after closing it starts on Log.

Offline, Overview and Trends show what they did when last opened with a connection: the current week, month and year,
and the last trends you looked at.

## Where life was

The top of each day on the Day tab says where life was: your age, where you lived and what you were
doing, then the places, weather, people, games, music, mood, sleep and steps around that day, and what was coming up.
It's worked out from the files each time, for old days too, and leaves out anything it has nothing on.
"Around then" and "Into" cover the four weeks around the day. "Next up" skips calendar events that
had also been in the 60 days before, because those are routine.

Where you lived and what you were doing come from the life timeline. Tap "Timeline" there to see it and
fill it in. It's kept in `diary/timeline.md`, which you can edit by hand too:

    Born: 2000-01-31

    - 2023-09 to 2024-06: Living: student house, Leeds
    - 2023-09 to now: Doing: university
    - 2024-06-14: Milestone: passed the driving test

Dates can be a year, a month or a day. The word before the second colon can be anything, and
gets a line of its own. Something with one date is a one-off, and shows only on that day, month or year.

If you have [summaries](#summaries) on, the timeline also updates itself. When an entry from the last week says that
you moved, started or left a job, a course or a school, began or ended a relationship, or reached a milestone such as
graduating, that night's run adds it. Only what you wrote yourself counts, not your chats or plans. Once every old day has a summary, it
also looks through the monthly ones a single time to fill in the years before. Something that was already going on
when your diary began gets the diary's first month as its start.

- These lines end in `(added automatically)`, and the page says which entry each came from. Change or remove them like
  any other. One you remove isn't added again.
- Lines you wrote are never changed. If one of them sounds over, the Timeline page asks you whether it ended.

## Settings

The choices are kept in `.aboleth/settings.json` in the diary folder, so they count on every device and for what
runs outside the container too. Everything but the reminder starts switched on. Keys and passwords stay on the server, and the page never shows them.

- **Connections** shows what's working, what isn't and when each last updated.
- **Link accounts** links your WhatsApp and takes a new Discord token, since those are the two that stop working now and then.
  It asks for your password again, and isn't there if `ABOLETH_PASSWORD` is empty. Every other key is only in `.env`.
- **What Claude sees** has switches for spending, health, Discord, WhatsApp, Instagram and your notes on collected things. They cover Ask
  and the summaries. A question or a night's run that's under way stops when you switch something off, and earlier answers that could have used it
  aren't sent along any more. What you wrote and ticked always goes, and so do summaries that were written
  before, which can still mention it. If the settings file can't be read, all five count as off and no summaries are written.
- **AI summaries** turns the nightly run on and off, and sets how many old days it catches up on. Until you pick a number, `--old`
  in crontab counts. It also shows how much of your plan's limits each night used. That comes from Claude Code, which calls it
  experimental, so if it stops working the page shows tokens.
- **Contacts** says which Discord, WhatsApp or Instagram account is who. See [below](#contacts). It's there once there's someone to link.
- **Reminder** sends a notification through [ntfy](https://ntfy.sh) at a time you pick, if the day has nothing in it yet.
  See [below](#reminder).
- **Your page** has the fun facts, "On this day" and which parts show on the Day tab. A part you put away is still collected.
- **Housekeeping** shows the last backup and has a button to download the diary as a zip, without
  `.aboleth` or the saved Discord, WhatsApp and Instagram chats. The backup is your own script. To have its time show up, end it with
  `touch ~/aboleth/diary/.aboleth/last-backup` when it has worked.

## Contacts

**Contacts**, under Stats, lists everyone you've ever ticked from A to Z. Slide along the letters at the side to
jump, or search by any name they go by. Tap someone for a page about them: how often you've ticked them, the last days
together, how you rated those days, who else was there, and their messages on Discord, WhatsApp and Instagram once those are linked.
Messages are only counted in your own chat with them, not in groups.

"Accounts to link" lists everyone you message and haven't linked, the ones you write to most first, with a switch between
Discord, WhatsApp and Instagram. WhatsApp and Instagram chats you never replied to come last. Tap one to read your latest messages with them,
if you don't know who it is from the name. The same is on the page of anyone who's linked.

A contact links one of your people to their Discord, WhatsApp and Instagram accounts, so that chats show the name you know
them by. Someone who isn't on your list of people can have a nickname instead. Start from their page, or open a chat on the
Day tab and tap "Who is this?". They're kept in `contacts.md`, which you can also edit by hand:

    ## Robin
    - person: Robin
    - discord: 1234567890 (pixelfox)
    - whatsapp: 447700900002@s.whatsapp.net (Robin B)
    - instagram: 1234567890@instagram (robin)

- Linking or messaging someone never ticks them on a day. That stays for people you tick yourself.
- Nobody is linked for you, however alike the names are.
- Every day there is gets the new name within a minute or so, in the Day tab, Overview and Trends. Two accounts of one person
  in the same app become one chat. Taking a link off puts the old names back. Summaries that are already written keep the
  name they were written with.
- If you rename someone on your list of people, their chats follow.
- Someone else who uses a contact's name is shown with their username after it, or on WhatsApp with their number.
- Ask tells Claude the name you chose. In the summaries a contact is still only a stand-in such as Friend-1, the same one
  for all their accounts, and the name you chose, its other names from `activities.md` and the ones on Discord are all
  taken out of chats. `contacts.md` itself is never sent.

## Reminder

Turn it on in Settings and type the address of your ntfy server, or `https://ntfy.sh`. It has to be one that takes
messages without a password. aboleth makes up a topic with a long random name, which you can change to one of your
own: subscribe to it in the ntfy app, then press "Send a test". Anyone who knows or guesses the name can read the topic
and send to it, so the reminder never says anything about what's in your diary.

- "Nothing yet" follows the same rule as the diary streak, so a rating or one ticked activity is enough to stop it. What
  you wrote offline only counts once the page has sent it.
- A time after midnight is for the day before, and isn't used if you've slept or it's past dawn.
- If ntfy or the server was down, it's sent up to two hours late, and not after that.
- Times are in `ABOLETH_TZ`.

**On an iPhone with your own ntfy server,** notifications can take hours unless its `server.yml` has these two lines,
with your own address in the first. Apple only lets the app's makers wake it up, so your server asks ntfy.sh to.
ntfy.sh gets a scrambled form of the topic's address and the message's ID, not the message:

    base-url: "https://ntfy.example.com"
    upstream-base-url: "https://ntfy.sh"

## Streak facts

The yellow text by the streak is a fact about its number. The handpicked ones are the list in
`static/facts.js`, one line for each number, so adding your own is adding a line. Every other
number gets one worked out from it, such as being prime, or how long that many
Minecraft days would take. The lettering is [Press Start 2P](https://fonts.google.com/specimen/Press+Start+2P),
under the licence in `static/pixel-font-license.txt`.

## Achievements

Achievements, under Stats, lists milestones, such as 1,000 days in a row, 100,000 words or 100
different people, with the day each was reached. Goals have their own streaks there, and collected
data such as music, steps and places has milestones too. The longest streak is what counts, so breaking
one doesn't take anything away. The ones still to come are greyed out after the ones you have, and the medals
go from bronze to silver, gold and amethyst as you get further up each list.

Nothing is stored about them. They're worked out from the files each time, so days you fill in later
count, with the right dates. A line under the streak says when there's a new one. The milestones
are the lists of numbers at the top of `achievements.py`.

## Activities and goals

Each `## ` heading in `activities.md` is a group on the page, and each `- ` line under it is
something to tap. An emoji at the start of a line becomes its icon, otherwise it gets its first
letter. A `### ` heading makes a smaller group inside a group. Folding is remembered per device.

    ## People
    - 🎻 alex (aka Al, Lex)
    ### Band
    - sam (hidden)

Hold an activity on the page to drag it somewhere else, hide it or edit it. Hold a group's name to
move or rename the group. A renamed group keeps its old name in `(aka ...)` too, so earlier days
still match, and days from before something moved to another group move with it.

Names in `(aka ...)` count as the same person or thing everywhere, so renaming something on the
page keeps its old name there. `(hidden)` things are off the page but still in the catalogue, the
magnifying glass or search box on each group, which lists and searches everything in it. All of this can be
changed from the page too, with "Edit activities and goals".

`People` and `Games` have sections of their own, apart from the activities, with a search box. It
finds anyone by any of their names, spelled roughly right, including names in old entries that
aren't on the list. Picking one of those for today puts them on the list.

Games are in order of when you ticked them: the five most recent first, then the rest by how many
days they're on. Time played on Steam doesn't count towards that.

People are on the page once you've ticked them on 3 different days in the last year, so someone you
meet once doesn't stay there. After about six months (183 days) without being ticked, they're off it
again. Everyone else is still in the search, where you can add, find and tick them, and still counts
everywhere else. This is worked out from your entries, so nothing changes in `activities.md`. The numbers
are `REGULAR_DAYS`, `REGULAR_WITHIN` and `AWAY_AFTER` in `static/rules.js`.

The group called `Goals` is different: it shows as a daily checklist with streaks. To carry on a
streak from another app, put its length and the last day it covers after the name:

    ## Goals
    - 📖 read a page [12 days to 2026-01-14]

Those days then count as done, along with any that are ticked. Once the real days are in the diary
folder, take the note out and the streak is counted from them alone.

The big number at the top is how many days in a row have something written. Until you write
something today, it shows the run up to yesterday. Streaks are counted from the files every time, so
days you fill in late or add to the folder yourself count too. A day needs an `entry.md` with a
rating, a song, a ticked activity or some text. Data collected automatically doesn't count.

If you take a group out of `activities.md`, days that used it keep their data in `entry.md`, but
the page stops showing it.

## Without a signal

Open the page once over HTTPS while online, and from then on it opens and works offline. Browsers
don't allow this over plain HTTP. The last 30 days, with what was collected for them, and your lists are kept on each
device.

What you write offline stays on the device and is sent the next time the page is open with a
connection. iPhones don't let web pages sync while closed. If the same day was changed in two
places, both versions are joined into one entry and the page tells you.

Clearing Safari's website data or deleting the home screen icon also deletes anything not sent yet.

## Undo

Undo and Redo above the text box step back and forward through what you wrote, on whichever day is
open. A pause or a big deletion starts a new step, so text you deleted by accident comes back in one
tap, even after it saved, after closing the page or on another device. They only change the text, not
the rating, song or activities.

Earlier versions are kept for 24 hours after they were replaced: on the device, so it works without a
signal, and in `.aboleth/edits` in the diary folder. That folder has every version that was saved, one
file for each day of the diary, and old ones are cleared the next time you write.

## When a day starts

A new day starts when you sleep, or at dawn if you don't. Between midnight and dawn the page stays
on the previous day until you tap "I've slept".

## On this day

When today is open on Log and you wrote something on the same date in earlier years, there's a line
for each year above the entry. Swipe sideways for more, and tap one to open that day. They're kept
on the device a week ahead, so they show without a signal too, but opening the whole day needs one.
29 February only comes up on 29 February.

## Summaries

`summarise.py` has Claude write a summary of each day, week, month and year. They show at the top of the
Day and Overview tabs. aboleth works out the numbers and Claude writes around them. Weeks and months
are written from their days, and years from their months.

It runs on the server itself, not in the container, because it uses the Claude Code that's signed in
there, and it counts towards that plan's limits. **What's in a day's folder is sent to Anthropic**: what
you wrote, and what was collected, spending and health included. The people, groups, channels and servers
in what comes from [Discord](#discord), [WhatsApp](#whatsapp) and [Instagram](#instagram) go as stand-ins, and a little of what was said there is sent too. On your own plan, whether it can be
used to train Claude depends on [your privacy settings](https://claude.ai/settings/data-privacy-controls), so check those first.
Claude gets no tools, so nothing written in the diary can make it do anything but write.

    python3 summarise.py --check             # tries it on a made-up day
    python3 summarise.py --show 2026-01-15   # prints what would be sent for a day, and sends nothing
    python3 summarise.py --sample 10         # writes ten days that differ, to see how they read

To have it done every night, run `crontab -e` and add this line, with your own path to `claude`:

    10 5-8 * * * cd ~/aboleth && ABOLETH_TZ=Europe/London PATH=$HOME/.local/bin:$PATH python3 summarise.py >> ~/.local/state/aboleth-summaries.log 2>&1

That does new days, and longer ones once they're over. Add `--old 60` to also catch up on 60 older days a
night, newest first. Running more than once covers the server being busy or offline, and never does
more than that many old days in one night. If your plan's limit is reached, it stops until the next
night and carries on from there. Each run ends by printing how much it used.

- Only days with something written in them get a summary.
- Before writing about a new day, it has aboleth collect whatever is still missing from every connected source, Discord included, and
  waits up to half an hour. If something can't be reached, it says so and goes on without it. What your phone sends
  can't be fetched this way, so that's whatever has arrived.
- Each day saves when it last got new data and when its summary was made, in `.aboleth/summaries.json`. If there's new data after
  the summary, it's rewritten, and so are the week, month and year it's in. Only data that differs counts, not a
  file saved again with the same in it.
- Days from the last week, and entries you change, are rewritten in the next run. Older days with other new data wait until every old day has
  a summary. Both kinds of older day count towards the nightly number of old days.
- If you change a summary by hand, it's left alone from then on. Delete one to have it written again.
- If Claude declines to summarise a day, the page says so and it isn't asked again.
- Quotation marks are taken off anything that isn't word for word what you wrote.
- A day's summary has a short line on who you talked to on Discord and what about, if there's something to say, and the same for WhatsApp and Instagram.
  That uses at most 6,000 letters of the five chats you wrote most in, or 3,000 from each if there are both, once that day's messages are all in. If that comes later, or older
  messages are imported, the summary is written again. For days over a week old, that's only if you wrote to a person or a group, and after every old
  day has a summary. `--no-chats` turns it off.

Older days whose weather or places changed are the exception, because importing old locations can change years of them, more than
once. They wait until you say the import is finished:

    python3 summarise.py --mismatches         # counts what's out of date and guesses how much of your plan it'd use
    python3 summarise.py --mismatches start   # has the nightly run rewrite them, from now on
    python3 summarise.py --mismatches stop    # leaves the rest as they are

Only days whose weather or places really changed count, not ones a degree or two or a few minutes out. Summaries
you changed and days Claude declined are left alone. They share the nightly number of old days, and
a week, month or year is rewritten once all its days are done.

Days and weeks are written by Sonnet, and months and years by Opus. `--model` and `--long-model` change
that. To use something other than Claude Code, replace `ask_claude`, the one
function that knows about it.

## Ask

Type a question on the Ask tab and Claude answers it from your diary, with links to the days it used. Like
the summaries, it uses the Claude Code that's signed in on the server.

Claude asks for what it wants to see, aboleth looks it up and sends it, and that goes on for up to eight
rounds. It can search, open any days, list or add up any kind of data, and look at your trends, summaries,
timeline and achievements. aboleth does the counting. If your question could mean two things, Claude may
ask you which. The page shows each lookup as it happens, and you can stop it. A big question can take a few
minutes, and you can close the page and come back.

**What goes to Anthropic** is your question, the last three in that chat with their answers, the names on
your lists in `activities.md` including people, your life timeline, and **anything in the diary that Claude then
asks to see**: any entries, any of the collected data with your notes on it, health and spending included, and any of your saved
[Discord](#discord), [WhatsApp](#whatsapp) and [Instagram](#instagram) chats, with what other people wrote in them. What's never sent:

- aboleth's passwords, keys and settings. They aren't in the diary, and no lookup can reach them
- coordinates, which aboleth doesn't keep. The names of places can be sent
- files and pictures from chats, or whole links: only the site a link goes to

People, groups, channels and servers in chats go by their real names here, or by the name you chose in
[Contacts](#contacts). Only the summaries use stand-ins. If two people have the same name, their usernames go too,
or on WhatsApp the last digits of their number.
Messages go as they were written, so anything private that someone typed into a chat, such as an address or a
password, can be sent if Claude reads that part. Coordinates in a chat are taken out when aboleth recognises them.

Each answer lists what was looked at, the days that were read, and how many tokens it took. It counts towards
your plan's limits, along with the summaries. One question can send about 200,000 tokens at the very
most, over all its rounds, and a simple one takes far less. The limits are at the top of `ask.py`.

Claude gets no tools and no way into the diary, so nothing written there can make it change or run anything.
The same goes for messages other people sent you. All it can do is ask for the lookups in `LOOKUPS` in
`ask.py`, which only read. The questions and answers are kept on the device you asked from, not on the
server. If Claude declines a question, the page says so and it isn't asked again.

aboleth runs in a container and Claude Code doesn't, so a small program, `claude_helper.py`, passes
questions between them. It opens no port. It needs aboleth to be in `~/aboleth`, and your user id to match
`user` in `compose.yaml`. To turn Ask on, in that folder:

    PATH=$HOME/.local/bin:$PATH python3 claude_helper.py --check   # tries it on a made-up day
    systemctl --user enable --now ~/aboleth/aboleth-claude.service
    loginctl enable-linger                                         # keeps it running while you're signed out
    docker compose up -d --build

To turn it off, run `systemctl --user disable --now aboleth-claude.service`. After an update that changes
`claude_helper.py` or `summarise.py`, run `systemctl --user restart aboleth-claude.service`.

## Data collected for you

Every ten minutes aboleth fills in files next to `entry.md`, following the same day rule:

| File | From | Set up in |
| --- | --- | --- |
| `music.md` | Navidrome 0.59 or newer | `compose.override.yaml` |
| `watching.md` | Jellyfin with the Playback Reporting plugin | `compose.override.yaml` |
| `games.md` | Steam, from the day you turn it on | `.env` |
| `heart.md` (heart rate, hour by hour) | your phone | `.env`, then the phone |
| `github.md` | your commits on GitHub, private repositories included | `.env` |
| `files.md` (files added, changed and deleted) | Nextcloud | `.env` |
| `places.md` (where you went, distance travelled) | [Dawarich](https://dawarich.app) | `.env` and `compose.override.yaml` |
| `discord.md` (who you wrote to, how much, direct calls) | Discord, once or twice a day | `.env` |
| `whatsapp.md` (who you wrote to, how much) | WhatsApp, as a linked device | [`docker compose run`](#whatsapp), then `.env` |
| `instagram.md` (who you wrote to, how much) | an [export from Instagram](#instagram) | a command, each time you have a new export |
| `spending.md` (what you spent and where) | [Monzo](https://monzo.com) | `.env`, then `/monzo` on the page |
| `weather.md` | [Open-Meteo](https://open-meteo.com) | `.env` |
| `calendar.md` | Nextcloud, or your phone | `.env` |
| `reminders.md` (what you finished) | Vikunja 2.4 or newer, Nextcloud, or your phone | `.env` |
| `sleep.md` | your phone | `.env`, then the phone |
| `health.md` (steps, resting heart rate, workouts) | your phone | `.env`, then the phone |

All of it is optional. For the folders, copy `compose.override.example.yaml` to
`compose.override.yaml` and follow the notes in it. After changing either file:

    docker compose up -d --build
    docker compose exec aboleth python collect.py    # says what's working and what isn't

The first run goes back through all the Navidrome, Jellyfin, GitHub, Discord and calendar history there is. After that the
last three days are kept up to date. If you edit one of these files by hand, aboleth stops
updating that file. Its own notes are in `diary/.aboleth`; back that up with the rest.

### Places

Dawarich works out from your location where you stopped and for how long. aboleth keeps the names,
times and distances, and never the coordinates. A stay that runs past the start of a new day shows
on both days. Visits count without being confirmed in Dawarich, and ones you decline there don't.

The maps on the Overview and Day tabs ask Dawarich for the coordinates when you look at them, and
don't save them. They're drawn by aboleth itself, from a coastline and a list of towns kept in
`static/world.json`, so no map company sees where you've been. That also means they have no streets.
The coastline is from [Natural Earth](https://www.naturalearthdata.com) and the towns are from
[GeoNames](https://www.geonames.org) (CC BY 4.0).

The history is gone through once a day, a year's worth every ten minutes, so places you rename and
old location data you import into Dawarich reach the diary within about a day. Months that had no
data before are picked up sooner.

A stop is an "Unnamed place" until Dawarich has a name for it. There are two ways to get names:

- Save the places you go to in Dawarich. Nothing leaves your server.
- Turn on reverse geocoding in Dawarich, which names shops and streets by itself. Unless you host
  that too, the coordinates of everywhere you go are sent to whoever runs it.

### Weather

If Dawarich is connected, each day gets the weather of the area where you spent most of it. Today's
can change as you move around, and settles over the next few days. Open-Meteo is sent that area
rounded to one decimal place, about ten kilometres, and the dates. Days without a known place use
`ABOLETH_LAT` and `ABOLETH_LON`, or for the time before you moved there, `ABOLETH_OLD_HOMES`. Those are
rounded the same way.

Days since your first entry that have no weather are filled in by themselves, a year's worth every
ten minutes. Weather from more than a few days ago is only replaced when it was for one of those
homes, and either the homes change or Dawarich turns out to know where you were. That happens within
a day or two of importing old locations. aboleth notes which days went by a home, but never the area
for the others.

### Nextcloud calendars

Put the address, your username and an app password in `.env`; the notes there say where to make one.
Any address that opens Nextcloud from the server works. If it answers with error 400, add that
address to `trusted_domains` in Nextcloud's `config.php`. Nothing in Nextcloud is ever changed.

All your calendars are used, including shared ones, birthdays and ones you subscribe to.
`python collect.py`, as above, lists their names. To leave some out, put those names in
`NEXTCLOUD_LEAVE_OUT`, which also takes them off days already filled in.

The first run goes back to your first diary entry. After that a calendar is read again only when
something in it changes: the last month within ten minutes, and older days within a day.
Today's events show from the start of the day, and later ones once their day comes. Cancelled events and
invitations you declined are left out. An event of 24 hours or more shows on each day it covers.

Once Nextcloud has connected, events sent from the phone are ignored, so nothing shows twice. That
means a calendar that's only on the phone won't show.

With `NEXTCLOUD_TASKS=yes`, tasks you finish in Nextcloud Tasks go in `reminders.md`. They stay there
if you clear finished tasks.

### Nextcloud files

With the same settings, `files.md` lists the files you added, changed, moved and deleted, by name.
What's in them is never read. It comes from Nextcloud's Activity app, so files changed behind
Nextcloud's back, and other people's changes in shared folders, aren't there.

- A file changed many times in a day is listed once, and one added and deleted the same day isn't.
- More than three files in the same folder become one line, such as "added 120 files in Photos". On a
  day with a lot of folders, those are joined up too, so there are about 20 lines at most.
- Hidden files, and anything in a hidden folder, are left out.

Nextcloud keeps a year of this unless `activity_expire_days` in its `config.php` says otherwise, so
the first run can go back that far. aboleth keeps its own copy after that. Times on days from before the
first run can be up to three hours late, because Nextcloud joins changes together.

`NEXTCLOUD_FILES=no` turns it off.

### Vikunja tasks

Put the address and an API token in `.env`; the notes there say how to make one that can only read tasks.
Tasks go in `reminders.md` on the day you finish them, within ten minutes. Open tasks don't show.

The first run goes back to your first diary entry. A repeating task is the exception: Vikunja only
remembers the last time it was finished, so its history starts from then. If you untick a task it goes
away again, and if you delete a finished one it stays. In a shared project, tasks that someone else
finishes show too, because Vikunja doesn't say who did it.

If the same task also comes from Nextcloud or your phone, with the same title and finished within ten
minutes, it's only listed once.

### Spending from Monzo

Open `/monzo` on your aboleth page. It shows what to type into Monzo's developer site, then connects.
You approve it in the Monzo app, and it's worth doing that straight away: Monzo hands over everything
only in the first five minutes, and the last 90 days after that. Connecting again gets another go.

aboleth only ever reads, but Monzo has no read-only kind of key. Whoever has the key can see your
transactions and move money in and out of your pots. It's kept in the `keys` folder, not in the diary, so
don't share or sync that folder. If you lose it, connect again. What you spent is in plain text in the diary.

If the page says aboleth can't write to its keys folder, run `sudo chown 1000:1000 keys`, with the
same numbers as `user` in `compose.yaml`.

A payment counts on the day it was made, following the same day rule, and refunds are taken off the day
they arrive. Left out: declined payments, money coming in, moving money to pots or between your own Monzo
accounts, anything in Monzo's Savings category, the other person's spending on a joint account, accounts that aren't in pounds, and anything
Monzo leaves out of its own spending totals. The last two weeks are looked at every ten minutes and the
last three months once a day, so changing a category in Monzo changes it here.

### Discord

aboleth can read your Discord history with your own account's token. **Discord's rules don't allow programs
to use a person's account**, so there's some risk of losing it. aboleth keeps that risk down but can't
remove it: it only reads, waits at least two seconds between requests, keeps to 75% of the speed Discord allows, slows down
more each time Discord asks (which it remembers after a restart), doesn't pretend to be the
Discord app, and stops as soon as Discord objects.

**Whoever has the token can use your account**: read everything and write as you. Don't paste
it into a chat. aboleth keeps the one from its Settings page in `keys/discord.json`, which only the user it runs as can open. Keep
the `keys` folder and `.env` out of backups you don't encrypt.

Discord's own data package has all the messages you've sent, so use that for the history and the token only for
what's missing: the other side of your chats, and anything newer. Ask for it in Discord under Settings > Data & Privacy (it can take
up to a month), then on the server, in aboleth's folder:

    python3 discord_import.py import/package.zip

It opens only the messages part of the zip and the list of server names. The package has your own messages only. Keep the zip somewhere private: it holds
much more than aboleth reads.

Then turn on the token, which reads nothing until a package has been imported. If you don't have one, put
the date to start from in `DISCORD_FROM`, or `everything`.

1. On the Settings page, under Link accounts, paste the token. aboleth asks Discord who it's for, and doesn't save one that
   Discord refuses or that's for a different account than before. It counts straight away.
2. `docker compose exec aboleth python collect.py` says how it's going. If it stops, `docker compose logs aboleth`
   says why.

Or put it in `.env` as `DISCORD_TOKEN=`, with no quotes, and run `docker compose up -d`. The one from the page wins if there are both.

To cancel the token, change your Discord password. That signs you out everywhere and makes a new token. To turn
this off, press "Delete the saved token" on the Settings page, and if there's one in `.env`, empty that line and run `docker compose up -d`.

The first run can take hours if there is a lot to read, because it gets every direct and group chat from the start. If it's interrupted it carries on from where it was. After that
it looks for new messages when a [summary](#summaries) is about to be written, or at 10:00 if none has asked since 04:00.

The diary gets when you wrote, the name of the person, group or channel, and how many messages, plus who was in
a direct call and how long the call lasted. The messages themselves are in one file apart from the diary,
`chats/discord.db`: both sides of direct and group chats, and only your own in servers. It isn't encrypted, but only the
user aboleth runs as can open it. If aboleth says it can't save to the chats folder, run
`sudo chown 1000:1000 chats`, with the user and group from `compose.yaml`.

Tap a chat on the Day tab to read what was said that day. It comes from that file, or from Discord if that part
hasn't been read yet. It isn't kept on the device or there offline. Days without a message from you don't list the chat.

- A message stays in the file if it's deleted on Discord later. Edits made after it was read aren't picked up.
- Pictures and files are kept as links only, and Discord's links stop working after a while.
- Chats you've closed are read once too, if Discord still shows them. If not, there's your own side from the package.
- The file isn't in the diary folder, so a backup of the diary doesn't have it. To copy it safely while
  aboleth is running, use `sqlite3 chats/discord.db ".backup copy.db"`.

What's sent to Claude for summaries has stand-ins such as Friend-1 and Server-2 instead of the names on
Discord. They stay the same from day to day. The list of who's who is in `diary/.aboleth/discord_names.json` and is
never sent, and the real names are put back into the summary. This only covers what comes from Discord:
a name you wrote in an entry is sent as you wrote it. If you write about the same conversation in your entry, Claude could guess who a stand-in is.
Summaries use a little of the messages themselves, with the names that aboleth knows from Discord swapped too,
including the first word of a longer one. It can't catch nicknames, misspellings or names that aren't on Discord.
Ordinary words that are also names, such as "will", are only swapped when written like the name.
Ask can read all the messages, and gets the real names. [Its section](#ask) says what's taken out first.

Left out: what other people wrote in servers, servers you've left since the package, calls in servers, and the games Discord shows.
A call's length is the whole call, even if you joined late.

### WhatsApp

aboleth can read your WhatsApp as a linked device, the way WhatsApp Web does. **WhatsApp's terms don't allow clients other
than its own**, so there's some risk of your number being banned. It uses [whatsmeow](https://github.com/tulir/whatsmeow),
and keeps the risk down by only reading: it never sends a message, marks anything as read or shows you as online, it calls
itself aboleth in your list of linked devices, and it stops if WhatsApp objects. That doesn't remove the risk.

To link it:

1. On the server, put `COMPOSE_PROFILES=whatsapp` in `.env`, then run `docker compose up -d --build` in aboleth's folder. This starts
   the part that reads WhatsApp. It doesn't connect to anything until you link it.
2. Open aboleth's Settings page on a computer, and under Link accounts press Link next to WhatsApp. It shows a QR code.
3. On your phone, open WhatsApp > Settings > Linked devices > Link a device, and scan it. Keep WhatsApp open on your phone
   until the count of messages stops. Your phone decides how far back the history goes, and only sends it once.

The code only goes to the page that asked for it. It isn't saved or logged.

It can also be done in a terminal on the server: `docker compose stop whatsapp`, then `docker compose run --rm --build whatsapp link`,
then `docker compose up -d`.

`docker compose exec aboleth python collect.py` says how it's going. WhatsApp unlinks devices if your phone is offline for
about two weeks. If that happens, or WhatsApp objects, the Settings page says so. To link it again, do steps
2 and 3. A link that works is never replaced. WhatsApp turns away old versions after a while,
so if it wants a newer one, update aboleth and run `docker compose up -d --build`.

To turn it off, remove aboleth under Linked devices on your phone, and empty the line in `.env`.

**`whatsapp/session` holds the keys to the link, and whoever has them can use your WhatsApp.** Keep it out of backups you don't encrypt.

The diary gets when you wrote, the name of the person or group, and how many messages. The messages themselves, from both
sides, are in `chats/whatsapp.db`, apart from the diary. It isn't encrypted, but only the user aboleth runs as can open it.
Tap a chat on the Day tab to read what was said that day. Days without a message from you don't list the chat.

#### Older messages, from an iPhone backup

The phone only sends a linked device part of its history, which can be about the last three years. A backup of the iPhone on a
computer has all that's still on the phone. To see if that's worth it, scroll up in an old chat on the phone first: what
isn't there isn't in a backup either. On Windows, with the Apple Devices app or iTunes:

1. Connect the iPhone with a cable, open the app and pick the iPhone. Under General, choose to back up to this computer, leave
   **Encrypt local backup** off, and press Back Up Now. It can need as much free space as the phone has in use.
2. In PowerShell, this finds the one file that's needed and sends it to the server. Change the address at the end.

       $f = Get-ChildItem "$env:USERPROFILE\Apple\MobileSync\Backup", "$env:APPDATA\Apple Computer\MobileSync\Backup" -Recurse -Filter 7c7fba66680ef796b916b067077cc246adacf01d -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
       scp $f.FullName you@server:aboleth/import/ChatStorage.sqlite

3. On the server, in aboleth's folder, this says what would be added, and the same without `--look` adds it:

       python3 whatsapp_import.py import/ChatStorage.sqlite --look

4. Delete the file on the server, and the backup on the computer: it isn't encrypted and has far more in it than WhatsApp.

It only adds what's missing and never changes what's there, so it can be run again. Messages from the 90 days before the backup are left to
the linked device, because the file doesn't say which ones are set to disappear. Chats or messages deleted from the phone aren't in a backup.

#### Or from chats you export

Without a cable, WhatsApp can export one chat at a time: open it, tap the name at the top, then Export Chat > Without Media. Put the zips
in `import` on the server, then run this in aboleth's folder. It says what would be added, and the same without `--look` adds it:

    python3 whatsapp_exports.py import --look --names

An export doesn't say who's who, so each chat is found by the messages in it that aboleth has already, or else by its name.
Only messages from before those are added, and running it again adds nothing. A file that could be more than one chat is left out unless you say which with `--chat`, and so
are messages from the last 90 days that aboleth doesn't have. Someone in a group that it can't place is kept under the name in the export.
An iPhone backup can still be added later without getting the same messages twice.

#### What's done with it

- **Summaries use it as they do [Discord](#discord)**: how much you wrote to who, and a little of what was said. People and
  groups go as stand-ins from the same list, so a contact is the same Friend-1 in both. Their phone numbers and your notes on chats
  aren't sent, but a number that someone typed in a message can be. Linking your phone gets old summaries written again where there are chats to add, a few each night.
- **Ask** can read all of it, with real names, like Discord. Someone without a name goes by the last digits of their number,
  and so does the number of anyone aboleth knows from WhatsApp, if it's written with its country code.
- A switch under **What Claude sees** on the Settings page turns this off. If you had Discord off there, WhatsApp starts off too.
- Of a disappearing message it only keeps that there was one, not what it said.
- A message stays in the file if it's deleted on WhatsApp later. If it's edited, the newer words replace the old ones.
- Photos, voice messages and files aren't downloaded. They show as `[photo]`, with the caption if there is one.
- Left out: calls, reactions, votes in polls, statuses and channels.

### Instagram

This comes from a file that Instagram makes for you, so aboleth never signs in to it. It's a copy of one moment: for newer messages, make another.

1. In Instagram, open your profile, the menu, then Accounts Centre > Your information and permissions > Export your information. Choose
   only **Messages**, **All time** and **JSON**. It can take a while, and you get an email when it's ready.
2. Put the zip in `import` on the server, then run this in aboleth's folder. It says what would be added, and the same without `--look` adds it:

       python3 instagram.py import --look

Only what isn't there yet is added, so running it again adds nothing, and a newer export adds only what's new. A notice that an older version of aboleth saved as a message is taken out. It reads the messages in the
zip and nothing else in it. They go in `chats/instagram.db`, apart from the diary, and only the user aboleth runs as can open it.
`--names` shows which chats they are, and `--me` takes your own name, for when it can't be told from the export.

- The diary, the Day tab, Contacts, Ask and the summaries use it as they do [WhatsApp](#whatsapp), with its own switch under **What Claude sees**. That
  starts off if you had WhatsApp off there.
- An export has no account names or ids, only the name that someone shows. So in Contacts you link a chat to a person, and someone in a group
  can't be linked. If two chats have the same name, the end of each chat's number is put after it. The same goes for everyone whose account is gone.
- A post that was sent shows as `[reel from some_page: what's under it]` with its link. The summaries leave out one that was sent without a word.
- Photos, videos and voice messages aren't kept, and show as `[photo]` and so on.
- Left out: calls, reactions, and notices such as someone joining a group.

### Sending things from an iPhone

The watch's data reaches the iPhone's Health app by itself. This gets it from there to aboleth with
one shortcut in Apple's free Shortcuts app. None of these steps have been checked on a real iPhone
yet, and names can differ between iOS versions.

**Sleep** (this part is enough by itself):

1. Add **Find Health Samples**. Set Type to Sleep, add the filter Start Date is in the last 2 days,
   and leave Limit off.
2. Add **Repeat with Each**, over those Health Samples.
3. Inside the repeat, add **Text** with `sleep | Start Date | End Date | Value`. Type the word and the
   `|` marks. The other three are details of the Repeat Item: insert it, tap it and pick the detail.
   For both dates, set Date Format to ISO 8601 and turn on Include ISO 8601 Time.
4. After the repeat, add **Text** holding only Repeat Results.
5. Add **Get Contents of URL**. The URL is `https://<your address>/api/phone`. Under Show More, set
   Method to POST, add the header `Authorization` with `Bearer <your ABOLETH_PHONE_KEY>`, and set
   Request Body to File, with the Text from step 4.
6. Run it once and allow access to Health. The reply looks like `{"saved": 40, "skipped": 0}`.

**Steps and heart rate:** make three copies of the first three steps (hold an action and tap
Duplicate), put them above step 4, and make sure each repeat goes over its own Health Samples. Then:

- In the first copy, set Type to Steps and the Text to
  `steps | Start Date | End Date | Value | Source`. The source is how steps that the watch and the
  phone both counted are only added once, so don't leave it out.
- In the second copy, set Type to Resting Heart Rate and the Text to
  `heart | Start Date | End Date | Value`.
- In the third copy, set Type to Heart Rate and the Text to `pulse | Start Date | End Date | Value`.
  This is every reading the watch took, which can be hundreds a day and more with workouts, so it
  makes the shortcut slower. Leave it out if that's a nuisance.
- In step 4, put all the Repeat Results in the Text, each on its own line.

**Workouts:** Apple's own actions can't read them. The free [Actions](https://sindresorhus.com/actions)
app adds one called Find Workout, which needs iOS 26. With it, add another repeat with the Text
`workout | Start Date | End Date | Type | Distance`. The distance can be left out.

**Making it automatic:** in the Automation tab, add one for App, Is Opened, with an app you open every
morning and evening, and choose Run Immediately. Health data can only be read while the phone is
unlocked, so this is more reliable than a time of day. Each run covers two days, and sending the same
thing twice is fine.

In `heart.md` the average is over time, because the watch measures much more often during a workout and
would otherwise push it up. Every reading is kept in `diary/.aboleth`, and the Day tab draws its graph
from those.

The phone can send these lines, with times in ISO 8601:

    sleep | 2026-01-15T00:40:00Z | 2026-01-15T01:25:00Z | Core
    steps | 2026-01-15T09:00:00Z | 2026-01-15T09:10:00Z | 640 | Alex's Apple Watch
    heart | 2026-01-15T09:00:00Z | 2026-01-15T09:00:00Z | 58
    pulse | 2026-01-15T09:04:00Z | 2026-01-15T09:04:00Z | 74
    workout | 2026-01-15T17:00:00Z | 2026-01-15T17:45:00Z | Running | 7.2 km
    event | 2026-01-15T18:00:00Z | 2026-01-15T19:00:00Z | No | Band practice
    reminder | 2026-01-15T12:05:00Z | Post the parcel

`heart` is the resting heart rate, and `pulse` is any other reading. The kinds of sleep are Asleep, Core, Deep, REM, Awake and In Bed. The fourth part of an event is Yes
if it lasts all day. When sleep arrives, it sets the time the day started, instead of the "I've slept"
button.

**Apps that can send instead of a shortcut:** both use the same address and header, and neither has
been tried with aboleth yet. If one gets error 413, raise `client_max_body_size` in nginx.

- [Marrow](https://marrowhealthapp.com/apple-health-webhook) has a free plan, which its site describes
  as one active connection. Send Health metrics as JSON, choose only sleep, steps, heart rate and
  resting heart rate, and pick Raw samples under More options.
- Health Auto Export needs its paid plan. Make a REST API automation in JSON, with Summarize Data off
  for sleep and on for steps.

## Tests

    python3 -m unittest discover tests
    node --test tests/*.js

## Licence

MIT, in `LICENSE`. Two things in `static` have their own: the pixel font (`pixel-font-license.txt`) and the
town names in `world.json`, from [GeoNames](https://www.geonames.org) (CC BY 4.0).
