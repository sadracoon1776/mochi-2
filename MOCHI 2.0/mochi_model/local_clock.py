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
