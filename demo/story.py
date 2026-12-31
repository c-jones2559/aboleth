"""Who the demo's diary belongs to. None of it is real: the person, their friends, their flats, the company
they work for, the cafés and the shops were all made up for this. The towns, songs, films and games exist."""

from datetime import date

START = date(2022, 9, 5)
BORN = "1999-04-18"
ZONE = "Europe/London"
LOCATION = (55.95, -3.15)

ACTIVITIES = """\
# Activities

## People
- Theo
- Priya (aka Pri)
- Marcus
- Elena
- Felix
- Hana
- Omar
- Isla
- Mum
- Dad
- Gran

## Games
- Stardew Valley
- Hades
- Slay the Spire
- Dorfromantik
- Celeste
- Outer Wilds
- Hollow Knight
- Baldur's Gate 3 (aka BG3)
- Balatro
- Factorio
- Catan
- Wingspan
- Azul
- Codenames
- chess

## Out and about
- 🚶 walk
- 🏃 run
- 🏊 swim
- 🧗 climbing
- ☕ café
- 🍻 pub
- 🍜 meal out
- 🎬 cinema
- 🎤 gig
- 🖼️ museum
- 🏖️ beach
- 🧳 away

## At home
- 🍳 cooking
- 🍞 baking
- 🧹 cleaning
- 📺 film or TV
- 🎹 piano
- 🪴 plants
- 📞 long call
- 🎲 board games

## Work
- 🏢 office
- 🏠 worked from home
- ⏰ worked late
- 🌴 day off

## Felt
- 😌 calm
- 🎉 proud
- 😴 tired
- 😟 stressed
- 🤒 ill

## Goals
- 🇪🇸 Spanish [41 days to 2022-09-04]
- 📖 read 10 pages
- 🧘 stretch
- 📵 no phone in bed
"""

TIMELINE = """\
# Life timeline

Born: 1999-04-18

- 2017-09 to 2021-06: Living: student houses, York
- 2017-09 to 2021-06: Doing: geography degree
- 2021-07 to 2022-09-04: Living: back at Mum and Dad's, Whitby
- 2021-07 to 2022-08: Doing: working in a bookshop
- 2022-09-05 to 2024-06-14: Living: shared flat, Leith
- 2022-09-05 to 2024-02: Doing: data assistant, Larkfield Maps
- 2023-08-12: Milestone: passed the driving test
- 2024-03 to now: Doing: map developer, Larkfield Maps
- 2024-06-15 to now: Living: one-bed flat, Portobello
- 2025-02-08 to now: Together with: Theo
- 2025-05-25: Milestone: first half marathon
- 2026-03-07 to now: Pets: Biscuit the cat
"""

MOVED = date(2024, 6, 15)
PROMOTED = date(2024, 3, 1)
THEO = date(2025, 2, 8)
MET_THEO = date(2024, 11, 16)
BISCUIT = date(2026, 3, 7)
RACE = date(2025, 5, 25)
UNBROKEN = date(2024, 1, 15)  # written every day since
SPANISH = date(2025, 9, 30)  # not missed since

# How each month went, on top of everything else: months that aren't here were ordinary.
MOODS = {"2022-09": .3, "2022-11": -.7, "2023-01": -.9, "2023-02": -.4, "2023-06": .4, "2023-08": .4, "2023-11": -.4, "2024-01": -.5,
         "2024-02": -.9, "2024-03": .6, "2024-06": .5, "2024-07": .4, "2024-10": -.3, "2025-02": .8, "2025-03": .5, "2025-05": .5,
         "2025-09": .5, "2025-11": -.4, "2026-01": -.7, "2026-03": .7, "2026-06": .3, "2026-08": .4, "2026-10": -.3}

BIRTHDAYS = {(4, 18): "My birthday", (1, 22): "Isla's birthday", (3, 14): "Priya's birthday", (5, 9): "Mum's birthday",
             (7, 30): "Marcus's birthday", (8, 21): "Theo's birthday", (10, 11): "Dad's birthday", (11, 27): "Gran's birthday"}

# ---------- places ----------

LEITH, PORTOBELLO = (55.9712, -3.1665), (55.9447, -3.1062)  # both in the middle of a park, so they're nobody's home
PLACES = {
    "Larkfield Maps": (55.9413, -3.1917), "Fettle & Crumb": (55.9585, -3.1890), "The Paper Kite": (55.9535, -3.1130),
    "Harbour Lights": (55.9752, -3.1700), "The Drowsy Badger": (55.9508, -3.1960), "Gable Wall Climbing": (55.9330, -3.2400),
    "Portobello Beach": (55.9556, -3.1115), "Holyrood Park": (55.9465, -3.1600), "Royal Botanic Garden": (55.9650, -3.2092),
    "Castlegate Cinema": (55.9465, -3.2060), "Corner Shelf Books": (55.9560, -3.2020), "Greenhill Foods": (55.9605, -3.1500),
    "Priya's": (55.9385, -3.2090), "Marcus's": (55.9640, -3.2230), "The Swim Centre": (55.9525, -3.1175), "Theo's": (55.9560, -3.2160),
    "National Museum": (55.9469, -3.1905), "The Lantern Room": (55.9478, -3.1850), "Noodle Lane": (55.9540, -3.1880),
    "Little Saffron": (55.9672, -3.1745), "Waverley Station": (55.9520, -3.1890), "Edinburgh Airport": (55.9500, -3.3615),
}
CAFES = ("Fettle & Crumb", "The Paper Kite")
PUBS = ("Harbour Lights", "The Drowsy Badger")
MEALS = ("Noodle Lane", "Little Saffron")

# name: (how you get there, the way, where you sleep, what there is to see)
AWAY = {
    "Whitby": ("train", [(55.9983, -2.5133), (55.7743, -2.0110), (55.3927, -1.6366), (54.9683, -1.6171), (54.7794, -1.5817),
                         (54.5791, -1.2347), (54.4585, -0.8000)], ("Mum and Dad's", (54.4790, -0.6250)),
               {"West Cliff Beach": (54.4925, -0.6230), "Whitby Abbey": (54.4883, -0.6074), "The Moorcock": (54.4860, -0.6130)}),
    "York": ("train", [(55.9983, -2.5133), (55.7743, -2.0110), (55.3927, -1.6366), (54.9683, -1.6171), (54.7794, -1.5817), (54.5204, -1.5472)],
             ("York hotel", (53.9590, -1.0850)),
             {"National Railway Museum": (53.9606, -1.0960), "York city walls": (53.9650, -1.0870), "The Copper Kettle": (53.9600, -1.0810)}),
    "Glasgow": ("train", [(55.9457, -3.2184), (55.9763, -3.5960), (55.9917, -3.7850), (55.9557, -4.0359)], ("Glasgow hotel", (55.8610, -4.2600)),
                {"Kelvingrove Museum": (55.8686, -4.2906), "Glasgow Green": (55.8490, -4.2350), "The Tin Whistle": (55.8640, -4.2700)}),
    "Oban": ("train", [(55.9763, -3.5960), (55.9557, -4.0359), (55.8625, -4.2510), (56.0040, -4.7300), (56.2030, -4.7190), (56.3905, -4.6180),
                       (56.4010, -4.9830)], ("Oban cottage", (56.4080, -5.4700)),
             {"Oban harbour": (56.4120, -5.4720), "McCaig's Tower": (56.4150, -5.4690), "Ganavan Sands": (56.4400, -5.4710), "The Net Loft": (56.4130, -5.4740)}),
    "Skye": ("driving", [(56.0010, -3.4000), (56.3950, -3.4370), (56.7030, -3.7340), (56.9350, -4.2460), (57.0720, -4.7960), (57.2130, -5.4200),
                         (57.2800, -5.7130), (57.2900, -6.0000)], ("Skye cottage", (57.4180, -6.2000)),
             {"Old Man of Storr": (57.5070, -6.1750), "Fairy Pools": (57.2500, -6.2570), "Portree harbour": (57.4120, -6.1900), "The Salt Bothy": (57.4135, -6.1950)}),
    "Keswick": ("driving", [(55.6500, -3.1900), (55.1230, -3.3530), (54.8925, -2.9330), (54.6640, -2.7580)], ("Keswick cottage", (54.6030, -3.1300)),
                {"Catbells": (54.5680, -3.1710), "Derwentwater": (54.5870, -3.1480), "Castlerigg Stone Circle": (54.6030, -3.0980), "The Wet Boot": (54.6005, -3.1360)}),
    "Copenhagen": ("flying", [(55.6180, 12.6560)], ("Copenhagen hotel", (55.6760, 12.5750)),
                   {"Nyhavn": (55.6798, 12.5910), "Louisiana Museum": (55.9690, 12.5420), "Tivoli Gardens": (55.6737, 12.5681), "Café Lykke": (55.6810, 12.5720)}),
    "Lisbon": ("flying", [(38.7742, -9.1342)], ("Lisbon guesthouse", (38.7150, -9.1370)),
               {"Alfama": (38.7120, -9.1300), "Belém Tower": (38.6916, -9.2160), "Cascais": (38.6970, -9.4200), "Pastelaria Azul": (38.7110, -9.1400)}),
}
TRIPS = [("2022-10-22", "2022-10-23", "Glasgow", ["Elena"]), ("2022-12-23", "2022-12-28", "Whitby", []), ("2023-02-17", "2023-02-19", "York", ["Isla"]),
         ("2023-04-07", "2023-04-10", "Whitby", []), ("2023-07-15", "2023-07-22", "Oban", ["Priya", "Marcus"]),
         ("2023-10-14", "2023-10-15", "Glasgow", ["Elena"]), ("2023-12-23", "2023-12-28", "Whitby", []), ("2024-03-29", "2024-04-01", "Whitby", []),
         ("2024-05-17", "2024-05-21", "Copenhagen", ["Elena"]), ("2024-08-10", "2024-08-17", "Skye", ["Priya", "Marcus", "Felix"]),
         ("2024-10-19", "2024-10-20", "York", ["Isla"]), ("2024-12-23", "2024-12-28", "Whitby", []), ("2025-04-18", "2025-04-21", "Whitby", ["Theo"]),
         ("2025-06-20", "2025-06-22", "Glasgow", ["Theo"]), ("2025-09-06", "2025-09-13", "Lisbon", ["Theo"]), ("2025-12-23", "2025-12-28", "Whitby", ["Theo"]),
         ("2026-04-03", "2026-04-06", "Whitby", []), ("2026-06-12", "2026-06-14", "Oban", ["Theo"]),
         ("2026-08-22", "2026-08-29", "Keswick", ["Theo", "Priya", "Marcus"]), ("2026-10-17", "2026-10-18", "Glasgow", ["Theo"]),
         ("2026-12-23", "2026-12-28", "Whitby", ["Theo"])]
LATER = [("07-10", "07-17", "Oban", ["Theo"]), ("10-14", "10-15", "Glasgow", ["Elena"]), ("12-23", "12-28", "Whitby", ["Theo"])]  # every year after those

# ---------- what they listen to, watch and play ----------

SONGS = {
    "Radiohead": ["Weird Fishes / Arpeggi", "Reckoner", "Let Down", "No Surprises", "Everything in Its Right Place", "Karma Police"],
    "Big Thief": ["Paul", "Shark Smile", "Not", "Change", "Simulation Swarm", "Masterpiece"],
    "Phoebe Bridgers": ["Motion Sickness", "Kyoto", "Scott Street", "Funeral", "Chinese Satellite", "I Know the End"],
    "Fleetwood Mac": ["Dreams", "The Chain", "Everywhere", "Landslide", "Go Your Own Way", "Gypsy"],
    "Khruangbin": ["Maria También", "White Gloves", "Time (You and I)", "So We Won't Forget", "Evan Finds the Third Room"],
    "Nina Simone": ["Feeling Good", "Sinnerman", "My Baby Just Cares for Me", "I Put a Spell on You"],
    "Bon Iver": ["Holocene", "Skinny Love", "Flume", "Perth", "re: Stacks"],
    "Little Simz": ["Introvert", "Woman", "Point and Kill", "Venom", "Selfish"],
    "Björk": ["Hyperballad", "Jóga", "Army of Me", "It's Oh So Quiet", "Bachelorette"],
    "The National": ["Bloodbuzz Ohio", "I Need My Girl", "Fake Empire", "Mr. November", "About Today"],
    "Caroline Polachek": ["So Hot You're Hurting My Feelings", "Bunny Is a Rider", "Door", "Billions"],
    "Talking Heads": ["This Must Be the Place (Naive Melody)", "Once in a Lifetime", "Psycho Killer", "Road to Nowhere", "Burning Down the House"],
    "Kate Bush": ["Running Up That Hill (A Deal with God)", "Cloudbusting", "Wuthering Heights", "Hounds of Love", "This Woman's Work"],
    "Fontaines D.C.": ["Boys in the Better Land", "A Hero's Death", "Jackie Down the Line", "I Love You"],
    "Joni Mitchell": ["A Case of You", "River", "Big Yellow Taxi", "Both Sides Now", "California"],
    "Daft Punk": ["Digital Love", "Something About Us", "Instant Crush", "Around the World", "One More Time"],
    "Laura Marling": ["Held Down", "Song for Our Daughter", "What He Wrote", "Rambling Man"],
    "Arctic Monkeys": ["505", "Cornerstone", "A Certain Romance", "Fluorescent Adolescent", "Do I Wanna Know?"],
    "Nick Drake": ["Pink Moon", "Northern Sky", "River Man", "Cello Song"],
    "Wet Leg": ["Chaise Longue", "Wet Dream", "Angelica", "Ur Mum"],
}
CHRISTMAS = [("Fairytale of New York", "The Pogues"), ("Last Christmas", "Wham!"), ("River", "Joni Mitchell"), ("Driving Home for Christmas", "Chris Rea"),
             ("Christmas Wrapping", "The Waitresses"), ("Stay Another Day", "East 17")]

FILMS = [("Paddington 2", 103), ("Spirited Away", 125), ("The Grand Budapest Hotel", 100), ("Arrival", 116), ("Hot Fuzz", 121), ("Moonrise Kingdom", 94),
         ("Knives Out", 130), ("Local Hero", 111), ("Fantastic Mr. Fox", 87), ("Little Women", 135), ("Portrait of a Lady on Fire", 122), ("The Thing", 109),
         ("Alien", 117), ("In the Mood for Love", 98), ("Some Like It Hot", 121), ("The Curse of the Were-Rabbit", 85), ("Everything Everywhere All at Once", 139),
         ("Whisper of the Heart", 111), ("Hunt for the Wilderpeople", 101), ("The Princess Bride", 98), ("Aftersun", 101), ("Rear Window", 112),
         ("My Neighbour Totoro", 86), ("Sing Street", 106), ("Before Sunrise", 101), ("Song of the Sea", 93)]
# name: (episodes in each series, how long one is, when they start on it)
SHOWS = [("Detectorists", [6, 7, 6], 29, "2022-09-05"), ("Derry Girls", [6, 6, 7], 24, "2022-11-20"), ("Severance", [9], 50, "2023-01-28"),
         ("Fleabag", [6, 6], 27, "2023-04-20"), ("The Bear", [8, 10], 32, "2023-08-20"), ("Slow Horses", [6, 6, 6], 47, "2023-12-30"),
         ("Ghosts", [6, 7, 7, 7, 6], 29, "2024-04-10"), ("Taskmaster", [6, 5, 5, 8, 8], 46, "2024-09-01"), ("Severance", [9, 10], 50, "2025-03-22"),
         ("Detectorists", [6, 7, 6], 29, "2025-07-01"), ("Slow Horses", [6, 6, 6, 6, 6], 47, "2025-10-20"), ("Derry Girls", [6, 6, 7], 24, "2026-03-20"),
         ("The Bear", [8, 10, 10], 32, "2026-06-01"), ("Ghosts", [6, 7, 7, 7, 6], 29, "2026-09-15")]
# The computer game of the moment, from each of these days.
PLAYING = [("2022-09-05", "Stardew Valley"), ("2022-11-01", "Hades"), ("2023-01-10", "Dorfromantik"), ("2023-03-01", "Celeste"), ("2023-05-01", "Slay the Spire"),
           ("2023-08-10", "Baldur's Gate 3"), ("2023-12-05", "Outer Wilds"), ("2024-02-25", "Balatro"), ("2024-06-20", "Stardew Valley"),
           ("2024-09-15", "Hollow Knight"), ("2025-01-05", "Factorio"), ("2025-04-01", "Balatro"), ("2025-07-10", "Dorfromantik"),
           ("2025-10-10", "Hades"), ("2026-01-08", "Baldur's Gate 3"), ("2026-05-05", "Slay the Spire"), ("2026-09-05", "Stardew Valley"), ("2026-11-20", "Balatro")]
TABLETOP = ("Catan", "Wingspan", "Azul", "Codenames", "chess")
BANDS = ("The Paper Lanterns", "Cold Harbour", "Moss Avenue", "Static Hymns", "Juniper & the Tide", "Low Winter Sun")  # made up
BOOKS = ("the lighthouse novel", "the one about the glacier", "a history of maps", "the detective one", "the short stories", "the book about eels",
         "the big Russian one", "the space opera", "the memoir", "the ghost stories")

# ---------- work ----------

PROJECTS = [("2022-09-05", "the postcode clean-up"), ("2022-12-01", "the footpath survey"), ("2023-04-01", "the cycle route layer"),
            ("2023-08-01", "the harbour charts"), ("2023-12-01", "the big data migration"), ("2024-03-01", "the new tile server"),
            ("2024-07-01", "the printing tool"), ("2024-11-01", "the flood map"), ("2025-03-01", "the search rewrite"),
            ("2025-07-01", "offline maps"), ("2025-12-01", "the contour lines"), ("2026-03-15", "the accessibility work"),
            ("2026-07-01", "the route planner"), ("2026-11-01", "the winter hillwalking map")]
REPOS = {
    "tide-times": ["Show the next low tide first", "Fix the wrong hour after the clocks change", "Add Portobello", "Cache a week of tides", "Tidy the graph",
                   "Draw the tide as a curve", "Make it work offline", "Add a dark theme", "Stop rounding heights twice", "Write a proper README",
                   "Add spring and neap labels", "Use one colour for the sea", "Speed up the first load", "Handle a missing station"],
    "map-sketches": ["Add hand-drawn hills", "Try a watercolour sea", "Label the islands", "Fix the label overlaps", "Smooth the coastline",
                     "Add a paper texture", "Draw rivers thinner upstream", "Export as SVG", "Tidy up the colours", "Add a compass rose", "Move the legend"],
    "recipe-box": ["Import the old recipes", "Scale the amounts", "Add a shopping list", "Search by ingredient", "Print on one page", "Fix fractions",
                   "Add Gran's shortbread", "Sort by how long it takes", "Remember the last servings"],
    "dotfiles": ["Update the editor config", "Add a git alias", "New prompt colours", "Remove things I never use"],
}
CHORES = ["Water the plants", "Put the bins out", "Pay the council tax", "Descale the kettle", "Reply to Elena", "Post Gran's card", "Return the library books",
          "Order more coffee", "Change the bed", "Clean the bathroom", "Book the dentist", "Renew the railcard", "Fix the bike light", "Send Isla the photos",
          "Take the glass out", "Ring the letting agent", "Buy running socks", "Back up the laptop", "Defrost the freezer", "Mend the blue jumper"]

# ---------- what they write ----------
# Each is picked when it fits the day, going for whichever was used longest ago.

LINES = {
    "office": ["Office day. Mostly {project}.", "In the office, chipping away at {project}.", "Got the early bus in and had an hour of quiet on {project} before anyone else arrived.",
               "A long day on {project}, but it's getting somewhere.", "Meetings until lunch, then a decent stretch on {project}.", "{project_cap} fought back today. Tomorrow I fight harder.",
               "Hana and I drew the whole of {project} on the whiteboard and it finally made sense.", "Omar brought in cinnamon buns, so work was fine actually.",
               "Good day at work. The bit of {project} I was dreading took twenty minutes.", "Spent the morning looking for a bug in {project} that turned out to be a missing minus sign.",
               "Showed Hana where I'd got to with {project}. Two good suggestions and one terrible one.", "The office heating is broken again. Did {project} in a scarf.",
               "Desk by the window today. Got less done on {project} than I'd like because there was a heron.", "Omar and I argued about map colours for an hour. I was right about the green.",
               "Slow start, then {project} suddenly clicked after lunch.", "Lots of small things ticked off on {project}.", "Work was work. {project_cap} continues."],
    "remote": ["Worked from home. Got through a lot of {project} in my slippers.", "Home day. Quiet, coffee, {project}.", "Worked from the kitchen table and actually finished something on {project}.",
               "Working from home, which mostly meant {project} and too much toast.", "Did {project} with the window open and the radio on low.", "Home today. Head down on {project} until about four.",
               "A slow morning at the kitchen table, then a really good afternoon on {project}.", "Worked from home and talked to nobody until a call at three. Bliss, then slightly not bliss.",
               "Stuck on {project} all morning. Went round the block, came back, fixed it in ten minutes.", "Got {project} to a place where I can stop thinking about it.",
               "No commute, so I had breakfast like a person. Then {project}.", "Home day. Three calls that could have been messages, and a bit of {project}."],
    "late": ["Stayed on far too late trying to get it finished.", "Didn't log off until nearly eight, which I said I'd stop doing.", "Work ran over again and ate the evening.",
             "Ended up working late. Dinner was cereal.", "Deadline is making everyone odd. Worked until my eyes went.", "Late one at work. Bus home in the dark, very sorry for myself."],
    "run": ["Ran {km} km {route}. {run_feel}", "{km} km {route} before anything else. {run_feel}", "Went for a run {route}, {km} km. {run_feel}", "Laced up even though I didn't want to: {km} km {route}. {run_feel}",
            "Managed {km} km {route}. {run_feel}", "Out {route} for {km} km. {run_feel}"],
    "swim": ["Swam forty lengths and felt very smug about it.", "Swimming. The slow lane was fast and the medium lane was slow.", "Quick swim. Still can't do tumble turns.", "Went swimming and had the lane to myself for ten whole minutes.",
             "Lengths at the pool, thinking about nothing, which was the point."],
    "climbing": ["Climbing with Marcus. Finally got the blue one in the corner.", "Climbing. Fell off the same hold six times, then didn't.", "Marcus talked me up something I'd have walked past. Arms are jelly.",
                 "Good session at the wall. My hands are wrecked.", "Climbing with Marcus, mostly sitting on the mats talking.", "Marcus did the overhang first go, which was annoying. I did it fourth go, which was less annoying.",
                 "The wall was packed, so we stuck to the slabs. Footwork is getting better.", "Climbed badly, laughed a lot."],
    "pub": ["Drinks at {place} with {who}. Meant to have one.", "{place} with {who}. Sat by the fire.", "Pub with {who}. We came fourth in the quiz, which is our natural home.",
            "Ended up at {place} with {who} and put the world to rights.", "One drink with {who} at {place}, then somehow three.", "{who} had news and wanted chips, so {place} it was.",
            "Quiz at {place} with {who}. I knew the capital of Mongolia and nothing else."],
    "meal": ["Dinner at {place} with {who}. Shared everything.", "{place} with {who}. Had the thing I always have.", "Went to {place} with {who} and stayed until they started stacking the chairs.",
             "Noodles or curry was the big question of the evening. {place} with {who} won.", "{who} booked {place} and it was exactly right."],
    "dinner": ["Dinner at {place} with {who}. {who_first} made far too much food, thankfully.", "Went round to {place}. {who_first} cooked, I did the dishes badly.", "Evening at {place} with {who}, talking until the last bus.",
               "Took a crumble to {place}. It didn't survive.", "{place} for dinner. We played music at each other for two hours."],
    "cinema": ["Went to the Castlegate with {who}. Cried at the end, denied it.", "Cinema with {who}. Good film, terrible seats.", "Castlegate Cinema with {who}. We talked about it all the way to the bus stop.",
               "Saw something in black and white with {who}. I loved it, they slept.", "Late film with {who}. We were two of five people in there."],
    "gig": ["{band} at the Lantern Room with {who}. Ears still ringing.", "Saw {band} with {who}. They played the slow one last and the whole room went quiet.", "Gig night: {band}. {who} knew every word and I knew about nine.",
            "{band} were so good live. Bought the T-shirt, obviously."],
    "bookclub": ["Book club. Nobody had finished it but everybody had opinions.", "Book club at Elena's pick of café. I was the only one who liked {book}.", "Book club ran late. Felix defended the ending with real passion.",
                 "Book club. Next month is {book}, so that's my evenings gone."],
    "boardgames": ["{game} with {who}. I was winning right up until I wasn't.", "Played {game} with {who}. No comment on the score.", "{who} came over and we played {game} until it got silly.", "{game} night with {who}. Won, and was not gracious about it."],
    "videogame": ["A couple of hours of {game}. Just one more go, several times.", "Played {game} and lost track of the evening in the good way.", "Bit of {game} before bed.", "Got properly stuck in {game}, and refused to look it up.",
                  "{game} and tea. Perfect low-effort evening.", "Finally got past the bit in {game} I'd been stuck on.", "{game} on the sofa until I remembered dinner."],
    "film": ["Watched {film}. Still great.", "{film} on the sofa under the big blanket.", "Put on {film} and didn't look at my phone once.", "Film night: {film}.", "Watched {film}, which I've somehow never seen. Loved it.", "{film} again. No regrets."],
    "show": ["A couple of episodes of {show}.", "{show} with dinner. Said one episode, meant three.", "Watched some {show} and fell asleep in it.", "More {show}. I'm rationing it now.", "{show}, pyjamas, done."],
    "cooking": ["Made {dish}.", "Cooked {dish}, and there's enough for tomorrow.", "{dish_cap} for dinner. Slightly burnt, still good.", "Tried making {dish}. Would make again with less salt.", "Made {dish} with the radio on.", "{dish_cap}. Used every pan in the flat."],
    "baking": ["Baked {bake}. The flat smells amazing.", "{bake_cap} turned out well for once.", "Made {bake} and gave half away before I ate it all.", "Baked {bake} from Gran's card. Not as good as Gran's."],
    "cleaning": ["Cleaned the whole flat and can see the table again.", "Did the big clean I'd been putting off.", "Laundry, hoovering, feeling like an adult."],
    "piano": ["Half an hour on the keyboard. The left hand is starting to listen.", "Practised piano. The slow piece is nearly a piece.", "Played piano with headphones on so nobody had to suffer.", "Piano. Got the hard four bars right twice in a row."],
    "plants": ["Repotted the fern, which had been judging me.", "The basil has died again. RIP basil the fifth.", "New leaf on the monstera!", "Watered everything and talked to the tomatoes."],
    "call": ["Long call with {who}.", "Rang {who} and we talked for an hour about nothing.", "{who} called. All fine there, the usual gossip.", "Caught up with {who} on the phone while doing the washing up."],
    "walk": ["Walked {walk}.", "Long walk {walk}. {sky_line}", "Went out for a walk {walk} to clear my head.", "Wandered {walk} with a podcast.", "A slow walk {walk}. {sky_line}"],
    "beach": ["Down to the beach. {sky_line}", "Walked along the sand until my ears hurt.", "Sat on the sea wall with chips and watched the dogs.", "Beach. Paddled for four seconds. It's always a mistake and I always do it.",
              "The sea was flat as a plate today. {sky_line}"],
    "museum": ["Wandered round the National Museum. Said hello to the whale.", "Museum afternoon. Spent most of it in the clocks.", "National Museum with {who}, mostly the old maps, sorry {who}."],
    "cafe": ["Coffee at {place}.", "Read {book} in {place} for an hour.", "{place} for coffee and people-watching.", "Took my notebook to {place} and drew the people in the queue.", "Bun at {place}. Two buns at {place}."],
    "theo": ["Theo came over.", "Lovely evening with Theo.", "Theo and I did nothing at all, very well.", "Theo made me laugh so hard I got hiccups.", "Theo turned up with flowers from the reduced shelf. Best kind.", "Quiet night in with Theo.",
             "Theo is learning to juggle. The flat is not safe."],
    "biscuit": ["Biscuit slept on my keyboard.", "Biscuit caught a sock and was very proud.", "Biscuit has decided four in the morning is breakfast.", "Biscuit sat in the shopping bag for an hour.", "The cat brought me a hair tie. Accepted it formally.",
                "Biscuit fell off the windowsill and pretended it was on purpose."],
    "ill": ["Rotten cold. Stayed in bed with toast and the radio.", "Still ill. Soup, blanket, self-pity.", "Throat like sandpaper. Slept most of the day.", "Bit better today, but only a bit. Didn't get dressed."],
    "tired": ["Slept badly and felt it all day.", "So tired. Everything was slightly too loud.", "Awake at four for no reason, so today was mostly coffee.", "Running on fumes."],
    "slept": ["Slept like a log.", "Best sleep in ages.", "Woke up before the alarm, actually rested."],
    "low": ["Felt a bit flat and couldn't say why.", "Not my best day. Tomorrow's another one.", "Everything was slightly uphill.", "Grumpy from start to finish.", "Felt far away from everyone today.", "One of those days where even the kettle was against me."],
    "high": ["One of the good ones.", "Really happy today.", "I want to remember this one.", "Went to bed grinning.", "Days like this make up for all the others.", "Can't think of anything I'd change."],
    "quiet": ["Quiet one.", "Not much to report.", "An ordinary day, nicely done.", "Nothing happened and it was lovely.", "Pottered about.", "A day of small jobs."],
    "weekend": ["Slow start with coffee and {book}.", "Lie-in.", "No plans at all, which was the plan.", "Pancakes for breakfast.", "Market in the morning for bread and too much cheese."],
    "travel_out": ["Off to {town}! {mode_line}", "Travelled to {town}. {mode_line}", "Bag packed, plants watered, on the way to {town}. {mode_line}"],
    "travel_back": ["Home from {town}. {mode_line} My own bed!", "Back from {town}. Sad to leave, glad of the kettle.", "Last breakfast in {town}, then the long way home. {mode_line}"],
    "away": ["{sight} in the morning, then a long lunch.", "Spent most of the day at {sight}. {sky_line}", "Went to {sight}. Took about a hundred photos of the same thing.", "Did {sight} today and earned an enormous tea.",
             "Slow breakfast, then {sight}. {sky_line}", "Got lost on the way to {sight}, and that was the best bit.", "{sight}, a bookshop, and an early night."],
    "family": ["Mum had made up the bed and Dad had made a list of things for me to fix.", "Beach walk with Dad, not saying much, which is how we like it.", "Isla and I argued about the washing up like it was 2012.",
               "Gran beat everyone at cards and showed no mercy.", "Mum got the old photos out. My fringe was a crime.", "Helped Dad in the garden. By helped I mean held the ladder."],
    "sky_clear": ["Blue sky the whole way.", "Properly sunny.", "The light was ridiculous.", "Not a cloud."],
    "sky_grey": ["Grey, but dry.", "Flat grey sky, nice and quiet.", "The hills had gone into the cloud."],
    "sky_wet": ["Got soaked.", "It rained sideways.", "Rain on and off, mostly on."],
    "sky_snow": ["Snow! Actual snow!", "Everything white and muffled."],
    "run_feel": ["Legs felt great.", "Legs like wet sand.", "Wind against me both ways, somehow.", "Saw the sun come up.", "Slow, but it counts.", "Felt like I could have kept going.", "Stitch at three, gone by four.", "A dog joined me for a bit."],
}
DISHES = ("a big pot of dal", "mushroom risotto", "Mum's fish pie", "roast tomato pasta", "a very green curry", "leek and potato soup", "bean chilli", "fried rice with everything in it",
          "miso aubergine", "shakshuka", "a tray of roast vegetables", "lentil ragù", "gnocchi with sage", "a halloumi thing")
BAKES = ("banana bread", "shortbread", "a lemon loaf", "cinnamon knots", "focaccia", "oat biscuits", "a slightly sunken Victoria sponge")
WALKS = ("along the Water of Leith", "round Arthur's Seat", "through the Botanics", "along the prom", "the long way home", "up Calton Hill")
ROUTES = {"Leith": ("round the Links and back", "along the shore", "up the Water of Leith path"), "Portobello": ("along the prom", "to Musselburgh and back", "along the prom and up through the park")}
AWAY_ROUTES = "by the water"

# Days worth writing properly: (rating, title for the summary, what they wrote)
SPECIAL = {
    "2022-09-05": (8, "Moving to Edinburgh", "Moved! Dad drove the van and Mum packed sandwiches as if we were crossing a desert. My room in Leith is small and faces the wrong way and I love it.\n\nElena, who has the big room, had left a plant and a note on the desk. Dad hugged me for slightly too long and then pretended to check the tyres.\n\nStarting this diary tonight. Let's see how long it lasts."),
    "2022-09-06": (7, "First day at Larkfield Maps", "First day at Larkfield Maps. There are eleven of us and nine kettles. Hana showed me round and Omar explained the coffee rota like it was the law.\n\nI have been given a spreadsheet of forty thousand postcodes, some of which are in the sea."),
    "2022-12-25": (8, "Christmas at home", "Christmas at Mum and Dad's. Gran won at cards, Isla burnt the sprouts, and Dad cried at the same advert as last year. I gave Mum a map of the bay I'd drawn and she's already hung it over the wrong nail.\n\nWalked down to the beach in the last of the light."),
    "2023-01-16": (3, "A very long Monday", "Dark when I left, dark when I got home, and nothing much in between. The boiler's gone, Elena's away, and I sat on the edge of the bath wondering if I should have stayed in Whitby.\n\nRang Isla. She made me list three good things. Toast, the heron, Isla."),
    "2023-08-12": (9, "Passed the driving test", "PASSED. Third go. Four minors, one of which was for hesitating at a pigeon.\n\nMarcus and Priya took me to Harbour Lights and made me explain every roundabout. Rang Dad and he said \"about time\" and then rang back a minute later to say it properly."),
    "2024-02-09": (3, "The migration went wrong", "The migration fell over at four and took half the maps with it. We got it back by eleven. Everyone was kind, which made it worse.\n\nI can't keep doing days like this. Said so out loud to Hana at the bus stop, and she said to say it to someone who can fix it."),
    "2024-02-22": (9, "Offered the developer job", "They've offered me the developer job! From March, with my name on the door if we had doors. Hana had known for a week and has been unbearable about it.\n\nI said yes before the sentence was finished."),
    "2024-06-15": (9, "Keys to the new flat", "My own front door. One bedroom, a kitchen you can stand in, and if you lean out of the window a bit further than is sensible you can see the sea.\n\nPriya and Marcus carried everything up two flights and were paid in pizza. Felix brought a fern. Sat on the floor when they'd gone and listened to nobody else's washing machine."),
    "2024-11-16": (8, "Someone new at Priya's", "Dinner at Priya's, eight of us round a table for four. I was put next to someone called Theo, who builds stage sets and thinks maps are \"just very serious drawings\".\n\nWalked to the bus the long way. Mostly smiling."),
    "2025-02-08": (10, "It's official with Theo", "Walked from one end of the beach to the other with Theo and then back again because neither of us wanted to say goodbye. So that's that, then. We're a thing.\n\nMy face hurts. It was four degrees and I didn't notice."),
    "2025-05-25": (10, "The half marathon", "2 hours, 4 minutes, 31 seconds. I ran a half marathon!\n\nWanted to stop at mile nine, and then there were Theo and Priya with a banner that said GO ON THEN. Cried a bit at the finish and a stranger gave me an orange. Can't do stairs. Worth it."),
    "2025-09-09": (10, "Sunset over Lisbon", "The best day of the holiday. Custard tarts for breakfast, the tram that goes round corners it shouldn't, and then all afternoon getting lost in Alfama.\n\nWatched the sun go down from a wall with Theo and a paper bag of cherries. Nobody said anything for about twenty minutes."),
    "2026-01-19": (3, "Bad news about Gran", "Mum rang at lunch. Gran's had a fall. She's all right, she's in hospital being rude to the doctors, but Mum's voice went thin and I've had a stone in my stomach since.\n\nTheo came straight over and made soup and didn't try to fix it."),
    "2026-02-01": (8, "Gran is home", "Gran's home! She rang me herself to complain about the hospital custard. New walking stick, already named Gerald.\n\nWent out along the prom afterwards and felt about a stone lighter."),
    "2026-03-07": (10, "Biscuit comes home", "We have a cat. He's called Biscuit, he's three, he's ginger with one white foot, and he has already been sick on the rug.\n\nHe spent four hours behind the washing machine and then walked out and sat on Theo as if he'd paid for him. Completely in love."),
    "2026-08-25": (9, "On top of Catbells", "Up Catbells with everyone. Marcus carried the flask, Priya carried the conversation, and Theo carried on about the view until there wasn't one, because the cloud came down.\n\nThen it lifted, all at once, and there was the whole lake. We just stood there."),
    "2026-12-25": (9, "Christmas, with Gerald", "Christmas in Whitby. Theo has now been fully absorbed and was made to do the sprouts. Gran won at cards again, with Gerald the walking stick hooked over the chair like a second player.\n\nMum's still got my map over the wrong nail. It's four years old now."),
}

# What the entries above say about where they were and what the weather did.
SIGHTS = {"2025-09-09": "Alfama", "2026-08-25": "Catbells", "2022-12-25": "West Cliff Beach"}
WEATHER = {"2025-02-08": (4.2, -1.1, 0.0, "mostly clear"), "2026-08-25": (15.8, 9.9, 0.0, "partly cloudy")}  # high, low, rain, sky

YEARS = {
    2022: ("A new city, one box at a time", [
        ("The van", "You moved to Edinburgh on 5 September, into a small room in Leith, and started at Larkfield Maps the next day. The diary began that night too, and you wondered how long it would last."),
        ("Finding your feet", "Autumn was new streets, new people and forty thousand postcodes. Elena from the big room became a friend, and by October the two of you were off to Glasgow for the weekend. November was harder: short days, and quieter entries."),
        ("Home for Christmas", "You took the train down the coast on the 23rd and gave Mum a map of the bay, hung over the wrong nail ever since.")]),
    2023: ("The year Edinburgh became home", [
        ("A dark start", "January was the lowest month of the year. The boiler broke, the commute was dark at both ends, and on the 16th you wondered if you should have stayed in Whitby."),
        ("Friends by summer", "Climbing with Marcus turned into a habit, and Priya came with him. In July the three of you spent a week in Oban, and the ratings stayed high well into August."),
        ("Third time lucky", "You passed your driving test on 12 August, at the third go, with a minor for hesitating at a pigeon."),
        ("Heads down", "Work got heavier towards the end of the year as the big data migration began.")]),
    2024: ("A new job and your own front door", [
        ("The migration", "February was the hardest stretch. The migration went wrong on the 9th, and you said out loud that you couldn't keep doing days like that. Two weeks later you were offered the developer job."),
        ("Moving in", "On 15 June you got the keys to the flat in Portobello, within leaning distance of the sea. The beach shows up all summer, and so do your runs along the prom."),
        ("Skye, and after", "A week on Skye with Priya, Marcus and Felix was the high point of August. In November, at a crowded dinner at Priya's, you were put next to Theo.")]),
    2025: ("Theo, a finish line and Lisbon", [
        ("Four degrees", "You and Theo got together on 8 February, walking up and down the beach because neither of you wanted to go home. It was the start of the best-rated spring in the diary."),
        ("Twenty-one kilometres", "Training filled the early mornings until 25 May, when you ran your first half marathon in 2:04:31, past a banner that said GO ON THEN."),
        ("Custard tarts", "In September you had a week in Lisbon. You called the 9th the best day of the holiday."),
        ("Slowing down", "The end of the year was quieter, with more Hades, more soup, and Theo's first Christmas in Whitby.")]),
    2026: ("Gran, Gerald and a ginger cat", [
        ("A worrying winter", "Gran's fall on 19 January hung over the start of the year. She was home by 1 February, with a walking stick called Gerald."),
        ("Biscuit", "On 7 March you brought home Biscuit, a ginger cat with one white foot. He's hardly been out of the diary since."),
        ("Over the lakes", "You spent the last week of August in Keswick with Theo, Priya and Marcus. The cloud lifted at the top of Catbells just in time."),
        ("Round the table", "The year ended where the others did, in Whitby, with Gran winning at cards.")]),
}
