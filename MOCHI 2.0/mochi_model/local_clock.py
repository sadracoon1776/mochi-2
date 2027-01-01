"""Offline household calendar and dated recall, using the computer's clock."""
from __future__ import annotations

import re
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mochi.core import atomic_json_write, read_json
from mochi import retrieval, consolidation


def _zone(name):
    if name == "system":
        return None  # datetime.astimezone() uses historical OS local rules
    match = re.fullmatch(r"UTC([+-])(\d{2}):(\d{2})", name)
    if match:
        hours, minutes = int(match[2]), int(match[3])
        if hours>14 or minutes>59 or (hours==14 and minutes):
            raise ValueError("Invalid fixed offset.")
        return timezone(timedelta(minutes=(hours*60+minutes)*(1 if match[1]=="+" else -1)))
    if not re.fullmatch(r"[A-Za-z0-9_+/-]{1,64}",name) or ".." in name:
        raise ValueError("Use system, an installed IANA time zone, or UTC±HH:MM.")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError,ValueError):
        raise ValueError("That zone isn't installed. Use system local time or a fixed UTC offset.") from None


class LocalClock:
    def __init__(self,path):
        self.path=Path(path)

    def name(self):
        try:
            value=read_json(self.path,{"zone":"system"})["zone"]
            if not isinstance(value,str):return "system"
            _zone(value)
            return value
        except (OSError,ValueError,TypeError,KeyError):return "system"

    def configure(self,name):
        if not isinstance(name,str):raise ValueError("Use a time-zone name.")
        name=name.strip()
        _zone(name)
        atomic_json_write(self.path,{"zone":name})
        return self.status()

    def local(self,instant=None):
        aware=instant if instant is not None else datetime.now(timezone.utc)
        if aware.tzinfo is None:raise ValueError("A timestamp must include its offset.")
        return aware.astimezone(_zone(self.name()))

    def status(self):
        local=self.local()
        return {"zone":self.name(),"local":local.isoformat(timespec="seconds"),
                "date":local.date().isoformat(),"weekday":local.strftime("%A"),
                "time":local.strftime("%I:%M %p"),"offset":local.strftime("%z"),
                "source":"local computer clock; no external calendar"}

    def day(self,value,instant=None):
        today=self.local(instant).date()
        if value.casefold() in {"yesterday","today","tomorrow"}:
            return today+timedelta(days={"yesterday":-1,"today":0,"tomorrow":1}[value.casefold()])
        return date.fromisoformat(value)

    def saved_date(self,record):
        try:
            timestamp=datetime.fromisoformat(record["created_at"].replace("Z","+00:00"))
            return self.local(timestamp).date()
        except (ValueError,KeyError,TypeError,AttributeError):return None


def clock_for(application):
    return LocalClock(Path(application.runtime.memory.path).with_name("local_clock.json"))


def recall_on(application, owner, text):
    q = re.fullmatch(r"recall on (today|yesterday|tomorrow|\d{4}-\d{2}-\d{2})(?:\s*:\s*(.+))?\s*\??", text, re.I)
    span = re.fullmatch(r"recall between (\d{4}-\d{2}-\d{2}) and (\d{4}-\d{2}-\d{2})(?:\s*:\s*(.+))?\s*\??", text, re.I)
    recent = re.fullmatch(r"recall (?:the )?last (\d{1,3}) days?(?:\s*:\s*(.+))?\s*\??", text, re.I)
    if not (q or span or recent):
        return None
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Dated recall requires authorized owner memory access."
    clock = clock_for(application)
    try:
        if q:
            start = end = clock.day(q[1])
            topic = q[2]
        elif span:
            start, end = clock.day(span[1]), clock.day(span[2])
            topic = span[3]
        else:
            days = int(recent[1])
            if not 1 <= days <= 366:
                return "Choose a span from 1 to 366 days."
            end = clock.day("today")
            start = end - timedelta(days=days - 1)
            topic = recent[2]
    except (ValueError, OverflowError):
        return "Use a valid date such as 2026-12-29."
    if not 0 <= (end - start).days <= 365:
        return "Choose an ordered date range no longer than 366 days."
    label = start.isoformat() if start == end else f"{start.isoformat()} through {end.isoformat()}"
    rows = []
    for record in retrieval.owned(application.runtime.memory, owner):
        if record.get("category") in retrieval.HIDDEN or record.get("trust") != "local":
            continue
        day = clock.saved_date(record)
        if day is not None and start <= day <= end:
            rows.append(record)
    if topic:
        ranked = consolidation.ranked(application.runtime.memory, owner, topic, records=rows)
        rows = [record for _, record in ranked]
    else:
        rows = sorted(rows, key=lambda row: str(row.get("created_at", "")), reverse=True)
    if not rows:
        return f"No matching active local memories saved on {label}."
    header = f"Active memories saved on {label} ({clock.name()} time zone; dates refer to saving, not when an event happened):"
    return header + "\n" + "\n".join(
        f"- {retrieval.preview(row['content'], topic or row['content'])} (saved {clock.saved_date(row)})"
        for row in rows[:6]) + (f"\n{len(rows)-6} more; add a specific topic to narrow recall." if len(rows) > 6 else "")


# Temperate-zone calendar conventions; not a weather forecast or a location
# inference. Exact astronomical dates/times vary by year and time zone.
_SEASONS=("winter","spring","summer","autumn")
_MONTH_RANGES=("December through February","March through May","June through August","September through November")
_ASTRO_RANGES=("around the December solstice (December 21) to the March equinox (March 20)",
               "around the March equinox (March 20) to the June solstice (June 21)",
               "around the June solstice (June 21) to the September equinox (September 22)",
               "around the September equinox (September 22) to the December solstice (December 21)")
_SEASON_WORD=r"winter|spring|summer|autumn|fall"
_HEMISPHERE=r"(?:the )?(northern|southern) hemisphere"
_MONTH_NAMES=("january","february","march","april","may","june","july","august","september","october","november","december")


def season_reply(prompt,clock=None):
    """Only complete calendar questions; no inferred geography or exact solar dates."""
    if not isinstance(prompt,str) or len(prompt)>180:
        return None
    text=" ".join(prompt.casefold().strip().rstrip("?! .").split())
    if not re.search(r"\b(?:season|winter|spring|summer|fall|autumn)\b",text):
        return None
    # An explicitly named hemisphere is the only geography used here.
    where=re.search(r"\s+in "+_HEMISPHERE+r"$",text)
    hemisphere=where[1] if where else None
    if where:text=text[:where.start()]
    mode=None
    q=re.fullmatch(r"(?:when is|when does|what months (?:are|make up|are in)|what are the months of) (?:the )?(?:(meteorological|astronomical) )?("+_SEASON_WORD+r")(?: (start|begin|end|occur))?(?: (meteorologically|astronomically))?",text)
    if not q:
        q=re.fullmatch(r"when (?:is the (?:start|end) of|does the) (?:(meteorological|astronomical) )?("+_SEASON_WORD+r")(?: (start|begin|end))?(?: (meteorologically|astronomically))?",text)
    if q:
        explicit,season,_,adverb=q.groups()
        mode=explicit or ({"meteorologically":"meteorological","astronomically":"astronomical"}.get(adverb))
        if explicit and adverb and mode!={"meteorologically":"meteorological","astronomically":"astronomical"}[adverb]:
            return None
        season="autumn" if season=="fall" else season
        index=_SEASONS.index(season)
        lines=[]
        for side in ([hemisphere] if hemisphere else ["northern","southern"]):
            n=(index+(2 if side=="southern" else 0))%4
            details=[]
            if mode!="astronomical":details.append("meteorological: "+_MONTH_RANGES[n])
            if mode!="meteorological":details.append("astronomical: "+_ASTRO_RANGES[n])
            lines.append(f"{side.capitalize()} Hemisphere {season}: "+"; ".join(details)+".")
        if mode!="meteorological":lines.append("Astronomical dates are approximate and vary by year and time zone.")
        if hemisphere is None:lines.append("Which hemisphere do you mean?")
        return " ".join(lines)
    now=re.fullmatch(r"(?:what|which) (?:meteorological )?season is it(?: (?:now|today|currently))?|what season are we in(?: now)?",text)
    month=re.fullmatch(r"(?:what|which) (?:meteorological )?season is (?:it in )?("+ "|".join(_MONTH_NAMES)+r")",text)
    if not (now or month):return None
    if now:
        if clock is None:return None
        day=clock.local().date()
        m=day.month
        label=f"Using the computer's local date ({day.isoformat()})"
    else:
        m=_MONTH_NAMES.index(month[1])+1
        label=month[1].capitalize()
    index=(m%12)//3
    pieces=[f"{side.capitalize()} Hemisphere: {_SEASONS[(index+(2 if side=='southern' else 0))%4]}"
            for side in ([hemisphere] if hemisphere else ["northern","southern"])]
    return label+", by meteorological seasons: "+"; ".join(pieces)+". Astronomical seasons change near the equinoxes and solstices instead."

def live_weather_reply(prompt):
    """Answer only clear current-weather requests, without accessing a provider."""
    if not isinstance(prompt,str) or len(prompt)>160:
        return None
    q=" ".join(prompt.casefold().replace("’","'").strip().rstrip("?.! ").split())
    if q in {"what is weather","whats weather","what's weather"}:
        return None
    # A place suffix is syntactic only. It is neither resolved nor saved.
    place=r"(?: in [a-z][a-z .'-]{0,55})?"
    when=r"(?: today| now| right now| currently| tomorrow| tonight)?"
    direct=r"(?:how(?:'s|s| is) (?:the )?weather|what(?:'s|s| is) (?:the )?(?:current )?weather(?: like)?|what(?:'s|s| is) (?:the )?(?:weather )?forecast|is it (?:raining|snowing)(?: outside)?|what(?:'s|s| is) (?:the )?(?:outside|outdoor|current) temperature)"
    if not re.fullmatch(direct+place+when,q) and not re.fullmatch(direct+when+place,q):
        return None
    # Avoid reading a historical/general time phrase as a place.
    if re.search(r"\b(?:usually|generally|typically|on average|in winter|in summer|in spring|in autumn|in fall|in january|in february|in march|in april|in may|in june|in july|in august|in september|in october|in november|in december|historically|year)\b",q):
        return None
    return ("I don't have live weather observations or a forecast in my offline knowledge. "
            "I won't guess your location or the conditions. Share a current forecast or observation, "
            "and I can help interpret it. A live answer needs an explicitly enabled weather source.")


# Explicit complete dates only: ISO or a named month with year. Slash dates,
# incomplete years, clocks, business-day schedules and locations are not
# silently interpreted as ordinary Gregorian date arithmetic.
_DATE_TOKEN=r"(?:\d{4}-\d{2}-\d{2}|(?:"+"|".join(_MONTH_NAMES)+r") \d{1,2},? \d{4}|\d{1,2} (?:"+"|".join(_MONTH_NAMES)+r") \d{4}|today|yesterday|tomorrow)"
_DATE_QUESTION=r"(?:what|which) (?:day(?: of the week)?|date) (?:is(?: it)?|was(?: it)?|will (?:it )?be|would (?:it )?be)"
_DATE_UNIT=r"(days?|weeks?)"


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_CALENDAR_ISO=re.compile(r"\d{4}-\d{2}-\d{2}")
_CALENDAR_MONTH_FIRST=re.compile(r"([a-z]+) (\d{1,2}),? (\d{4})")
_CALENDAR_DAY_FIRST=re.compile(r"(\d{1,2}) ([a-z]+) (\d{4})")


def _calendar_date(value,clock,today):
    if value in {"today","yesterday","tomorrow"}:
        if today is None:raise ValueError("Local clock unavailable.")
        return today+timedelta(days={"today":0,"yesterday":-1,"tomorrow":1}[value])
    if _CALENDAR_ISO.fullmatch(value):
        return date.fromisoformat(value)
    m=_CALENDAR_MONTH_FIRST.fullmatch(value)
    if m:return date(int(m[3]),_MONTH_NAMES.index(m[1])+1,int(m[2]))
    m=_CALENDAR_DAY_FIRST.fullmatch(value)
    if m:return date(int(m[3]),_MONTH_NAMES.index(m[2])+1,int(m[1]))
    raise ValueError("Invalid calendar date.")


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_DATE_TRIGGER=re.compile(r"\b(?:day|days|week|weeks|date|weekday)\b")
_DATE_OFFSET=re.compile(_DATE_QUESTION+r" (.+?) "+_DATE_UNIT+r" (after|before|from) ("+_DATE_TOKEN+r")")
_DATE_RELATIVE=re.compile(_DATE_QUESTION+r" (?:(in) (.+?) "+_DATE_UNIT+r"|(.+?) "+_DATE_UNIT+r" (ago|from now))")
_DATE_OPERATION=re.compile(r"(?:please )?(add|subtract) (.+?) "+_DATE_UNIT+r" (to|from) ("+_DATE_TOKEN+r")")
_DATE_INTERVAL=re.compile(r"how many days (?:are |is |were )?(?:between ("+_DATE_TOKEN+r") and ("+_DATE_TOKEN+r")|from ("+_DATE_TOKEN+r") to ("+_DATE_TOKEN+r"))")
_DATE_UNTIL=re.compile(r"how many days (?:are there )?until ("+_DATE_TOKEN+r")")
_DATE_WEEKDAY=re.compile(r"(?:what|which) (?:day of the week|weekday) (?:is|was|will be) ("+_DATE_TOKEN+r")")
_DATE_RELATIVE_TOKEN=re.compile(r"\b(today|yesterday|tomorrow)\b")


def date_arithmetic_reply(prompt,clock=None):
    """Exact day/week offsets, elapsed intervals and weekday lookup.

    Fully anchored grammar; no interpreting dates from a story, inferred
    timezone, partial month arithmetic or business/calendar scheduling.
    """
    if not isinstance(prompt,str) or len(prompt)>220:
        return None
    text=" ".join(prompt.casefold().strip().rstrip("?.! ").split())
    if not any(token in text for token in ("day","week","date")) or not _DATE_TRIGGER.search(text):return None
    # Keep number grammar shared with ordinary arithmetic, but accept only
    # positive integer counts (zero valid). Reject signs on "before/after"
    # rather than silently treating a double negative as an instruction.
    from .notes import _number_operand
    m=_DATE_OFFSET.fullmatch(text)
    relative=_DATE_RELATIVE.fullmatch(text)
    operation=_DATE_OPERATION.fullmatch(text)
    interval=_DATE_INTERVAL.fullmatch(text)
    until=_DATE_UNTIL.fullmatch(text)
    weekday=_DATE_WEEKDAY.fullmatch(text)
    if not (m or relative or operation or interval or weekday or until):return None
    today=clock.local().date() if clock and (relative or until or _DATE_RELATIVE_TOKEN.search(text)) else None
    def count(raw,unit):
        from fractions import Fraction
        if raw.startswith(("-","minus ","negative ","+")):
            raise ValueError("Use a nonnegative count with an explicit direction.")
        normalized=_number_operand(raw)
        if normalized is None:return None
        n=Fraction(normalized)
        if n.denominator!=1 or not 0<=n<=36600:
            raise ValueError("Use a whole nonnegative count no greater than 36,600.")
        days=int(n)*(7 if unit.startswith("week") else 1)
        if days>36600:raise ValueError("The offset exceeds 36,600 days.")
        return days
    def render(d):
        return d.strftime("%A, %B %d, %Y")+f" ({d.isoformat()})."
    try:
        if interval:
            backward=interval[3] is not None
            start=_calendar_date(interval[3] if backward else interval[1],clock,today)
            end=_calendar_date(interval[4] if backward else interval[2],clock,today)
            signed=(end-start).days
            number=signed if backward else abs(signed)
            return f"{number} day{'s' if abs(number)!=1 else ''}. This is elapsed calendar-day difference, not an inclusive count."
        if until:
            if today is None:raise ValueError("Local clock unavailable.")
            target=_calendar_date(until[1],clock,today)
            days=(target-today).days
            if days<0:return f"That date was {-days} calendar days ago, using the computer's local date ({today.isoformat()})."
            return f"{days} calendar day{'s' if days!=1 else ''} until {target.isoformat()}, using the computer's local date ({today.isoformat()})."
        if weekday:
            return render(_calendar_date(weekday[1],clock,today))
        if relative:
            raw,unit=(relative[2],relative[3]) if relative[1] else (relative[4],relative[5])
            days=count(raw,unit)
            if days is None:return None
            if today is None:raise ValueError("Local clock unavailable.")
            direction=1 if relative[1] or relative[6]=="from now" else -1
            return f"{render(today+timedelta(days=direction*days))} Using the computer's local date ({today.isoformat()})."
        if operation:
            verb,raw,unit,connector,target=operation.groups()
            if (verb=="add" and connector!="to") or (verb=="subtract" and connector!="from"):
                return None
            direction=1 if verb=="add" else -1
        else:
            raw,unit,connector,target=m.groups()
            direction=-1 if connector=="before" else 1
        days=count(raw,unit)
        if days is None:return None
        start=_calendar_date(target,clock,today)
        return render(start+timedelta(days=direction*days))+(f" Using the computer's local date ({today.isoformat()})." if target in {"today","yesterday","tomorrow"} else "")
    except (ValueError,OverflowError):
        return "I can't calculate that date. Use a valid Gregorian date and a bounded whole number of days or weeks."


# Optional manually supplied observation, not an OS weather API. It lives
# only in the owner's active conversation, never a durable memory or cache.
_WEATHER_FIELDS={"source","location","observed_at","temperature","unit","conditions"}
_WEATHER_CONDITIONS={"clear","sunny","partly cloudy","cloudy","overcast","rain","light rain","heavy rain",
                     "snow","light snow","heavy snow","fog","mist","thunderstorm","sleet","unknown"}


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_WEATHER_SNAPSHOT_PREFIX=re.compile(r"^weather snapshot\s*:",re.I)


def weather_snapshot_command(prompt):
    return isinstance(prompt,str) and (prompt.strip().casefold() in {"weather snapshot help","clear weather snapshot"}
            or _WEATHER_SNAPSHOT_PREFIX.match(prompt.strip()) is not None)


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_WEATHER_SNAPSHOT_JSON=re.compile(r"weather snapshot\s*:\s*(.{1,1000})",re.I|re.S)
_WEATHER_LABEL=re.compile(r"[\w][\w ,.'()-]{0,79}")
_WEATHER_STAMP=re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})")
_WEATHER_OFFSET=re.compile(r"([+-])(\d{2}):(\d{2})$")


def parse_weather_snapshot(prompt,now=None):
    """Validate bounded user-selected observation data, not source authority."""
    import json,math
    raw=_WEATHER_SNAPSHOT_JSON.fullmatch(prompt.strip())
    if not raw:raise ValueError("Supply a bounded JSON observation.")
    def distinct(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError("Duplicate snapshot field.")
            result[k]=v
        return result
    data=json.loads(raw[1],object_pairs_hook=distinct)
    if not isinstance(data,dict) or set(data)!=_WEATHER_FIELDS:raise ValueError("Invalid snapshot fields.")
    for k in ("source","location"):
        if not isinstance(data[k],str) or not _WEATHER_LABEL.fullmatch(data[k]) or not data[k].strip():
            raise ValueError("Invalid source or location label.")
    stamp=data["observed_at"]
    if not isinstance(stamp,str) or not _WEATHER_STAMP.fullmatch(stamp):
        raise ValueError("A timezone-aware ISO timestamp is required.")
    offset=_WEATHER_OFFSET.search(stamp)
    if offset and (int(offset[3])>=60 or int(offset[2])>14 or (offset[2]=="14" and offset[3]!="00")):
        raise ValueError("Invalid timezone offset.")
    observed=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    if observed.utcoffset() is None or abs(observed.utcoffset())>timedelta(hours=14):
        raise ValueError("Invalid timezone offset.")
    current=now or datetime.now(timezone.utc)
    if current.tzinfo is None or observed>current:
        raise ValueError("Observation cannot be in the future.")
    v=data["temperature"];unit=data["unit"]
    if type(v) not in {int,float} or not math.isfinite(v) or unit not in ("C","F") or not (-100<=v<=70 if unit=="C" else -148<=v<=158):
        raise ValueError("Invalid temperature or units.")
    conditions=data["conditions"]
    if not isinstance(conditions,str) or conditions.casefold() not in _WEATHER_CONDITIONS:
        raise ValueError("Unknown condition label.")
    return {"source":data["source"],"location":data["location"],"observed_at":observed.isoformat(),
            "temperature":v,"unit":unit,"conditions":conditions.casefold()}


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_WEATHER_FUTURE=re.compile(r"\b(?:tomorrow|tonight|forecast)\b")
_WEATHER_PLACE=re.compile(r"\bin (.+?)(?: today| now| right now| currently)?$")


def weather_snapshot_reply(snapshot,prompt,now=None):
    """Return only a fresh observation for the named location; never forecast."""
    if not snapshot:return None
    if live_weather_reply(prompt) is None:return None
    q=" ".join(prompt.casefold().strip().rstrip("?.! ").split())
    # An observation cannot answer a future forecast even if recently saved.
    if _WEATHER_FUTURE.search(q):return None
    place=_WEATHER_PLACE.search(q)
    if place and " ".join(place[1].split())!=" ".join(snapshot["location"].casefold().split()):
        return None
    current=now or datetime.now(timezone.utc)
    observed=datetime.fromisoformat(snapshot["observed_at"])
    age=current-observed
    if age<timedelta(0) or age>timedelta(hours=1):
        return ("The observation you shared for "+snapshot["location"]+" is stale or its timestamp is inconsistent. "
                "I can't use it as current weather. Share a new observation; I haven't checked the web.")
    return (f"Your shared observation for {snapshot['location']} reports {snapshot['temperature']} °{snapshot['unit']}, "
            f"{snapshot['conditions']}, observed {snapshot['observed_at']} (source as supplied: {snapshot['source']}). "
            "This is a recent user-supplied snapshot, not a live or independently verified measurement. I haven't checked the web.")
