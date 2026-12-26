"""Live Hermes Mini score cards from ESPN's public scoreboard API.

Only the standard library is used. ``scores(team)`` returns a short
``title``/``value``/``detail``/``footer`` card for the team's current or
nearest game, or ``None`` when there is no game or ESPN cannot be reached.
"""
import json
import threading
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

_ESPN = 'https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard'
_LEAGUES = (
    ('football', 'nfl', 'NFL'),
    ('basketball', 'nba', 'NBA'),
    ('baseball', 'mlb', 'MLB'),
    ('hockey', 'nhl', 'NHL'),
    ('soccer', 'usa.1', 'MLS'),
)
_LEAGUE_INDEX = {(sport, league): (sport, league, label)
                 for sport, league, label in _LEAGUES}

_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
           'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
_WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')

_PHILLY_ALIASES = {
    'eagles': ('football', 'nfl', 'Philadelphia Eagles'),
    'philadelphia eagles': ('football', 'nfl', 'Philadelphia Eagles'),
    'philly eagles': ('football', 'nfl', 'Philadelphia Eagles'),
    'phila eagles': ('football', 'nfl', 'Philadelphia Eagles'),

    'sixers': ('basketball', 'nba', 'Philadelphia 76ers'),
    'sixer': ('basketball', 'nba', 'Philadelphia 76ers'),
    '76ers': ('basketball', 'nba', 'Philadelphia 76ers'),
    '76er': ('basketball', 'nba', 'Philadelphia 76ers'),
    'philadelphia 76ers': ('basketball', 'nba', 'Philadelphia 76ers'),
    'philadelphia sixers': ('basketball', 'nba', 'Philadelphia 76ers'),
    'philly 76ers': ('basketball', 'nba', 'Philadelphia 76ers'),
    'philly sixers': ('basketball', 'nba', 'Philadelphia 76ers'),
    'phila 76ers': ('basketball', 'nba', 'Philadelphia 76ers'),

    'phillies': ('baseball', 'mlb', 'Philadelphia Phillies'),
    'phils': ('baseball', 'mlb', 'Philadelphia Phillies'),
    'philadelphia phillies': ('baseball', 'mlb', 'Philadelphia Phillies'),
    'philly phillies': ('baseball', 'mlb', 'Philadelphia Phillies'),
    'phila phillies': ('baseball', 'mlb', 'Philadelphia Phillies'),

    'flyers': ('hockey', 'nhl', 'Philadelphia Flyers'),
    'philadelphia flyers': ('hockey', 'nhl', 'Philadelphia Flyers'),
    'philly flyers': ('hockey', 'nhl', 'Philadelphia Flyers'),
    'phila flyers': ('hockey', 'nhl', 'Philadelphia Flyers'),

    'union': ('soccer', 'usa.1', 'Philadelphia Union'),
    'philadelphia union': ('soccer', 'usa.1', 'Philadelphia Union'),
    'philly union': ('soccer', 'usa.1', 'Philadelphia Union'),
    'phila union': ('soccer', 'usa.1', 'Philadelphia Union'),
}

_CACHE = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL = 45.0
_FAIL_TTL = 1.0
_TIMEOUT = 6
_MAX_WORKERS = 4
_ATTEMPTS = 3


def _norm(value):
    """Case, accent and punctuation insensitive comparison key."""
    if not isinstance(value, str):
        return ''
    text = unicodedata.normalize('NFKD', value)
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    text = ''.join(ch if ch.isalnum() else ' ' for ch in text.lower())
    words = text.split()
    if words and words[0] == 'the':
        words = words[1:]
    return ' '.join(words)


_ALIASES = {_norm(k): v for k, v in _PHILLY_ALIASES.items()}

# Nicknames shared by teams in more than one major league; a bare nickname
# alone cannot identify a team, so it returns no card.
_AMBIGUOUS_NICKNAMES = {
    'cardinals', 'giants', 'jets', 'kings', 'panthers', 'rangers',
}


def _clip(text, limit):
    text = ' '.join(str(text).split())
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 1)].rstrip() + '…'


def _localize(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def _parse_dt(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        text = value.strip()
        if text.endswith(('Z', 'z')):
            text = text[:-1] + '+00:00'
        dt = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fetch(sport, league, date=None):
    """Fetch one scoreboard, cached briefly; failures return None."""
    key = (sport, league, date)
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and entry[0] > now:
            return entry[1]

    url = _ESPN.format(sport=sport, league=league)
    if date:
        url += '?dates=' + str(date)
    data = None
    for attempt in range(_ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) HermesMini/1.0',
                'Accept': 'application/json',
            })
            with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
                payload = json.loads(response.read().decode('utf-8'))
            if isinstance(payload, dict) and isinstance(payload.get('events', []), list):
                data = payload
                break
        except Exception:
            data = None
        # A short backoff keeps a transient ESPN throttle/network blip from
        # turning a real game into a blank card.
        if attempt < _ATTEMPTS - 1:
            time.sleep(0.3 if attempt == 0 else 0.8)

    ttl = _CACHE_TTL if data is not None else _FAIL_TTL
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic() + ttl, data)
    return data


def _fetch_jobs(jobs):
    """Fetch (league, date) jobs concurrently; return list of results."""
    if not jobs:
        return []
    workers = min(_MAX_WORKERS, len(jobs))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(
            lambda job: (job[0], job[1],
                         _fetch(job[0][0], job[0][1], job[1])),
            jobs))


def _competition(event):
    comps = event.get('competitions')
    if isinstance(comps, list) and comps and isinstance(comps[0], dict):
        return comps[0]
    return None


def _competitors(comp):
    comps = comp.get('competitors') if comp else None
    if not isinstance(comps, list):
        return []
    return [c for c in comps if isinstance(c, dict)]


def _event_dt(event, comp=None):
    comp = comp or _competition(event)
    value = (comp or {}).get('date') or event.get('date')
    return _parse_dt(value)


def _state_info(event, comp):
    status = None
    if comp and isinstance(comp.get('status'), dict) and comp['status'].get('type'):
        status = comp['status']
    if not isinstance(status, dict):
        status = event.get('status') if isinstance(event.get('status'), dict) else {}
    stype = status.get('type') if isinstance(status.get('type'), dict) else {}
    state = stype.get('state') or ''
    if state not in ('pre', 'in', 'post'):
        name = (stype.get('name') or '').upper()
        if 'IN_PROGRESS' in name:
            state = 'in'
        elif 'FINAL' in name or 'FULL_TIME' in name:
            state = 'post'
        else:
            state = 'pre'
    return status, stype, state


def _events_from(results, default=True):
    """Turn fetched payloads into (league, event) pairs."""
    now = datetime.now(timezone.utc)
    out = []
    for league, date, payload in results:
        if not isinstance(payload, dict):
            continue
        events = payload.get('events')
        if not isinstance(events, list):
            continue
        for event in events:
            if not isinstance(event, dict):
                continue
            if default:
                # ESPN's default scoreboard can point months ahead in the
                # offseason (e.g. MLB spring training); keep it current.
                dt = _event_dt(event)
                if dt is None:
                    continue
                delta = (dt - now).total_seconds()
                if delta < -72 * 3600 or delta > 84 * 3600:
                    continue
            out.append((league, event))
    return out


def _dedupe(items):
    seen = set()
    out = []
    for league, event in items:
        key = (league[0], league[1],
               str(event.get('id') or event.get('uid') or id(event)))
        if key in seen:
            continue
        seen.add(key)
        out.append((league, event))
    return out


def _name_sets(team):
    """Return (full names, nicknames) for an ESPN team object."""
    if not isinstance(team, dict):
        return set(), set()
    display = _norm(team.get('displayName'))
    location = _norm(team.get('location'))
    name = _norm(team.get('name'))
    short = _norm(team.get('shortDisplayName'))
    nickname = _norm(team.get('nickname'))

    fulls = {v for v in (display, _norm(location + ' ' + name)) if v}

    def city_like(value):
        return bool(value and display.startswith(value + ' ')
                    and len(display) > len(value) + 1)

    nicks = set()
    for value in (name, short, nickname):
        if value and value != location and not city_like(value):
            nicks.add(value)
    return fulls, nicks


def _match_events(events, query, target=None):
    """Find (league, event, competitor) items matching the query/team."""
    if target is not None:
        target_league, target_name = target
        key = (target_league[0], target_league[1])
        wanted = _norm(target_name)
        hits = []
        for league, event in events:
            if (league[0], league[1]) != key:
                continue
            comp = _competition(event)
            for competitor in _competitors(comp):
                team = competitor.get('team') or {}
                if _norm(team.get('displayName')) == wanted:
                    hits.append((league, event, competitor))
        return hits

    full_hits = []
    nick_hits = []
    nick_ids = set()
    for league, event in events:
        comp = _competition(event)
        for competitor in _competitors(comp):
            team = competitor.get('team') or {}
            fulls, nicks = _name_sets(team)
            if query in fulls:
                full_hits.append((league, event, competitor))
            elif query in nicks:
                nick_hits.append((league, event, competitor))
                nick_ids.add((league[0], league[1],
                              str(team.get('id') or _norm(team.get('displayName')))))
    if full_hits:
        return full_hits
    if query in _AMBIGUOUS_NICKNAMES:
        return []
    if len(nick_ids) == 1:
        return nick_hits
    return []


def _short_name(team):
    if not isinstance(team, dict):
        return ''
    display = team.get('displayName') or ''
    short = team.get('shortDisplayName') or ''
    # Some soccer clubs report the city as shortDisplayName
    # ("Philadelphia" for Philadelphia Union).
    if short and display.startswith(short + ' ') and len(display) > len(short) + 1:
        short = display[len(short) + 1:]
    return (short or team.get('name') or display
            or team.get('abbreviation') or '').strip()


def _abbr(team):
    if not isinstance(team, dict):
        return ''
    return str(team.get('abbreviation') or '').strip()


def _title(away_team, home_team):
    a_short = _short_name(away_team)
    h_short = _short_name(home_team)
    a_abbr = _abbr(away_team)
    h_abbr = _abbr(home_team)
    candidates = [
        f'{a_short} at {h_short}',
        f'{a_short} at {h_abbr}',
        f'{a_abbr} at {h_short}',
        f'{a_abbr} at {h_abbr}',
    ]
    for candidate in candidates:
        candidate = ' '.join(candidate.split())
        if candidate and len(candidate) <= 25:
            return candidate
    return _clip(candidates[0] or 'Game', 25)


def _score(competitor):
    value = competitor.get('score') if isinstance(competitor, dict) else None
    if isinstance(value, dict):
        shown = value.get('displayValue')
        if shown not in (None, ''):
            return str(shown).strip()
        raw = value.get('value')
        if isinstance(raw, float) and raw.is_integer():
            return str(int(raw))
        value = raw
    if value is None:
        return ''
    return str(value).strip()


def _clock(local_dt):
    if local_dt is None:
        return 'TBD'
    hour = local_dt.hour % 12 or 12
    suffix = 'AM' if local_dt.hour < 12 else 'PM'
    return f'{hour}:{local_dt.minute:02d} {suffix}'


def _date_label(local_dt):
    if local_dt is None:
        return ''
    return f'{_WEEKDAYS[local_dt.weekday()]} {_MONTHS[local_dt.month - 1]} {local_dt.day}'


def _record(competitor):
    records = competitor.get('records') if isinstance(competitor, dict) else None
    if not isinstance(records, list):
        return ''
    for record in records:
        if isinstance(record, dict) and record.get('name') == 'overall':
            summary = str(record.get('summary') or '').strip()
            if summary:
                return summary
    for record in records:
        if isinstance(record, dict) and record.get('type') == 'total':
            summary = str(record.get('summary') or '').strip()
            if summary:
                return summary
    return ''


def _broadcast(comp):
    shown = comp.get('broadcast')
    if isinstance(shown, str) and shown.strip():
        return shown.strip()
    groups = comp.get('broadcasts')
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            names = group.get('names')
            if isinstance(names, list):
                for name in names:
                    if isinstance(name, str) and name.strip():
                        return name.strip()
    return ''


def _footer(league_label, comp, away, home):
    a_team = away.get('team') or {}
    h_team = home.get('team') or {}
    a_record = _record(away)
    h_record = _record(home)
    if a_record and h_record:
        a_short, h_short = _short_name(a_team), _short_name(h_team)
        a_abbr, h_abbr = _abbr(a_team), _abbr(h_team)
        candidates = [
            f'{a_short} {a_record} · {h_short} {h_record}',
            f'{a_short} {a_record} · {h_abbr} {h_record}',
            f'{a_abbr} {a_record} · {h_short} {h_record}',
            f'{a_abbr} {a_record} · {h_abbr} {h_record}',
            f'{a_record} · {h_record}',
        ]
        for candidate in candidates:
            candidate = ' '.join(candidate.split())
            if candidate and len(candidate) <= 32:
                return candidate

    tv = _broadcast(comp)
    if tv:
        text = f'{league_label} · {tv}'
        if len(text) <= 32:
            return text
    venue = (comp.get('venue') or {}).get('fullName') if isinstance(comp.get('venue'), dict) else ''
    if isinstance(venue, str) and venue.strip():
        text = f'{league_label} · {venue.strip()}'
        if len(text) <= 32:
            return text
    return _clip(league_label or 'ESPN', 32)


def _format_card(league, event):
    sport, league_key, league_label = league
    comp = _competition(event)
    if comp is None:
        return None
    competitors = _competitors(comp)
    if len(competitors) < 2:
        return None

    home = next((c for c in competitors if c.get('homeAway') == 'home'), None)
    away = next((c for c in competitors if c.get('homeAway') == 'away'), None)
    if home is None or away is None or home is away:
        home = competitors[0]
        away = competitors[1]

    away_team = away.get('team') or {}
    home_team = home.get('team') or {}
    title = _clip(_title(away_team, home_team), 25)

    status, stype, state = _state_info(event, comp)
    dt = _event_dt(event, comp)
    local_dt = _localize(dt)
    date_text = _date_label(local_dt)

    name_upper = (stype.get('name') or '').upper()
    desc = str(stype.get('description') or '').strip()
    detail_src = str(stype.get('detail') or desc).strip()
    short_detail = str(stype.get('shortDetail') or detail_src).strip()
    blob = f'{name_upper} {desc} {detail_src} {short_detail}'.lower()

    special = ''
    if 'postpon' in blob:
        special = 'Postponed'
    elif 'cancel' in blob:
        special = 'Canceled'
    elif 'suspend' in blob:
        special = 'Suspended'
    elif 'delay' in blob:
        special = 'Rain delay' if 'rain' in blob else 'Delayed'

    away_score = _score(away)
    home_score = _score(home)
    scoreline = f'{away_score}-{home_score}' if away_score and home_score else ''

    if special in ('Postponed', 'Canceled', 'Suspended'):
        value = {'Postponed': 'PPD', 'Canceled': 'CNCL', 'Suspended': 'SUSP'}[special]
        detail = f'{special} · {date_text}' if date_text else special
    elif state == 'in':
        if special:
            value = scoreline or 'Delay'
            detail = f'{special} · {date_text}' if date_text else special
        else:
            value = scoreline or _clock(local_dt) or 'Live'
            status_text = short_detail or detail_src or desc or 'Live'
            detail = f'{status_text} · {date_text}' if date_text else status_text
    elif special:
        value = scoreline or ('Rain' if special == 'Rain delay' else 'Delay')
        detail = f'{special} · {date_text}' if date_text else special
    elif state == 'post':
        value = scoreline or 'No score'
        status_text = detail_src or desc or 'Final'
        detail = f'{status_text} · {date_text}' if date_text else status_text
    else:
        value = _clock(local_dt)
        detail = f'Scheduled · {date_text}' if date_text else 'Scheduled'

    footer = _footer(league_label, comp, away, home)
    return {
        'title': title,
        'value': _clip(value, 16),
        'detail': _clip(detail, 32),
        'footer': _clip(footer, 32),
    }


def _rank(item, now_utc, today):
    league, event, competitor = item
    comp = _competition(event)
    _status, _stype, state = _state_info(event, comp)
    dt = _event_dt(event, comp)
    local_dt = _localize(dt)
    if state == 'in':
        bucket = 0
    elif local_dt is not None and local_dt.date() == today:
        bucket = 1
    elif state == 'post':
        bucket = 2
    else:
        bucket = 3
    delta = abs((dt - now_utc).total_seconds()) if dt else 1e12
    return (bucket, delta, str(event.get('id') or ''))


def scores(team):
    """Return a short score card for *team*, or None if there is no game.

    Supports Philadelphia's teams (Eagles, Sixers/76ers, Phillies, Flyers,
    Union) by nickname and full team names across the major US leagues
    (NFL, NBA, MLB, NHL, MLS). Network/parse failures return None.
    """
    query = _norm(team) if isinstance(team, str) else ''
    if not query:
        return None

    alias = _ALIASES.get(query)
    target = None
    if alias is not None:
        sport, league, full_name = alias
        leagues = (_LEAGUE_INDEX[(sport, league)],)
        target = (_LEAGUE_INDEX[(sport, league)], full_name)
    else:
        leagues = _LEAGUES

    try:
        # ESPN's default scoreboard already covers each league's current
        # slate; fall back to explicit nearby dates for teams just outside it.
        primary = _fetch_jobs([(league, None) for league in leagues])
        events = _dedupe(_events_from(primary, default=True))
        matches = _match_events(events, query, target)

        if not matches and any(payload is not None for _lg, _d, payload in primary):
            base = datetime.now().astimezone()
            dates = [(base + timedelta(days=offset)).strftime('%Y%m%d')
                     for offset in (-1, 0, 1)]
            jobs = [(league, date) for date in dates for league in leagues]
            nearby = _fetch_jobs(jobs)
            events = _dedupe(events + _events_from(nearby, default=False))
            matches = _match_events(events, query, target)

        if not matches:
            return None

        now_utc = datetime.now(timezone.utc)
        today = datetime.now().astimezone().date()
        best = min(matches, key=lambda item: _rank(item, now_utc, today))
        return _format_card(best[0], best[1])
    except Exception:
        return None
