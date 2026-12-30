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
