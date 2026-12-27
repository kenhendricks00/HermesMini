"""Read-only calendar source for the HermesMini Today view.

Live source: local Printing Press calendar CLIs, if installed and already
authenticated by the user (the CLIs own their credential stores; this module
never reads, logs or passes credentials):

  * google-calendar-pp-cli agenda ...   (Google Calendar)
  * outlook-calendar-pp-cli events range ... (Outlook / Microsoft 365)

Both are driven read-only against the live API (no sync, no writes). If any
detected CLI fails or returns partial coverage, the live answer is refused
rather than silently narrowed.

Fallback: a privacy-safe local cache (agenda_cache.json beside this file, or
AGENDA_CACHE_PATH) holding ONLY four fields:

    {"date": "YYYY-MM-DD", "next_event": "<ISO-8601 or null>",
     "fetched_at": "<ISO-8601>", "source": "<connector label>"}

No titles, locations, attendees or other event details are accepted or
written. The cache is trusted only when its date is today, it is no older
than CACHE_MAX_AGE, and any cached event time is still in the future.

next_event() reads only; snapshot()/refresh_cache() are explicit cache writers.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

__all__ = [
    "AgendaUnavailable",
    "CACHE_MAX_AGE",
    "CachedAgenda",
    "next_event",
    "parse_event_starts",
    "read_cache",
    "refresh_cache",
    "write_cache",
]

CLI_TIMEOUT = 20  # seconds per calendar CLI call
CACHE_MAX_AGE = timedelta(hours=6)
CACHE_CLOCK_SKEW = timedelta(minutes=5)

_ISO_FRACTION = re.compile(r"(\.\d{6})\d+")
_ALL_DAY_FLAGS = ("allDay", "all_day", "isAllDay", "is_all_day")
_START_KEYS = ("start", "startTime", "start_time", "startDateTime")
_SOURCE_RE = re.compile(r"[A-Za-z0-9._-]{1,40}")


class AgendaUnavailable(RuntimeError):
    """No trustworthy live calendar source and no usable fresh cache."""


@dataclass(frozen=True)
class CachedAgenda:
    """A cache snapshot stripped to timestamps and freshness only."""

    next_event: datetime | None
    date: date
    fetched_at: datetime
    source: str

    def age(self, now: datetime | None = None) -> timedelta:
        return _local_now(now) - self.fetched_at


# ---------------------------------------------------------------------------
# Local time helpers
# ---------------------------------------------------------------------------

def _local_tz():
    return datetime.now().astimezone().tzinfo


def _local_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is None or now.utcoffset() is None:
        return now.replace(tzinfo=_local_tz())
    return now


def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = _ISO_FRACTION.sub(r"\1", text)
    return datetime.fromisoformat(text)


def _day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def _cache_file(cache_path=None) -> Path:
    if cache_path is not None:
        return Path(cache_path)
    env = os.environ.get("AGENDA_CACHE_PATH")
    if env:
        return Path(env)
    return Path(__file__).with_name("agenda_cache.json")


# ---------------------------------------------------------------------------
# Calendar CLI providers (read-only commands)
# ---------------------------------------------------------------------------

def _google_argv(exe: str, now: datetime) -> list[str]:
    start, end = _day_bounds(now)
    return [
        exe, "agenda",
        "--from", start.isoformat(timespec="seconds"),
        "--to", end.isoformat(timespec="seconds"),
        "--json", "--no-input", "--no-color", "--yes",
        "--data-source", "live",
    ]


def _outlook_argv(exe: str, now: datetime) -> list[str]:
    start, end = _day_bounds(now)
    return [
        exe, "events", "range",
        "--from", start.isoformat(timespec="seconds"),
        "--to", end.isoformat(timespec="seconds"),
        "--json", "--no-input", "--no-color", "--yes",
        "--data-source", "live",
    ]


@dataclass(frozen=True)
class _Provider:
    key: str
    binary: str
    env_var: str
    argv: Callable[[str, datetime], list[str]]


_PROVIDERS = (
    _Provider("google", "google-calendar-pp-cli", "AGENDA_GOOGLE_CLI", _google_argv),
    _Provider("outlook", "outlook-calendar-pp-cli", "AGENDA_OUTLOOK_CLI", _outlook_argv),
)


def _find_binary(provider: _Provider) -> str | None:
    override = os.environ.get(provider.env_var)
    if override:
        return override if Path(override).is_file() else None
    found = shutil.which(provider.binary) or shutil.which(provider.binary + ".exe")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidate = Path(local) / "Programs" / "PrintingPress" / "bin" / (provider.binary + ".exe")
        if candidate.is_file():
            return str(candidate)
    for candidate in (
        Path.home() / ".local" / "bin" / provider.binary,
        Path.home() / "go" / "bin" / provider.binary,
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _run_cli(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=CLI_TIMEOUT,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _fetch_live(now: datetime) -> datetime | None:
    """Return the next upcoming timed event today from live CLIs, or None.

    Raises AgendaUnavailable when no CLI is present, or when any present CLI
    fails / returns invalid output (partial coverage is never trusted).
    """
    tz = now.tzinfo
    usable = 0
    errors: list[str] = []
    starts: list[datetime] = []

    for provider in _PROVIDERS:
        exe = _find_binary(provider)
        if not exe:
            continue
        usable += 1
        try:
            result = _run_cli(provider.argv(exe, now))
        except subprocess.TimeoutExpired:
            errors.append(f"{provider.key}: timeout")
            continue
        except (OSError, subprocess.SubprocessError):
            errors.append(f"{provider.key}: launch failed")
            continue
        if result.returncode != 0:
            errors.append(f"{provider.key}: exit {result.returncode}")
            continue
        try:
            payload = json.loads(result.stdout)
            starts.extend(parse_event_starts(payload, tz))
        except (ValueError, TypeError, KeyError, AttributeError):
            errors.append(f"{provider.key}: invalid output")

    if not usable:
        raise AgendaUnavailable("no calendar CLI available")
    if errors:
        raise AgendaUnavailable("calendar CLI failed: " + "; ".join(errors))

    today = now.date()
    upcoming = [s for s in starts if s.astimezone(tz).date() == today and s >= now]
    return min(upcoming) if upcoming else None


# ---------------------------------------------------------------------------
# Payload parsing (tolerant of the CLI wrappers' envelope shapes)
# ---------------------------------------------------------------------------

def _payload_events(payload) -> list:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        raise ValueError("agenda payload is not a JSON object or array")
    for key in ("events", "items", "value", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    for key in ("data", "result", "results", "agenda", "payload"):
        value = payload.get(key)
        if isinstance(value, (dict, list)):
            try:
                return _payload_events(value)
            except ValueError:
                continue
    if payload.get("events") is None and any(k in payload for k in ("coverage", "sources")):
        return []
    raise ValueError("no event list in agenda payload")


def _start_from_event(event: dict):
    """Return (raw_start, is_all_day) or (None, True) when all-day/absent."""
    for flag in _ALL_DAY_FLAGS:
        if event.get(flag) is True:
            return None, True
    raw = None
    for key in _START_KEYS:
        if key in event and event[key] not in (None, ""):
            raw = event[key]
            break
    if raw is None:
        return None, False
    if isinstance(raw, dict):
        for key in ("dateTime", "date_time", "timestamp", "value"):
            if raw.get(key):
                raw = raw[key]
                break
        else:
            return None, True
        if isinstance(raw, str) and len(raw) == 10:
            return raw, True
        return raw, False
    if isinstance(raw, str) and len(raw.strip()) == 10:
        return raw, True
    return raw, False


def parse_event_starts(payload, tz) -> list[datetime]:
    """Extract timezone-aware start times of timed (non-all-day) events."""
    starts: list[datetime] = []
    for event in _payload_events(payload):
        if not isinstance(event, dict):
            continue
        if str(event.get("status", "")).lower() == "cancelled":
            continue
        raw, all_day = _start_from_event(event)
        if raw is None or all_day:
            continue
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            start = datetime.fromtimestamp(raw, tz)
        else:
            start = _parse_iso(str(raw))
            if start.tzinfo is None or start.utcoffset() is None:
                start = start.replace(tzinfo=tz)
        starts.append(start.astimezone(tz))
    return starts


# ---------------------------------------------------------------------------
# Privacy-safe cache
# ---------------------------------------------------------------------------

def read_cache(now: datetime | None = None, *, cache_path=None, max_age=None) -> CachedAgenda:
    """Load a today-dated, fresh cache snapshot; raise AgendaUnavailable if not usable."""
    now = _local_now(now)
    max_age = CACHE_MAX_AGE if max_age is None else max_age
    path = _cache_file(cache_path)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        raise AgendaUnavailable("no calendar cache") from None
    try:
        doc = json.loads(raw)
    except ValueError:
        raise AgendaUnavailable("calendar cache is not valid JSON") from None
    if not isinstance(doc, dict):
        raise AgendaUnavailable("calendar cache is malformed")
    try:
        cached_date = date.fromisoformat(str(doc["date"]))
        fetched_at = _parse_iso(str(doc["fetched_at"]))
    except (KeyError, TypeError, ValueError):
        raise AgendaUnavailable("calendar cache is incomplete") from None
    if cached_date != now.date():
        raise AgendaUnavailable("calendar cache is not for today")
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        fetched_at = fetched_at.replace(tzinfo=now.tzinfo)
    fetched_at = fetched_at.astimezone(now.tzinfo)
    age = now - fetched_at
    if age < -CACHE_CLOCK_SKEW:
        raise AgendaUnavailable("calendar cache is from the future")
    if age > max_age:
        raise AgendaUnavailable("calendar cache is stale")

    raw_next = doc.get("next_event")
    next_event = None
    if raw_next is not None:
        try:
            next_event = _parse_iso(str(raw_next))
        except ValueError:
            raise AgendaUnavailable("calendar cache has an invalid timestamp") from None
        if next_event.tzinfo is None or next_event.utcoffset() is None:
            next_event = next_event.replace(tzinfo=now.tzinfo)
        next_event = next_event.astimezone(now.tzinfo)
        if next_event.date() != cached_date:
            raise AgendaUnavailable("calendar cache timestamp is not for its date")
        if next_event < now:
            raise AgendaUnavailable("cached event time has passed")

    source = doc.get("source")
    return CachedAgenda(
        next_event=next_event,
        date=cached_date,
        fetched_at=fetched_at,
        source=source if isinstance(source, str) else "unknown",
    )


def write_cache(next_event: datetime | None, *, now: datetime | None = None,
                source: str, cache_path=None) -> None:
    """Atomically write a cache snapshot containing only timestamps + source label."""
    now = _local_now(now)
    tz = now.tzinfo
    if not isinstance(source, str) or not _SOURCE_RE.fullmatch(source):
        raise ValueError("source must be a short connector label")
    value = None
    if next_event is not None:
        value = _local_now(next_event).astimezone(tz)
        if value.date() != now.date():
            raise ValueError("next_event must fall on today's local date")
        if value < now:
            raise ValueError("next_event is already in the past")
    doc = {
        "date": now.date().isoformat(),
        "next_event": value.isoformat(timespec="seconds") if value is not None else None,
        "fetched_at": now.isoformat(timespec="seconds"),
        "source": source,
    }
    path = _cache_file(cache_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def next_event(now: datetime | None = None, *, cache_path=None, max_age=None) -> datetime | None:
    """Return the next upcoming timed event today (timezone-aware), or None.

    Uses an authenticated local calendar CLI when available; if live sources
    are missing or fail, falls back to a fresh, today-dated privacy-safe cache.
    Raises AgendaUnavailable when neither is usable.
    """
    now = _local_now(now)
    try:
        return _fetch_live(now)
    except AgendaUnavailable as live_error:
        try:
            cached = read_cache(now, cache_path=cache_path, max_age=max_age)
        except AgendaUnavailable as cache_error:
            raise AgendaUnavailable(f"{live_error}; {cache_error}") from None
        return cached.next_event


def refresh_cache(now: datetime | None = None, *, source: str = "live",
                  cache_path=None) -> datetime | None:
    """Fetch from live sources only and record a privacy-safe cache snapshot.

    Raises AgendaUnavailable if no live source works (never writes cache from
    stale data).
    """
    now = _local_now(now)
    value = _fetch_live(now)
    write_cache(value, now=now, source=source, cache_path=cache_path)
    return value


def google_today():
    """Use the active Hermes account. Do not save titles or calendar output."""
    import shutil, json, subprocess
    exe = shutil.which('hermes')
    if not exe: raise AgendaUnavailable('Hermes not on PATH')
    now = _local_now(None)
    _, end = _day_bounds(now)
    args = dict(timeMin=now.isoformat(timespec='seconds'), timeMax=end.isoformat(timespec='seconds'),
                singleEvents=True, orderBy='startTime', showDeleted=False, maxResults=250)
    result = subprocess.run([exe,'connectors','call','googlecalendar','GOOGLECALENDAR_EVENTS_LIST',
                             '--args',json.dumps(args)],capture_output=True,timeout=24,check=True,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    envelope=json.loads(result.stdout)['data']
    if envelope.get('successful') is not True:raise AgendaUnavailable('Calendar unavailable')
    page=envelope['data']
    if not isinstance(page.get('items'),list) or page.get('nextPageToken'):raise AgendaUnavailable('Incomplete response')
    events=[e for e in page['items'] if not any(a.get('self') and a.get('responseStatus')=='declined' for a in e.get('attendees',[]))]
    return min((t for t in parse_event_starts(events,now.tzinfo) if now<t<end),default=None)

# Convenience alias: a scheduled sync job can call snapshot() to refresh the cache.
def snapshot(now: datetime | None = None, *, source: str = "live", cache_path=None):
    return refresh_cache(now, source=source, cache_path=cache_path)
