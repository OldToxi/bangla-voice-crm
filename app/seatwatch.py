"""
Side task: Star Cineplex seat watcher (Telegram).

Runs as a daemon thread inside the call-desk server when TG_BOT_TOKEN is set.
If it is not set, start() does nothing, so this file has zero effect on the app
unless you deliberately turn it on with environment variables.

It is fully self-contained (standard library only) and shares no state with the
rest of the app. Any error stays inside its own thread and is logged, never
raised into the server.

Enable by setting on the server:
    TG_BOT_TOKEN      Telegram bot token (@BotFather)
    TG_CHAT_ID        your chat id
Optional:
    WATCH_MOVIE_ID    default: Avengers: Doomsday
    WATCH_CITIES      default: Dhaka,Chattogram
    WATCH_MIN_SEATS   default: 2
    WATCH_FORMAT      2D / 3D (default: any)
    WATCH_INTERVAL    seconds between checks (default: 60, min 30)
"""

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))  # show times are Dhaka local; the server runs on UTC

API = "https://api.kichole.com/inventory/api"
DEFAULT_MOVIE_ID = "644a3bb9-0dca-4b45-87b4-f86c90936dc5"  # Avengers: Doomsday

# venueId prefix -> (branch name, city, page slug). From starcineplex.com/branches.
VENUES = {
    "c4671ef9": ("Bangladesh Military Museum, Bijoy Shoroni", "Dhaka", "bangladesh-military-museum"),
    "8be12859": ("Bashundhara City, Panthapath", "Dhaka", "bashundhara-city"),
    "1ab63a71": ("Centrepoint, Uttara", "Dhaka", "centrepoint-uttara"),
    "9dfeb55a": ("Shimanto Shambhar, Dhanmondi 2", "Dhaka", "shimanto-shambhar"),
    "b6bfb03a": ("SKS Tower, Mohakhali", "Dhaka", "sks-tower"),
    "07ce0273": ("Sony Square, Mirpur", "Dhaka", "sony-square"),
    "3b3e2a8a": ("Shimanto Tower, Narayanganj", "Narayanganj", "shimanto-tower-narayanganj"),
    "429925b0": ("Bali Arcade, Chattogram", "Chattogram", "bali-arcade"),
    "ec41bb92": ("Finlay Square, Chattogram", "Chattogram", "finlay-square-chattogram"),
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (seat watcher)",
    "Accept": "application/json",
    "Origin": "https://starcineplex.com",
    "Referer": "https://starcineplex.com/",
}

_started = False


def _log(msg):
    print(f"[seatwatch {datetime.now(DHAKA):%H:%M:%S}] {msg}", flush=True)


def _venue(vid):
    return VENUES.get(vid[:8], (f"venue {vid[:8]}", "?", ""))


def _seats_url(show_id):
    """Direct link to this exact show's seat-selection page."""
    return f"https://starcineplex.com/shows/{show_id}/seats"


def _get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _seat_status(show_id):
    """Live free seats for one show, or None if it can't be read. The
    /availability endpoint is authoritative; the show list's availableSeats
    count can be stale, so we never report based on it."""
    try:
        a = _get_json(f"{API}/shows/{show_id}/availability")
    except Exception as e:
        _log(f"availability failed for {show_id[:8]}: {e}")
        return None
    seats = a.get("seats")
    if not isinstance(seats, list):
        return None
    return [x["label"] for x in seats if x.get("status") == "Available"]


def _telegram(token, chat, text):
    """Send to every chat id in TG_CHAT_ID (comma-separated)."""
    for chat_id in (c.strip() for c in chat.split(",")):
        if not chat_id:
            continue
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": text,
                                       "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20)
        except Exception as e:
            _log(f"telegram send to {chat_id} failed: {e}")


def _still_bookable(s, now):
    """True only if the show hasn't started and online sales are still open.
    The API keeps past shows as "Selling", so the date alone is not enough."""
    try:
        start = datetime.strptime(f"{s['date']} {s['time']}", "%Y-%m-%d %H:%M").replace(tzinfo=DHAKA)
    except Exception:
        return False
    cutoff = s.get("effectiveOnlineSalesCutoffMinutes") or 0
    return now < start - timedelta(minutes=cutoff)


def _loop(token, chat, movie_id, cities, min_seats, fmt, interval):
    _log(f"watching (cities={sorted(cities) or 'all'}, min_seats={min_seats}, "
         f"format={fmt or 'any'}, every {interval}s)")
    _telegram(token, chat, "✅ Seat watcher running on the server.")
    alerted = {}
    while True:
        try:
            now = datetime.now(DHAKA)
            shows = [s for s in _get_json(f"{API}/shows?movieId={movie_id}")
                     if s.get("movieId") == movie_id and s.get("status") == "Selling"
                     and _still_bookable(s, now)
                     and (not cities or _venue(s["venueId"])[1].lower() in cities)
                     and (not fmt or s["format"].upper() == fmt)]
            for s in shows:
                seats = _seat_status(s["id"])          # authoritative live check
                if seats is None:                      # couldn't read -> claim nothing
                    continue
                time.sleep(0.25)
                if len(seats) < min_seats:
                    alerted.pop(s["id"], None)
                    continue
                # Re-verify right before alerting, so seats taken mid-cycle are
                # never reported.
                confirmed = _seat_status(s["id"])
                if confirmed is not None:
                    seats = confirmed
                if len(seats) < min_seats:
                    alerted.pop(s["id"], None)
                    continue
                new = set(seats) - alerted.get(s["id"], set())
                alerted[s["id"]] = set(seats)
                if not new:
                    continue
                name = _venue(s["venueId"])[0]
                when = datetime.strptime(f"{s['date']} {s['time']}", "%Y-%m-%d %H:%M").strftime("%a %d %b, %I:%M %p")
                seats_sorted = sorted(seats)
                now = datetime.now(DHAKA).strftime("%I:%M %p")
                _log(f"OPEN: {name} | {when} {s['format']} | {', '.join(seats_sorted)} | {_seats_url(s['id'])}")
                _telegram(token, chat,
                          f"\U0001F3AC Avengers: Doomsday — {len(seats)} seat(s) free (as of {now})\n"
                          f"{name}\n{when} ({s['format']})\n"
                          f"Seats: {', '.join(seats_sorted)}\n{_seats_url(s['id'])}\n"
                          f"Book fast — seats can be taken within minutes.")
        except Exception as e:
            _log(f"check failed: {e}")
        time.sleep(interval)


def start():
    """Start the watcher in a daemon thread, only if configured. Never raises."""
    global _started
    try:
        if _started:
            return
        token = os.getenv("TG_BOT_TOKEN", "").strip()
        chat = os.getenv("TG_CHAT_ID", "").strip()
        if not token or not chat:
            return  # not configured: do nothing, zero effect on the app
        movie_id = os.getenv("WATCH_MOVIE_ID", DEFAULT_MOVIE_ID).strip() or DEFAULT_MOVIE_ID
        cities = {c.strip().lower() for c in os.getenv("WATCH_CITIES", "Dhaka,Chattogram").split(",") if c.strip()}
        min_seats = int(os.getenv("WATCH_MIN_SEATS", "2") or "2")
        fmt = (os.getenv("WATCH_FORMAT", "") or "").upper()
        interval = max(30, int(os.getenv("WATCH_INTERVAL", "60") or "60"))
        t = threading.Thread(target=_loop,
                             args=(token, chat, movie_id, cities, min_seats, fmt, interval),
                             name="seatwatch", daemon=True)
        t.start()
        _started = True
    except Exception as e:  # must never break server startup
        _log(f"failed to start: {e}")
