"""Makes up a diary: every day from story.START to today, in the files aboleth keeps.

The same day always comes out the same, so the diary only grows by a day each morning. Everything comes from story.py
and random numbers. It never looks at a real diary."""

import json
import math
import os
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from itertools import pairwise
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

import story as s
from collect import document
from store import dump_list, dump_scalar, write_annotations
from summarise import write_page

TZ = ZoneInfo(s.ZONE)
PULSE_DAYS = 100  # days whose heart rate is kept for every few minutes, for the graph
SPEED = {"walking": 4.8, "bus": 17, "cycling": 15, "train": 110, "driving": 72, "flying": 620}  # km/h
SIGNED = "this demo, as an example"
DAY = 1440


def dice(*what):
    return Random("/".join(map(str, what)))


def iso(text):
    return date.fromisoformat(text)


def clock(minute):
    return f"{int(minute) // 60 % 24:02}:{int(minute) % 60:02}"


def length(minutes):
    minutes = round(minutes)
    return f"{minutes // 60}h {minutes % 60:02}m" if minutes >= 60 else f"{minutes}m"


def and_list(names):
    names = list(names)
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]])) if names else ""


def cap(text):
    return text[:1].upper() + text[1:]


def current(rows, day):
    """The last of [(from, thing)] to have begun."""
    return [thing for since, thing in rows if since <= day.isoformat()][-1]


def moment(day, minute):
    """Seconds since 1970 of a minute of a day, which can be before or after it."""
    return datetime.combine(day, time(), TZ).timestamp() + minute * 60


def km_between(a, b):
    (lat, lon), (lat2, lon2) = a, b
    return math.hypot((lat2 - lat) * 111.2, (lon2 - lon) * 111.2 * math.cos(math.radians((lat + lat2) / 2)))


# ---------- what's known before a day comes ----------

def trips():
    for since, until, town, who in s.TRIPS:
        yield iso(since), iso(until), town, who
    last = iso(s.TRIPS[-1][1]).year
    for year in range(last + 1, last + 30):
        for since, until, town, who in s.LATER:
            yield iso(f"{year}-{since}"), iso(f"{year}-{until}"), town, who


TRIPS = list(trips())


def trip_on(day):
    return next((trip for trip in TRIPS if trip[0] <= day <= trip[1]), None)


def easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(year, f // 31, f % 31 + 1)


def day_off(day):
    return day.weekday() >= 5 or bool(trip_on(day)) or (day.month, day.day) in ((12, 24), (12, 25), (12, 26), (12, 27), (12, 28), (12, 29), (12, 30), (12, 31), (1, 1), (1, 2)) \
        or day in (easter(day.year) - timedelta(days=2), easter(day.year) + timedelta(days=1)) or dice("leave", day).random() < .02


def ill_on(day):
    for back in range(4):
        then = day - timedelta(days=back)
        r = dice("ill", then)
        if r.random() < .006 * (1.8 if then.month in (11, 12, 1, 2, 3) else .7) and back < r.randint(2, 4):
            return not trip_on(day) and day.isoformat() not in s.SPECIAL and day != s.RACE
    return False


def events_on(day):
    """[(start or None, end, title)] in the calendar."""
    r, found, trip = dice("events", day), [], trip_on(day)
    if (day.month, day.day) in s.BIRTHDAYS and not (s.BIRTHDAYS[day.month, day.day] == "Theo's birthday" and day < s.THEO):
        found.append((None, None, s.BIRTHDAYS[day.month, day.day]))
    if trip:
        found.append((None, None, "Christmas at Mum and Dad's" if day.month == 12 else trip[2]))
        return found
    weekday, off = day.weekday(), day_off(day)
    if not off and weekday == 0:
        found.append((600, 645, "Planning"))
    if not off and weekday == 4 and day.isocalendar().week % 2:
        found.append((900, 960, "Show and tell"))
    if not off and r.random() < .16:
        found.append((r.choice((660, 690, 840, 870)), None, r.choice(("One to one with Hana", "Design review", "Call with the printers", "Hillwalkers' feedback"))))
        start, _, title = found[-1]
        found[-1] = start, start + 45, title
    if r.random() < .012 and weekday < 5:
        found.append((r.choice((505, 1005)), None, r.choice(("Dentist", "Eye test", "Doctor"))))
        found[-1] = found[-1][0], found[-1][0] + 30, found[-1][2]
    if weekday == 5 and day.isocalendar().week % 7 == 0:
        found.append((630, 675, "Haircut"))
    if day >= s.BISCUIT and day.day == 7 and day.month in (3, 9):
        found.append((1035, 1060, "Vet: Biscuit"))
    evening = None
    if (day.month, day.day) == (12, 31):
        evening = 1140, 1510, "Hogmanay at Marcus's"
    elif weekday == 2 and day.day <= 7:
        evening = 1140, 1260, "Book club"
    elif weekday == 3 and not (day.month == 12 and day.day > 18) and r.random() < .72:
        evening = 1110, 1230, "Climbing"
    elif weekday in (4, 5) and r.random() < .13:
        evening = 1170, 1350, f"Gig: {r.choice(s.BANDS)}"
    elif weekday in (4, 5) and r.random() < .17:
        evening = 1140, 1380, "Dinner at " + r.choice(("Priya's", "Marcus's"))
    if evening and not ill_on(day):
        found.append(evening)
    return sorted(found, key=lambda e: e[0] or 0)


def weather_on(day):
    """Edinburgh's kind of weather, changing slowly from day to day. Made up, not looked up."""
    def drift(what, days):
        return sum(dice(what, day - timedelta(days=n)).gauss(0, 1) for n in range(days)) / math.sqrt(days)
    season = -math.cos((day.timetuple().tm_yday - 25) / 365.25 * 2 * math.pi)
    high = 12.6 + 6.3 * season + 2.3 * drift("warmth", 4)
    low = high - 5.6 - dice("low", day).uniform(0, 2.5) + .6
    wet = drift("wet", 2) - .12 * season
    r = dice("sky", day)
    rain = 0.0
    if wet > .55:
        rain = round((wet - .4) * r.uniform(2, 7), 1)
        sky = "snow" if high < 3 else "thunderstorm" if wet > 2.1 and high > 17 else "heavy rain" if rain > 9 else "rain" if rain > 4 else r.choice(("light rain", "light showers", "showers"))
    elif wet > .25:
        sky, rain = r.choice(("light drizzle", "drizzle")), round(r.uniform(.1, .9), 1)
    elif wet > -.45:
        sky = r.choice(("overcast", "overcast", "partly cloudy", "fog" if high < 14 else "overcast"))
    else:
        sky = r.choice(("clear", "mostly clear", "partly cloudy"))
    high, low, rain, sky = s.WEATHER.get(day.isoformat(), (high, low, rain, sky))
    trip = trip_on(day)
    if trip and trip[2] == "Lisbon":
        high, low, rain, sky = high + 11, low + 11, 0.0, "clear"
    kind = "snow" if sky == "snow" else "wet" if rain else "grey" if sky in ("overcast", "fog") else "clear"
    return {"sky": sky, "kind": kind, "high": round(high, 1), "low": round(low, 1), "rain": rain, "sun": sun(day)}


def sun(day):
    lat, lon = map(math.radians, s.LOCATION)
    n = (day - date(2000, 1, 1)).days
    mean = math.radians((357.529 + .98560028 * n) % 360)
    ecliptic = mean + math.radians(1.915 * math.sin(mean) + .02 * math.sin(2 * mean) + 282.937)
    noon = 12 - s.LOCATION[1] / 15 - 24 * (.0053 * math.sin(mean) - .0069 * math.sin(2 * ecliptic)) * -1
    tilt = math.asin(math.sin(ecliptic) * math.sin(math.radians(23.44)))
    half = math.degrees(math.acos((math.sin(math.radians(-.833)) - math.sin(lat) * math.sin(tilt)) / (math.cos(lat) * math.cos(tilt)))) / 15
    midnight = datetime.combine(day, time(), timezone.utc)
    return [(midnight + timedelta(hours=noon + way * half)).astimezone(TZ).strftime("%H:%M") for way in (-1, 1)]


# ---------- one day ----------

class Day:
    """What happened on a day, in minutes since its midnight."""

    def __init__(self, day):
        self.day, self.r = day, dice("day", day)
        self.ticks = {key: [] for key in ("people", "games", "out_and_about", "at_home", "work", "felt", "goals")}
        self.stops, self.legs, self.music, self.watched, self.played = [], [], [], [], []
        self.commits, self.changed, self.done, self.spent, self.workouts = [], [], [], [], []
        self.busy = []  # (from, to, heart rate, steps a minute)
        self.notes = []  # (file, how its line ends, note)
        self.lines, self.text, self.rating, self.song, self.summary = [], "", None, "", None
        self.weather, self.events = weather_on(day), events_on(day)

    def tick(self, group, *names):
        self.ticks[group] += [name for name in names if name not in self.ticks[group]]

    def pay(self, minute, pounds, name, kind):
        self.spent.append((minute, round(pounds * 100), name, kind))

    # moving about

    def begin(self, place, minute):
        self.here, self.since = place, minute

    def go(self, place, leave, mode=None, way=()):
        """Set off for somewhere at a time, and return when you get there."""
        spots = [self.here[1], *way, place[1]]
        km = sum(km_between(a, b) for a, b in pairwise(spots)) * (1 if mode == "flying" else 1.15)
        mode = mode or ("walking" if km < 2.2 else "bus")
        arrive = leave + max(3, km / SPEED[mode] * 60 + {"bus": 6, "flying": 25}.get(mode, 0))
        if leave > self.since:
            self.stops.append((self.since, leave, *self.here))
        self.legs.append((leave, arrive, mode, km, self.trace(spots, mode)))
        if mode == "walking":
            self.busy.append((leave, arrive, 104, 108))
        self.here, self.since = place, arrive
        return arrive

    @staticmethod
    def trace(spots, mode):
        """A line through some places that wanders like a road. The same journey always wanders the same way."""
        points = [spots[0]]
        for a, b in pairwise(spots):
            low, high = sorted((a, b))
            r, km = dice("road", low, high, mode), km_between(a, b)
            n = 24 if mode == "flying" else max(4, min(40, int(km * (6 if km < 20 else .6))))
            waves = [(r.uniform(-1, 1) / k, k, r.uniform(0, 6)) for k in (1, 2, 3, 5)]
            size = .12 if mode == "flying" else .07 if km < 20 else .035
            part = []
            for i in range(1, n):
                f = i / n
                off = size * math.sin(math.pi * f) * sum(w * math.sin(k * math.pi * f * 2 + p) for w, k, p in waves)
                part.append((low[0] + (high[0] - low[0]) * f + (high[1] - low[1]) * off * .56, low[1] + (high[1] - low[1]) * f - (high[0] - low[0]) * off * 1.8))
            points += (part if a == low else part[::-1]) + [b]
        return points

    def loop(self, leave, km, minutes, heading):
        """Out and back to where you are, on foot."""
        lat, lon = self.here[1]
        reach = km / 2.3 / 111.2
        far = lat + reach * math.sin(heading), lon + reach * math.cos(heading) * 1.78
        if leave > self.since:
            self.stops.append((self.since, leave, *self.here))
        way = self.trace([self.here[1], far], "walking")
        shift = reach * .06
        back = [(a + shift * math.sin(math.pi * i / len(way)), b + shift * math.sin(math.pi * i / len(way))) for i, (a, b) in enumerate(way)][::-1]
        self.legs.append((leave, leave + minutes, "walking", km, way + back))
        self.since = leave + minutes
        return self.since

    # heart rate and steps, in slots of ten minutes from when the day began

    def body(self, bed, resting):
        slots, r = [], dice("body", self.day)
        for at in range(int(self.start) // 10 * 10, int(bed) // 10 * 10, 10):
            doing = [(rate, pace) for since, until, rate, pace in self.busy if since < at + 10 and until > at]
            if at < self.wake:
                slots.append((at, resting + r.gauss(-1, 2) + (5 if (at // 90) % 2 else 0), 0))
            elif doing:
                rate, pace = max(doing)
                slots.append((at, rate + r.gauss(0, 5), max(0, int(pace * 10 * r.uniform(.75, 1.05)))))
            else:
                slots.append((at, resting + 15 + r.gauss(0, 5), int(max(0, r.gauss(18, 45)))))
        self.slots = [(at, max(44, round(rate)), steps) for at, rate, steps in slots]


class Life:
    """Goes through the days in order, since some things carry on from one to the next."""

    def __init__(self, today):
        self.today, self.days = today, {}
        self.used = {}  # a line -> how many days in it was last used
        self.show = (None, 0)
        self.bed = -40.0
        self.run_break = 0
        for n in range((today - s.START).days + 1):
            day = s.START + timedelta(days=n)
            self.n = n
            self.days[day] = self.live(day)

    def home(self, day):
        return "Home", (s.PORTOBELLO if day >= s.MOVED else s.LEITH)

    def say(self, d, key, **words):
        """One of the lines about something, going for those not used for longest."""
        lines = [line for line in s.LINES[key] if not ("{who_first}" in line and not words.get("who_first"))]
        lines.sort(key=lambda line: (self.used.get(line, -1), dice(line, d.day).random()))
        line = lines[min(int(d.r.random() ** 2 * 3), len(lines) - 1)]
        self.used[line] = self.n
        return " ".join(line.format(**words).split())

    def sky(self, d):
        return self.say(d, f"sky_{d.weather['kind']}")

    def pick_people(self, d, among, least=1, most=2):
        among = [name for name in among if name != "Theo" or d.day >= s.THEO]
        people = d.r.sample(among, min(len(among), d.r.randint(least, most)))
        d.tick("people", *people)
        return people

    # what a day is made of

    def live(self, day):
        d, r = Day(day), dice("life", day)
        d.start, home, trip = self.bed, self.home(day), trip_on(day)
        d.off, d.ill, d.trip = day_off(day), ill_on(day), trip
        weekday, special = day.weekday(), s.SPECIAL.get(day.isoformat())
        rise = 7 * 60 - 5 if not d.off else 8 * 60 + 30
        d.wake = max(d.start + 200, r.gauss(rise + (70 if d.ill else 0), 24 if not d.off else 42))
        d.awake = max(3, r.gauss(24, 12)) + (r.uniform(30, 90) if r.random() < .09 else 0)
        d.slept = max(180, d.wake - d.start - d.awake)
        lodging = s.AWAY[trip[2]][2] if trip else None
        d.begin(lodging if trip and day > trip[0] else home if day != s.START else ("Mum and Dad's", (54.4790, -0.6250)), d.start)
        self.evening_late = 0
        d.project = current(s.PROJECTS, day)
        if day == s.START:
            d.go(home, 600, "driving", s.AWAY["Whitby"][1][::-1])
            d.tick("people", "Mum", "Dad")
        elif trip:
            self.away(d, r)
        elif d.ill:
            d.tick("felt", "ill")
            d.lines.append(self.say(d, "ill"))
        elif d.off:
            self.free(d, r)
        else:
            self.work(d, r)
        if not trip and not d.ill:
            self.evening(d, r)
        if not trip and day.day == 1:
            for minute, pounds, name, kind in ((362, 780 if day >= s.MOVED else 560, "Rent", "bills"), (365, 38.5, "Brightwater Energy", "bills"),
                                               (365, 11, "Pocket Mobile", "bills"), (366, 10.99, "Castlegate Cinema Club", "entertainment")):
                d.pay(minute, pounds, name, kind)
        self.pastimes(d, r)
        self.finish(d, r, special)
        return d

    def work(self, d, r):
        day, words = d.day, {"project": d.project, "project_cap": cap(d.project)}
        d.remote = day.weekday() in (0, 4) or r.random() < .08
        busy_month = f"{day:%Y-%m}" in ("2023-12", "2024-01", "2024-02", "2024-11", "2025-06", "2026-10")
        d.late = r.random() < (.24 if busy_month else .06)
        d.finish = 1055 + (r.uniform(70, 150) if d.late else r.gauss(5, 14))
        if d.remote:
            d.tick("work", "worked from home")
            if d.r.random() < .45:
                cafe = s.CAFES[day >= s.MOVED]
                at = d.go((cafe, s.PLACES[cafe]), 745 + r.uniform(0, 40))
                d.pay(at + 5, r.choice((3.4, 3.6, 6.9, 7.5, 8.2)), cafe, "eating out")
                d.tick("out_and_about", "café")
                d.go(self.home(day), at + r.uniform(25, 50))
        else:
            d.tick("work", "office")
            at = d.go(("Larkfield Maps", s.PLACES["Larkfield Maps"]), max(d.wake + 45, 500 + r.gauss(0, 10)))
            d.pay(d.legs[-1][0] + 4, 2, "Forth Buses", "transport")
            if r.random() < .6:
                d.pay(at + 4, r.choice((2.9, 3.2, 3.4)), "Fettle & Crumb", "eating out")
            if r.random() < .55:
                d.pay(765 + r.uniform(0, 35), r.choice((4.5, 5.25, 6.8, 7.4)), r.choice(("Soup Dragon Kitchen", "Meadow Deli", "Noodle Lane")), "eating out")
                d.busy.append((765, 785, 98, 85))
            self.colleagues = self.pick_people(d, ("Hana", "Omar"), 1, 2) if r.random() < .8 else []
        if d.late:
            d.tick("work", "worked late")
            if r.random() < .5:
                d.tick("felt", "stressed")
        d.lines.append(self.say(d, "remote" if d.remote else "office", **words))
        if d.late:
            d.lines.append(self.say(d, "late"))
        for _ in range(r.choice((0, 0, 1, 1, 2, 3))):
            d.changed.append((r.uniform(560, 1000), f"changed Work notes/{cap(d.project.removeprefix('the '))}.md", 1))
        if not d.remote:
            d.left = d.finish

    def free(self, d, r):
        day, weekday = d.day, d.day.weekday()
        if weekday < 5:
            d.tick("work", "day off")
        d.lines.append(self.say(d, "weekend", book=self.book(day))) if r.random() < .4 else None
        t = d.wake + r.uniform(75, 130)
        fine = d.weather["kind"] in ("clear", "grey")
        beach = day == s.THEO
        plans = r.sample(["walk", "cafe", "museum", "beach", "cleaning", "baking", "plants", "shop", "books"], 9)
        weights = {"walk": .5 if fine else .2, "cafe": .45, "museum": .06 if fine else .2, "beach": (.45 if day >= s.MOVED else .15) if fine else .06,
                   "cleaning": .35, "baking": .22, "plants": .12, "shop": .5, "books": .1}
        home = self.home(day)
        for plan in ["beach"] if beach else [p for p in plans if r.random() < weights[p]][:3]:
            who = self.pick_people(d, ("Theo", "Theo", "Priya", "Elena", "Felix"), 1, 1) if r.random() < .45 else []
            if plan == "walk":
                where = r.choice(s.WALKS[:4] if day >= s.MOVED else (s.WALKS[0], s.WALKS[1], s.WALKS[4], s.WALKS[5]))
                spot = {"along the Water of Leith": "Royal Botanic Garden", "round Arthur's Seat": "Holyrood Park", "through the Botanics": "Royal Botanic Garden",
                        "along the prom": "Portobello Beach"}.get(where, "Holyrood Park")
                at = d.go((spot, s.PLACES[spot]), t)
                t = at + r.uniform(50, 110)
                d.busy.append((at, t - 10, 102, 88))
                d.tick("out_and_about", "walk")
                d.lines.append(self.say(d, "walk", walk=where, sky_line=self.sky(d)))
            elif plan in ("cafe", "museum", "beach", "books"):
                spot = {"cafe": r.choice(s.CAFES), "museum": "National Museum", "beach": "Portobello Beach", "books": "Corner Shelf Books"}[plan]
                at = d.go((spot, s.PLACES[spot]), t)
                t = at + r.uniform(40, 100)
                if plan == "cafe":
                    d.pay(at + 6, r.choice((3.6, 6.9, 7.5, 9.8, 12.4)), spot, "eating out")
                    d.tick("out_and_about", "café")
                    d.lines.append(self.say(d, "cafe", place=spot, book=self.book(day)))
                elif plan == "books":
                    d.pay(at + 30, r.choice((8.99, 9.99, 10.99, 18.5)), spot, "shopping")
                    d.notes.append(("spending", f"{spot} (shopping)", r.choice(("Didn't need it. Bought it anyway.", "For Gran.", "Next book club book."))))
                else:
                    d.busy.append((at, t - 15, 96, 60))
                    d.tick("out_and_about", plan)
                    d.lines.append(self.say(d, plan, who=(who or ["Felix"])[0], sky_line=self.sky(d)))
                    if plan == "museum" and not who:
                        d.tick("people", "Felix")
            elif plan == "shop":
                at = d.go(("Greenhill Foods", s.PLACES["Greenhill Foods"]), t)
                d.pay(at + 25, r.uniform(18, 52), "Greenhill Foods", "groceries")
                t = d.go(home, at + 32)
            else:
                t = d.go(home, t) if d.here[0] != "Home" else t
                d.tick("at_home", plan)
                word = r.choice(s.BAKES)
                d.lines.append(self.say(d, plan, bake=word, bake_cap=cap(word)))
                d.busy.append((t, t + 45, 88, 30))
                t += r.uniform(60, 110)
            t += r.uniform(10, 40)
        if d.here[0] != "Home":
            d.go(home, max(t, d.since + 15))

    def away(self, d, r):
        since, until, town, who = d.trip
        mode, way, lodging, sights = s.AWAY[town]
        home = self.home(d.day)
        d.tick("out_and_about", "away")
        d.tick("people", *who)
        family = town == "Whitby"
        if family:
            d.tick("people", *r.sample(("Mum", "Dad", "Isla", "Gran"), r.randint(2, 4)))
        station = "Edinburgh Airport" if mode == "flying" else "Waverley Station"
        if d.day == since:
            if mode == "driving":
                d.go(lodging, 560 + r.uniform(0, 40), mode, way)
            else:
                at = d.go((station, s.PLACES[station]), 500 + r.uniform(0, 60))
                d.go(lodging, at + (95 if mode == "flying" else 18), mode, way)
            d.pay(d.legs[0][0] - 20, r.uniform(24, 60), {"train": "East Line Trains", "driving": "Pentland Car Hire", "flying": "Airport Tram"}[mode], "transport")
            d.lines.append(self.say(d, "travel_out", town=town, mode_line={"train": "Window seat, sea on the left.", "driving": "Drove most of it, singing.", "flying": "Queued for a bun at the airport."}[mode]))
        t = max(d.since + 60, d.wake + 90, 600 + r.uniform(0, 40))
        plans = r.sample(list(sights), 1 if d.day == until else min(len(sights), r.randint(1, 3)))
        if must := s.SIGHTS.get(d.day.isoformat()):
            plans = [must]
        for sight in plans:
            if t > (720 if d.day == until else 1200):
                break
            at = d.go((sight, sights[sight]), t, None if km_between(d.here[1], sights[sight]) < 3 else "bus" if mode != "driving" else "driving")
            t = at + r.uniform(70, 150)
            d.busy.append((at, t - 20, 100, 75))
            pub = sight in ("The Moorcock", "The Copper Kettle", "The Tin Whistle", "The Net Loft", "The Salt Bothy", "The Wet Boot", "Café Lykke", "Pastelaria Azul")
            d.pay(at + 15, r.uniform(9, 34) if pub else r.uniform(3, 14), sight if pub else r.choice(("Ice cream van", "Gift shop", "Harbour kiosk")), "eating out" if pub else "holidays")
            if pub:
                d.tick("out_and_about", "meal out")
            elif len(d.lines) < 3:
                d.lines.append(self.say(d, "away", sight=sight, sky_line=self.sky(d)))
        if family and d.day != since:
            d.lines.append(self.say(d, "family"))
        if d.day == until:
            leave = max(840, d.since + 30)
            if mode == "driving":
                d.go(home, leave, mode, way[::-1])
            else:
                at = d.go((station, s.PLACES[station]), leave, mode, way[::-1])
                d.go(home, at + 12)
            d.lines.append(self.say(d, "travel_back", town=town, mode_line={"train": "Slept from Newcastle." if town in ("Whitby", "York") else "Train all to ourselves.",
                                                                          "driving": "Long drive, good snacks.", "flying": "Landed in drizzle."}[mode]))
        elif d.here[0] != lodging[0]:
            d.go(lodging, d.since + r.uniform(60, 140))

    def book(self, day):
        return s.BOOKS[(day.year * 12 + day.month) * 7 % len(s.BOOKS)]

    def evening(self, d, r):
        day, weekday, home = d.day, d.day.weekday(), self.home(d.day)
        plan = next((event for event in d.events if event[0] and event[0] >= 1100), None)
        t = getattr(d, "left", None) or 1090
        friends = ("Priya", "Marcus", "Elena", "Felix", "Theo", "Theo")
        first = d.lines.append
        if plan:
            start, end, title = plan
            if title == "Climbing":
                at = d.go(("Gable Wall Climbing", s.PLACES["Gable Wall Climbing"]), max(d.since, start - 45), None)
                d.busy.append((at + 5, end, 122, 25))
                d.workouts.append((max(at + 5, start), end - at - 10, "Indoor Climbing", ""))
                d.pay(at + 2, 9.5, "Gable Wall Climbing", "personal care")
                d.tick("people", "Marcus")
                d.tick("out_and_about", "climbing")
                first(self.say(d, "climbing"))
                d.go(home, end + 5)
            elif title == "Book club":
                cafe = s.CAFES[day.month % 2]
                at = d.go((cafe, s.PLACES[cafe]), max(d.since, start - 35))
                d.pay(at + 8, r.choice((6.4, 8.9, 11.2)), cafe, "eating out")
                d.tick("people", "Elena", "Felix")
                first(self.say(d, "bookclub", book=self.book(day)))
                d.go(home, end)
            elif title.startswith("Gig"):
                who = self.pick_people(d, friends, 1, 2)
                at = d.go(("The Lantern Room", s.PLACES["The Lantern Room"]), max(d.since, start - 40))
                d.pay(at + 25, r.uniform(9, 22), "The Lantern Room", "entertainment")
                d.busy.append((at + 60, end, 98, 35))
                d.tick("out_and_about", "gig")
                first(self.say(d, "gig", band=title[5:], who=and_list(who)))
                d.go(home, end)
                self.evening_late = end + 45
            else:
                place = "Marcus's" if "Marcus" in title else "Priya's"
                host = place[:-2]
                d.tick("people", host)
                who = self.pick_people(d, [f for f in friends if f != host], 1, 2)
                d.go((place, s.PLACES[place]), max(d.since, start - 35))
                first("Hogmanay at Marcus's. Fireworks from the roof, a terrible Auld Lang Syne, and a kiss on both cheeks from everybody." if "Hogmanay" in title
                      else self.say(d, "dinner", place=place, who=and_list([host, *who]), who_first=host))
                d.go(home, end)
                self.evening_late = end + 45
            return
        roll = r.random()
        social = .34 if weekday in (4, 5) else .14
        late = getattr(d, "late", False)
        if late:
            roll = 1
        if roll < social:
            who = self.pick_people(d, friends if weekday != 3 else (*friends, "Hana", "Omar"), 1, 2)
            kind = r.choice(("pub", "pub", "meal", "cinema"))
            place = "Castlegate Cinema" if kind == "cinema" else r.choice(s.PUBS if kind == "pub" else s.MEALS)
            at = d.go((place, s.PLACES[place]), max(t, d.since, 1105))
            d.pay(at + r.uniform(15, 50), {"pub": r.uniform(5, 26), "meal": r.uniform(14, 36), "cinema": r.uniform(4, 12)}[kind], place, "entertainment" if kind == "cinema" else "eating out")
            d.tick("out_and_about", {"meal": "meal out"}.get(kind, kind))
            first(self.say(d, kind, place=place, who=and_list(who)))
            until = d.go(home, at + r.uniform(110, 200))
            self.evening_late = until + 35
            return
        if d.here[0] != "Home":
            stop = d.go(home, max(t, d.since))
            d.pay(d.legs[-1][0] + 3, 2, "Forth Buses", "transport")
        else:
            stop = max(1090, d.since)
        if r.random() < .3:
            at = d.go(("Greenhill Foods", s.PLACES["Greenhill Foods"]), stop + 10)
            d.pay(at + 14, r.uniform(5, 24), "Greenhill Foods", "groceries")
            d.go(home, at + 20)
        if day >= s.THEO and r.random() < .42:
            d.tick("people", "Theo")
            if r.random() < .5:
                first(self.say(d, "theo"))
        t = max(1140, d.since)
        chosen = r.sample(["cooking", "cooking", "piano", "call", "boardgames"], 2)
        for thing in set(chosen):
            if r.random() > {"cooking": .5, "piano": .22, "call": .2, "boardgames": .22 if weekday in (4, 5, 6) else .06}[thing]:
                continue
            if thing == "cooking":
                dish = r.choice(s.DISHES)
                d.tick("at_home", "cooking")
                first(self.say(d, "cooking", dish=dish, dish_cap=cap(dish)))
                d.busy.append((t, t + 40, 86, 22))
            elif thing == "piano":
                d.tick("at_home", "piano")
                first(self.say(d, "piano"))
            elif thing == "call":
                who = r.choice(("Mum", "Isla", "Gran", "Mum", "Isla"))
                d.tick("people", who)
                d.tick("at_home", "long call")
                first(self.say(d, "call", who=who))
            else:
                who = [name for name in d.ticks["people"] if name in friends] or self.pick_people(d, friends, 1, 2)
                game = r.choice(s.TABLETOP if len(who) > 1 else ("Wingspan", "Azul", "chess"))
                d.tick("games", game)
                d.tick("at_home", "board games")
                first(self.say(d, "boardgames", game=game, who=and_list(who)))

    def pastimes(self, d, r):
        """Exercise, screens, music and the rest of what gets collected."""
        day, home = d.day, d.here[0] == "Home"
        special = day.isoformat() in s.SPECIAL
        training = date(2025, 1, 20) <= day <= date(2025, 5, 24)
        fit = min(1, (day - s.START).days / 900)
        chance = {1: .5, 5: .5, 3: .15, 6: .2}.get(day.weekday(), .08) * (.5 + fit * .7) * (1.5 if training else 1) * (.5 if day.month in (11, 12, 1) and not training else 1)
        d.km = None
        if day == s.RACE:
            d.km, minutes = 21.1, 124.5
            at = 600
        elif day != s.START and not d.ill and d.weather["rain"] < 9 and d.wake < 560 and r.random() < chance * (.5 if d.trip else 1):
            d.km = round(r.uniform(3, 5.6) + fit * 1.6 + (r.uniform(0, 8) if training and d.off else 0), 2)
            minutes, at = d.km * r.gauss(6.35 - fit * .6, .15), d.wake + 12
        # Runs are before anything else, so they fit between getting up and the first journey.
        first = d.stops[0][1] if d.stops else 1e9
        if d.km and (day == s.RACE or at + minutes + 10 < first or not d.stops):
            d.workouts.append((at, minutes, "Outdoor Run", f", {d.km:.2f} km"))
            d.busy.append((at, at + minutes, 156, 164))
            later = d.stops, d.here, d.since
            began = d.stops[0] if d.stops else (d.start, None, *d.here)
            d.stops, d.here, d.since = [], began[2:], d.start
            d.loop(at, d.km, minutes, dice("way", day.weekday(), home).uniform(-.4, .9))
            if later[0]:
                d.stops += [(d.since, began[1], *began[2:]), *later[0][1:]]
                d.here, d.since = later[1:]
            d.tick("out_and_about", "run")
            where = s.AWAY_ROUTES if d.trip else r.choice(s.ROUTES["Portobello" if day >= s.MOVED else "Leith"])
            if day != s.RACE:
                d.lines.insert(0, self.say(d, "run", km=f"{d.km:.1f}".removesuffix(".0"), route=where, run_feel=self.say(d, "run_feel")))
        else:
            d.km = None
        if not d.trip and not d.ill and not d.km and day.weekday() in (0, 6) and r.random() < .2 and d.wake + 15 + 75 < first:
            at, minutes = d.wake + 20, r.uniform(28, 44)
            d.workouts.append((at, minutes, "Pool Swim", f", {r.choice((800, 1000, 1200))} m"))
            d.busy.append((at, at + minutes, 128, 0))
            d.pay(at - 4, 5.2, "The Swim Centre", "personal care")
            d.tick("out_and_about", "swim")
            d.lines.insert(0, self.say(d, "swim"))
        # screens, once back in for the night
        t = max(1185, d.since + 25)
        free = home and self.evening_late == 0
        if (free and t < 1290 and r.random() < .72) or d.ill:
            t = 700 if d.ill else t
            if r.random() < .42:
                game, minutes = current(s.PLAYING, day), r.uniform(35, 150)
                d.played.append((game, minutes, t, t + minutes + 12))
                d.tick("games", game)
                d.lines.append(self.say(d, "videogame", game=game))
            elif r.random() < .33 or d.off and r.random() < .4:
                title, minutes = r.choice(s.FILMS[:20] if day.year < 2024 else s.FILMS)
                d.watched.append((t, title, minutes))
                d.tick("at_home", "film or TV")
                d.lines.append(self.say(d, "film", film=title))
            else:
                self.next_episodes(d, r, t)
        # work of their own
        if (d.off or day.weekday() in (0, 2, 6)) and not d.trip and r.random() < .3:
            repo = r.choice(["tide-times"] * 3 + ["map-sketches"] * 2 + ["recipe-box", "dotfiles"])
            at = r.uniform(1150, 1240) if not d.off else r.uniform(800, 1100)
            for title in r.sample(s.REPOS[repo], r.randint(1, 4)):
                d.commits.append((at, repo, title))
                at += r.uniform(9, 40)
        if r.random() < .5:
            for title in r.sample(s.CHORES, r.choice((1, 1, 2, 3))):
                if title == "Defrost the freezer" or d.trip and title != "Send Isla the photos":
                    continue
                d.done.append((r.uniform(max(d.wake + 20, 480), 1300), title))
        if d.trip:
            n = r.randint(6, 40)
            d.changed.append((1260 + r.uniform(0, 60), f"added {n} files in Photos/{day.year}/{d.trip[2]}", n))
        elif r.random() < .22:
            d.changed.append((r.uniform(1100, 1300), r.choice(("changed Notes/Recipes.md", "changed Notes/Books.md", "added Scans/Letter from the council.pdf", "changed Notes/Presents.md",
                                                                "added Music/Piano/Slow piece.pdf", "changed Notes/Running.md")), 1))
        if r.random() < .06 and not d.trip:
            d.pay(r.uniform(660, 1230), *r.choice(((24, "Thistle & Thread", "shopping"), (12.5, "Porty Pharmacy", "personal care"), (39.99, "Second Wind Running", "shopping"),
                                                   (7.99, "Pixel Pantry", "entertainment"), (18, "The Plant Shed", "shopping"), (-24, "Thistle & Thread", "shopping"))))
        if day >= s.BISCUIT:
            if r.random() < .2 and not d.trip:
                d.lines.append(self.say(d, "biscuit"))
            if day.day == 12:
                d.pay(1111, 27.5, "Paws & Provisions", "shopping")
        self.listen(d, r)

    def next_episodes(self, d, r, t):
        began, (name, series, minutes, since) = next((i, show) for i, show in reversed(list(enumerate(s.SHOWS))) if show[3] <= d.day.isoformat())
        at = self.show[1] if self.show[0] == began else 0
        episodes = [(n + 1, e + 1) for n, many in enumerate(series) for e in range(many)]
        chosen = episodes[at:at + r.choice((1, 2, 2, 3))]
        if not chosen:
            return
        self.show = began, at + len(chosen)
        for number, episode in chosen:
            d.watched.append((t, f"{name} - s{number:02}e{episode:02}", minutes))
            t += minutes + 2
        d.tick("at_home", "film or TV")
        d.lines.append(self.say(d, "show", show=name))

    def listen(self, d, r):
        month = dice("taste", d.day.year, d.day.month)
        loved = month.sample(list(s.SONGS), 5)
        festive = d.day.month == 12 and d.day.day >= 5
        sessions = [d.wake + 30] + ([d.legs[0][0]] if d.legs else []) + ([r.uniform(570, 900)] if r.random() < .6 else []) + ([1130] if r.random() < .5 else [])
        for at in sorted(sessions):
            if r.random() < .2:
                continue
            on_repeat = month.choice(loved)
            for _ in range(r.randint(3, 11)):
                if festive and r.random() < .3:
                    title, artist = r.choice(s.CHRISTMAS)
                else:
                    artist = r.choice(loved[:3] if r.random() < .65 else loved if r.random() < .7 else list(s.SONGS))
                    songs = s.SONGS[artist]
                    title = songs[min(int(r.random() ** 1.6 * len(songs)), len(songs) - 1)] if artist != on_repeat else songs[month.randrange(2)]
                d.music.append((at, f"{title} by {artist}"))
                at += r.uniform(3, 5)
        d.music.sort()

    # the end of it

    def finish(self, d, r, special):
        day = d.day
        late = max(self.evening_late, d.since + 20)
        last = max([late] + [t + minutes + 15 for t, _, minutes in d.watched] + [until + 10 for *_, until in d.played])
        phone = r.random() < .62
        bed = max(last, r.gauss(1385 if not day_off(day + timedelta(days=1)) else 1425, 24) - (12 if phone else -14) - (50 if d.ill else 0))
        bed = min(bed, DAY + 110)
        d.end, self.bed = bed, bed - DAY
        d.stops.append((d.since, bed, *d.here))
        d.resting = round(62 - 6 * min(1, (day - s.START).days / 1000) + r.gauss(0, 1.6) + (7 if d.ill else 0))
        d.body(bed, d.resting)
        steps = sum(steps for *_, steps in d.slots)

        out = set(d.ticks["out_and_about"])
        friends = set(d.ticks["people"]) & {"Priya", "Marcus", "Elena", "Felix"}
        mood = 5.75 + s.MOODS.get(f"{day:%Y-%m}", 0) + r.gauss(0, 1.05)
        mood += .5 * bool(friends) + .45 * ("Theo" in d.ticks["people"]) + .5 * bool(d.km) + .4 * bool(out & {"climbing", "swim"}) + .35 * ("beach" in out) + .5 * ("gig" in out)
        mood += .5 * bool(d.off) + .9 * bool(d.trip) + max(-1.3, min(.6, (d.slept - 425) / 95)) + .3 * (steps > 11000)
        mood += {"clear": .4, "grey": 0, "wet": -.3, "snow": .6}[d.weather["kind"]] + .25 * ("piano" in d.ticks["at_home"]) + .15 * ("cooking" in d.ticks["at_home"])
        mood -= 1.0 * getattr(d, "late", False) + 2.1 * d.ill + .25 * (getattr(d, "remote", True) is False)
        d.rating = max(1, min(10, round(mood)))
        written = day >= s.UNBROKEN or special or dice("wrote", day).random() < (.93 if day.year > 2022 else .88)
        if d.slept < 345 and not special:
            d.tick("felt", "tired")
            d.lines.append(self.say(d, "tired"))
        elif d.slept > 530 and r.random() < .3:
            d.lines.append(self.say(d, "slept"))
        if d.rating >= 9:
            d.lines.append(self.say(d, "high"))
        elif d.rating <= 3 and not d.ill:
            d.lines.append(self.say(d, "low"))
        elif d.rating >= 7 and r.random() < .25:
            d.tick("felt", "calm")
        if d.rating >= 8 and (d.km or d.commits) and r.random() < .3:
            d.tick("felt", "proud")
        for goal, chance in (("Spanish", 1 if day >= s.SPANISH else .9 if day.year > 2022 else .72), ("read 10 pages", .72), ("stretch", .38 + .3 * bool(d.km)), ("no phone in bed", 0)):
            if r.random() < chance and not (d.ill and goal == "stretch"):
                d.tick("goals", goal)
        if phone:
            d.tick("goals", "no phone in bed")
        if d.music and r.random() < .55:
            d.song = Counter(name for _, name in d.music).most_common(1)[0][0].rpartition(" by ")[0]
        d.text = self.write(d, r)
        if special:
            d.rating, d.title, d.text = special
            self.specials(d)
        if not written:
            d.rating, d.text, d.song, d.ticks = None, "", "", {key: [] for key in d.ticks}
        d.written = bool(written)
        d.logged = min(bed - 12, max(d.r.uniform(1175, 1340), d.since + 5))
        d.steps = steps

    def specials(self, d):
        people = {"2022-09-05": ("Mum", "Dad"), "2022-12-25": ("Mum", "Dad", "Isla", "Gran"), "2023-01-16": ("Isla",), "2023-08-12": ("Priya", "Marcus", "Dad"), "2024-02-09": ("Hana",),
                  "2024-02-22": ("Hana",), "2024-06-15": ("Priya", "Marcus", "Felix"), "2024-11-16": ("Priya", "Theo"), "2025-02-08": ("Theo",), "2025-05-25": ("Theo", "Priya"),
                  "2025-09-09": ("Theo",), "2026-01-19": ("Mum", "Theo"), "2026-02-01": ("Gran",), "2026-03-07": ("Theo",), "2026-08-25": ("Theo", "Priya", "Marcus"),
                  "2026-12-25": ("Mum", "Dad", "Isla", "Gran", "Theo"), "2022-09-06": ("Hana", "Omar")}
        d.tick("people", *people[d.day.isoformat()])
        if d.rating >= 9:
            d.tick("felt", "proud")
        elif d.rating <= 3:
            d.tick("felt", "stressed")
        d.ticks["felt"] = [name for name in d.ticks["felt"] if d.rating < 7 or name not in ("tired", "stressed")]

    def write(self, d, r):
        lines = list(dict.fromkeys(d.lines))
        if not lines:
            return self.say(d, "quiet")
        roll = r.random()
        if roll < .1 and d.rating in (5, 6, 7):
            return self.say(d, "quiet") + (f" {lines[-1]}" if r.random() < .6 else "")
        most = 2 if roll < .3 else 4 if roll < .85 else 7
        if len(lines) > most:
            keep = sorted(r.sample(range(len(lines)), most))
            lines = [lines[i] for i in keep]
        if len(lines) > 3:
            return " ".join(lines[:2]) + "\n\n" + " ".join(lines[2:])
        return " ".join(lines)


# ---------- the files of a day ----------

def collected(d, until=math.inf):
    """{file: text} of what's been collected for a day by a minute of it."""
    head, pages = {"day": d.day.isoformat()}, {}

    def before(rows):
        return sorted((row for row in rows if row[0] <= until), key=lambda row: row[0])

    if d.wake <= until:
        shares = dice("stages", d.day)
        deep, rem = d.slept * shares.uniform(.13, .21), d.slept * shares.uniform(.18, .26)
        stages = f"core {length(d.slept - deep - rem)}, deep {length(deep)}, rem {length(rem)}"
        pages["sleep"] = document({**head, "source": "Apple Health", "slept": length(d.slept)},
                                  [f"- {clock(d.start)} to {clock(d.wake)}, {length(d.slept)} ({stages})"])
    w = d.weather
    pages["weather"] = document({**head, "weather": w["sky"], "high_c": w["high"], "low_c": w["low"], "rain_mm": w["rain"], "sunrise": w["sun"][0], "sunset": w["sun"][1]}, [])
    slots = [slot for slot in d.slots if slot[0] + 10 <= until]
    runs = [f"- {clock(at)} {name} ({length(minutes)}{far})" for at, minutes, name, far in before(d.workouts) if at + minutes <= until]
    if slots:
        pages["health"] = document({**head, "source": "Apple Health", "steps": sum(slot[2] for slot in slots), "resting_heart_rate": d.resting}, runs)
        hours = {}
        for at, rate, steps in slots:
            hours.setdefault(at // 60 * 60, []).append((rate, steps))
        rates = [rate for _, rate, _ in slots]
        lines = []
        for hour, found in hours.items():
            seen, walked = [rate for rate, _ in found], sum(steps for _, steps in found)
            lines.append(f"- {clock(hour)} average {sum(seen) / len(seen):.0f}, from {min(seen) - 3} to {max(seen) + 4}" + (f", {walked} steps" if walked else ""))
        pages["heart"] = document({**head, "source": "Apple Health", "lowest": min(rates) - 3, "average": round(sum(rates) / len(rates)), "highest": max(rates) + 4, "readings": len(rates) * 3}, lines)
    if d.events:
        pages["calendar"] = document({**head, "source": "Calendar", "events": len(d.events)},
                                     [f"- {clock(a)} to {clock(b)} {title}" if a is not None else f"- all day: {title}" for a, b, title in d.events])
    if done := before(d.done):
        pages["reminders"] = document({**head, "source": "Reminders", "finished": len(done)}, [f"- {clock(at)} {title}" for at, title in done])
    stops = [(a, min(b, until), name) for a, b, name, _ in d.stops if a < until and min(b, until) - a >= 5]
    modes = Counter()
    for leave, arrive, mode, km, _ in d.legs:
        if arrive <= until:
            modes[mode] += km
    if stops:
        pages["places"] = document({**head, "source": "Dawarich", "places": len({name for *_, name in stops}), "distance_km": round(sum(modes.values()), 1),
                                    "travel": ", ".join(f"{mode} {km:.1f} km" for mode, km in modes.most_common() if km >= .05)},
                                   [f"- {clock(a)} to {clock(b)} {name} ({length(b - a)})" for a, b, name in stops])
    if spent := before(d.spent):
        total = sum(pence for _, pence, _, _ in spent)
        pages["spending"] = document({**head, "source": "Monzo", "spent_gbp": f"{total / 100:.2f}"},
                                     [f"- {clock(at)} {'-' if pence < 0 else ''}£{abs(pence) / 100:.2f} {name} ({kind})" for at, pence, name, kind in spent])
    if seen := [row for row in before(d.watched) if row[0] + row[2] <= until]:
        pages["watching"] = document({**head, "source": "Jellyfin", "watched": length(sum(row[2] for row in seen))},
                                     [f"- {clock(at)} {name} ({length(minutes)})" for at, name, minutes in seen])
    if plays := before(d.music):
        (top, n), = Counter(name for _, name in plays).most_common(1)
        pages["music"] = document({**head, "source": "Navidrome", "plays": len(plays), "top_song": top if n > 1 else ""}, [f"- {clock(at)} {name}" for at, name in plays])
    if played := [row for row in d.played if row[3] <= until]:
        pages["games"] = document({**head, "source": "Steam", "played": length(sum(row[1] for row in played))},
                                  [f"- {name} ({length(minutes)}, between about {clock(a)} and {clock(b)})" for name, minutes, a, b in played])
    if commits := before(d.commits):
        pages["github"] = document({**head, "source": "GitHub", "commits": len(commits)}, [f"- {clock(at)} {repo}: {title}" for at, repo, title in commits])
    if changed := before(d.changed):
        pages["files"] = document({**head, "source": "Nextcloud", "files": sum(row[2] for row in changed)}, [f"- {clock(at)} {words}" for at, words, _ in changed])
    return pages


def entry(d):
    at = datetime.fromtimestamp(moment(d.day, d.logged), TZ)
    head = [f"day: {d.day}", f"written: {at:%Y-%m-%d %H:%M}", f"updated: {at + timedelta(minutes=4):%Y-%m-%d %H:%M}", f"rating: {d.rating}"]
    if d.song:
        head.append(f"song: {dump_scalar(d.song)}")
    head += [f"{key}: {dump_list(names)}" for key, names in d.ticks.items() if names]
    return "---\n" + "\n".join(head) + f"\n---\n\n{d.text}\n"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def day_folder(root, day):
    return root / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}"


# ---------- the example summaries ----------

def date_words(day, today=None):
    return f"{day:%A} {day.day} {day:%B}"


def average(days):
    rated = [d.rating for d in days if d.rating]
    return sum(rated) / len(rated) if rated else None


def times(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def most(days, group, n=3):
    return Counter(name for d in days for name in d.ticks[group]).most_common(n)


def main_thing(d):
    """The part of a day that a title would pick: (title, sentence)."""
    out, people = d.ticks["out_and_about"], [name for name in d.ticks["people"] if name not in ("Hana", "Omar")]
    who = and_list(people[:2])
    gig = next((title[5:] for _, _, title in d.events if title.startswith("Gig")), None)
    if d.trip:
        sights = [name for *_, name, _ in d.stops if name in s.AWAY[d.trip[2]][3]]
        return ((sights[0] if d.trip[2] in sights[0] else f"{sights[0]}, {d.trip[2]}") if sights else f"On the way to {d.trip[2]}", f"You were in {d.trip[2]}" + (f" and went to {and_list(dict.fromkeys(sights))}" if sights else "") + ".")
    if d.ill:
        return "A day in bed", "You were ill and stayed in."
    if gig and "gig" in out:
        return f"{gig} at the Lantern Room", f"You saw {gig} with {who}."
    if "climbing" in out:
        return "At the wall with Marcus", "You went climbing with Marcus after work."
    if any("Dinner" in title or "Hogmanay" in title for _, _, title in d.events) and who:
        title = d.events[-1][2]
        return title, f"The evening was {title[0].lower()}{title[1:]}, with {and_list(people)}."
    for name, title, words in (("cinema", "A film with {}", "You went to the cinema with {}."), ("pub", "The pub with {}", "You ended up at the pub with {}."), ("meal out", "Dinner out with {}", "You went out for dinner with {}.")):
        if name in out and who:
            return title.format(who), words.format(who)
    if d.km:
        return f"A {d.km:.0f} km run", f"You ran {d.km:.1f} km first thing."
    if "beach" in out:
        return "Down to the beach", "You went down to the beach."
    if "museum" in out:
        return "An afternoon at the museum", "You spent part of the day at the National Museum."
    if "baking" in d.ticks["at_home"]:
        return "A baking day", "You baked, and the flat smelt of it."
    if "walk" in out:
        return "A long walk", "You went for a long walk."
    if getattr(d, "late", False):
        return "Working late", f"Work on {d.project} ran into the evening."
    if d.played:
        return f"An evening of {d.played[0][0]}", f"You spent the evening on {d.played[0][0]}."
    if d.watched:
        name = d.watched[0][1].partition(" - ")[0]
        return f"{name} on the sofa", f"The evening was {name} on the sofa."
    if d.off:
        return "Nowhere to be", "You had nowhere to be, and stayed close to home."
    return ("A quiet day at home" if d.remote else "An ordinary office day"), f"It was an ordinary {d.day:%A}, mostly spent on {d.project}."


def day_summary(d):
    r = dice("summary", d.day)
    title, sentence = main_thing(d)
    title = getattr(d, "title", None) or title
    parts = [sentence] if not getattr(d, "title", None) else []
    if not d.off and not d.ill and d.project not in sentence:
        parts.append(r.choice((f"Work was {d.project}, {'from home' if d.remote else 'at the office'}.", f"You spent the working day {'at home' if d.remote else 'in the office'} on {d.project}.")))
    if len(d.ticks["people"]) and not getattr(d, "title", None):
        others = [name for name in d.ticks["people"] if name not in " ".join(parts)]
        if others:
            parts.append(r.choice(("You also saw or spoke to {}.", "{} came into the day too.")).format(and_list(others)))
    parts.append(r.choice((f"You slept {length(d.slept)} and walked {d.steps:,} steps.", f"The weather was {d.weather['sky']}, up to {round(d.weather['high'])}°, and you slept {length(d.slept)}.",
                           f"There were {d.steps:,} steps in it, after {length(d.slept)} of sleep.")))
    if d.rating >= 9 or d.rating <= 3:
        parts.append(f"You gave it {d.rating} out of 10.")
    points = []
    if d.rating >= 5:
        points.append(("Highlight", title))
    low = "being ill" if d.ill else "work running late" if getattr(d, "late", False) else f"only {length(d.slept)} of sleep" if d.slept < 360 else f"{d.weather['rain']} mm of rain" if d.weather["rain"] > 6 else ""
    if low:
        points.append(("Low point", cap(low)))
    unusual = f"{d.steps:,} steps, far more than usual" if d.steps > 24000 else f"The first day in {d.trip[2]}" if d.trip and d.day == d.trip[0] else f"{length(d.slept)} of sleep, more than usual" if d.slept > 570 else ""
    if unusual:
        points.append(("Unusual", unusual))
    return title, [" ".join(parts)], points


def weather_word(days):
    wet = sum(d.weather["rain"] > 0 for d in days)
    return "mostly dry" if wet <= len(days) * .3 else "wet" if wet >= len(days) * .6 else "mixed"


def span_facts(days):
    out = Counter(name for d in days for name in d.ticks["out_and_about"])
    trips = list(dict.fromkeys(d.trip[2] for d in days if d.trip))
    return out, trips, sum(d.km or 0 for d in days), [d for d in days if d.rating]


def week_summary(days, before):
    out, trips, km, rated = span_facts(days)
    best, worst = max(rated, key=lambda d: d.rating), min(rated, key=lambda d: d.rating)
    mean, last = average(days), average(before)
    r = dice("week", days[0].day)
    people = most(days, "people")
    title = f"{'Christmas in' if days[0].day.month == 12 and trips else 'Away in'} {trips[0]}" if trips else getattr(best, "title", None) or main_thing(best)[0]
    parts = [r.choice((f"It averaged {mean:.1f} out of 10", f"Your ratings averaged {mean:.1f}")) +
             (f", {'up' if mean > last else 'down'} from {last:.1f} the week before." if last and abs(mean - last) >= .15 else ", much like the week before." if last else ".")]
    if trips:
        parts.append(f"{sum(d.trip is not None for d in days)} of the days were in {trips[0]}.")
    if people:
        parts.append(f"You saw {and_list(f'{name} {times(n)}' for name, n in people)}.")
    parts.append(f"{date_words(best.day)} was the best of it. {main_thing(best)[1]}")
    late = sum(getattr(d, "late", False) for d in days)
    if late:
        parts.append(f"Work on {days[-1].project} ran late {times(late)}.")
    if km:
        parts.append(f"You ran {km:.0f} km, and the weather was {weather_word(days)}.")
    regular = [name for name, n in (out + Counter(name for d in days for name in d.ticks["at_home"])).most_common(3) if n > 1]
    points = [("Best day", f"{best.day:%A}, rated {best.rating}"), ("Hardest day", f"{worst.day:%A}, rated {worst.rating}")]
    if regular:
        points.append(("Kept coming up", cap(and_list(regular))))
    if people:
        points.append(("Who you saw", and_list(name for name, _ in most(days, "people", 8))))
    sleep = sum(d.slept for d in days) / len(days)
    if before:
        gap = sleep - sum(d.slept for d in before) / len(before)
        points.append(("What changed", f"You slept {length(abs(gap))} {'more' if gap > 0 else 'less'} a night" if abs(gap) >= 12 else "Sleep was about the same"))
    return title, [" ".join(parts)], points


def month_summary(days, before):
    out, trips, km, rated = span_facts(days)
    first, mean, last = days[0].day, average(days), average(before)
    special = [d for d in days if getattr(d, "title", None)]
    people, artists = most(days, "people", 5), Counter(name.rpartition(" by ")[2] for d in days for _, name in d.music).most_common(2)
    best = sorted(rated, key=lambda d: (-d.rating, not hasattr(d, "title"), d.day))[:3]
    title = special[-1].title if special else f"A trip to {trips[0]}" if trips else \
        {"climbing": "A month at the climbing wall", "run": "Early runs", "beach": "Days by the sea", "café": "Cafés and notebooks", "walk": "Long walks", "pub": "Nights by the pub fire",
         "worked late": "Late nights"}.get(next((name for name, _ in out.most_common() if name != "café"), "café"), "An ordinary month")
    mood = f"The month averaged {mean:.1f} out of 10" + (f", {'better than' if mean > last + .1 else 'lower than' if mean < last - .1 else 'about the same as'} the {last:.1f} of the month before." if last else ".")
    opening = [mood]
    opening += [f"On {date_words(d.day)}: {d.title[0].lower() + d.title[1:] if d.title.split()[0] in ('A', 'The', 'Moving', 'Offered', 'Keys', 'Someone', 'Passed', 'First', 'Sunset', 'Bad', 'On') else d.title}." for d in special]
    if trips:
        opening.append(f"You went to {and_list(trips)}.")
    opening.append(f"Work was mostly {days[len(days) // 2].project}.")
    second = [f"You saw {and_list(name for name, _ in people[:3])} the most."]
    if km:
        second.append(f"You ran {km:.0f} km over {out['run']} run{'s' * (out['run'] != 1)}.")
    seen = [d.rating for d in rated if set(d.ticks["people"]) & {"Priya", "Marcus", "Elena", "Felix", "Theo"}]
    alone = [d.rating for d in rated if not set(d.ticks["people"]) & {"Priya", "Marcus", "Elena", "Felix", "Theo"}]
    second.append(f"The weather was {weather_word(days)}, and you slept {length(sum(d.slept for d in days) / len(days))} a night.")
    goals = most(days, "goals", 4)
    games = Counter()
    for d in days:
        for name, minutes, *_ in d.played:
            games[name] += minutes
    points = [("Highlights", "; ".join(f"{(getattr(d, 'title', None) or main_thing(d)[0])} ({d.day.day} {d.day:%B})" for d in best)),
              ("Mood", f"From {min(d.rating for d in rated)} to {max(d.rating for d in rated)}, with an average of {mean:.1f}")]
    if goals:
        points.append(("Habits and goals", f"{goals[0][0]} on {goals[0][1]} days, {goals[-1][0]} on {goals[-1][1]}"))
    points += [("People", and_list(f"{name} ({n})" for name, n in people)),
               ("Music and games", ", ".join([f"{name} ({n} plays)" for name, n in artists] + [f"{name} ({length(m)})" for name, m in games.most_common(1)]))]
    if len(seen) > 3 and len(alone) > 3 and abs(sum(seen) / len(seen) - sum(alone) / len(alone)) > .3:
        points.append(("Worth noticing", f"Days with friends averaged {sum(seen) / len(seen):.1f}, and the others {sum(alone) / len(alone):.1f}"))
    return title, [" ".join(opening), " ".join(second)], points


def year_summary(days, before):
    year = days[0].day.year
    _, trips, km, rated = span_facts(days)
    title, chapters = s.YEARS.get(year, (f"The story of {year}", [("The shape of it", f"You wrote on {len(rated)} days, and they averaged {average(days):.1f} out of 10.")]))
    # A chapter is only told once its part of the year has come.
    mean, last = average(days), average(before)
    paragraphs = [text for heading, words in chapters for text in (f"### {heading}", words)]
    people, artists = most(days, "people", 4), Counter(name.rpartition(" by ")[2] for d in days for _, name in d.music).most_common(3)
    points = [("Turning points", "; ".join(f"{d.title} ({d.day.day} {d.day:%B})" for d in days if getattr(d, "title", None) and "Christmas" not in d.title) or "None that stood out"),
              ("People who shaped it", and_list(f"{name} ({n} days)" for name, n in people)), ("Places that shaped it", and_list(trips) or "Edinburgh"),
              ("Favourites", and_list(name for name, _ in artists))]
    if last:
        points.append(("Next to the year before", f"{mean:.1f} on average, against {last:.1f}, and {km:,.0f} km of running"))
    return title, paragraphs, points


def summaries(life):
    """[(span, first day, page)] for every day, week, month and year that's over, and the longer ones so far."""
    today, days = life.today, life.days

    def page(found, written):
        title, paragraphs, points = found
        return write_page({"title": title, "model": SIGNED, "written": f"{written:%Y-%m-%d} 05:10"}, paragraphs, points)

    def spans(key):
        groups = {}
        for day, d in days.items():
            if day < today:
                groups.setdefault(key(day), []).append(d)
        return list(groups.values())

    for day, d in days.items():
        if d.written and day < today:
            yield "day", day, page(day_summary(d), day + timedelta(days=1))
    for key, span, write, least in ((lambda day: day.isocalendar()[:2], "week", week_summary, 3), (lambda day: (day.year, day.month), "month", month_summary, 7), (lambda day: day.year, "year", year_summary, 330)):
        before = []
        for group in spans(key):
            if sum(d.written for d in group) >= least or span == "year" and group[-1].day.month == 12 and group[-1].day < today - timedelta(days=1):
                yield span, group[0].day, page(write(group, before), group[-1].day + timedelta(days=1))
            before = group


# ---------- all of it ----------

def refresh_today(root, d, now):
    """What would have been collected so far today, as the day goes on."""
    until = (now - moment(d.day, 0)) / 60
    folder, pages = day_folder(root, d.day), collected(d, until)
    for name, text in pages.items():
        path = folder / f"{name}.md"
        try:
            if path.read_text(encoding="utf-8") == text:
                continue
        except FileNotFoundError:
            folder.mkdir(parents=True, exist_ok=True)
        draft = folder / f".{name}.new"  # swapped in, so that copies of the diary that share the old file keep it
        draft.write_text(text, encoding="utf-8")
        os.replace(draft, path)


def notes_for(d, pages):
    notes = []
    for source, ending, text in d.notes:
        for line in pages.get(source, "").split("\n"):
            if line.startswith("- ") and line.endswith(ending):
                notes.append({"source": source, "item": line[2:], "text": text})
                break
    r = dice("notes", d.day)
    if d.watched and "watching" in pages and r.random() < .05 and " - s" not in d.watched[0][1]:
        line = next(line for line in pages["watching"].split("\n") if line.startswith("- "))
        notes.append({"source": "watching", "item": line[2:], "text": r.choice(("Marcus lent me this one.", "Must show this to Isla.", "The ending!"))})
    return notes


def write_diary(root, life, now):
    from store import Diary
    root = Path(root)
    put(root / "activities.md", s.ACTIVITIES)
    put(root / "timeline.md", s.TIMELINE)
    for day, d in life.days.items():
        folder = day_folder(root, day)
        started = datetime.fromtimestamp(moment(day, d.start), TZ)
        put(folder / "day.md", f"---\nstarted: {started:%Y-%m-%d %H:%M}\nreason: slept\n---\n")
        if day == life.today:
            refresh_today(root, d, now)
            continue
        pages = collected(d)
        for name, text in pages.items():
            put(folder / f"{name}.md", text)
        if d.written:
            put(folder / "entry.md", entry(d))
        if notes := notes_for(d, pages):
            put(folder / "annotations.md", write_annotations([f"day: {day}"], [], notes))
    diary = Diary(root)
    for span, day, page in summaries(life):
        put(diary.summary_path(span, day), page)
    r, runs = dice("runs", life.today), []
    for back in range(4, -1, -1):
        runs.append({"at": f"{life.today - timedelta(days=back)} 05:10", "written": r.randint(1, 3), "tokens": r.randint(9000, 26000),
                     "used": {"five_hour": round(r.uniform(.4, 2.2), 1), "seven_day": round(r.uniform(.1, .5), 1)}, "limited": False})
    put(root / ".aboleth" / "summary_runs.json", json.dumps({"last": runs[-1]["at"], "old": 0, "runs": runs}))
    put(root / ".aboleth" / "last-backup", "")


def pulse(life):
    """[(time, bpm)] and [(start, end, steps)] of the last few months, for the heart rate graph."""
    rates, steps = [], []
    for day in list(life.days)[-PULSE_DAYS:]:
        d, r = life.days[day], dice("pulse", day)
        zero = moment(day, 0)
        for at, rate, walked in d.slots:
            rates += [(int(zero + (at + n * 3) * 60 + 40), max(42, round(rate + r.gauss(0, 3)))) for n in range(3)]
            if walked:
                steps.append((zero + at * 60, zero + at * 60 + 599, walked))
    return rates, steps


if __name__ == "__main__":
    import sys
    import time as timer
    began = timer.time()
    now = datetime.now(TZ)
    life = Life(now.date())
    write_diary(sys.argv[1], life, now.timestamp())
    print(f"{len(life.days)} days in {timer.time() - began:.1f}s")
