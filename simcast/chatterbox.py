"""Chatterbox voices: Resemble AI's open-source expressive voice, run by a Chatterbox server on this PC (or another
PC on the network). No key and no per-character cost: the voice is made by your own graphics card or processor.

SimCast talks to the server's OpenAI-style speech endpoint (POST <server>/v1/audio/speech), which the common
Chatterbox servers have. Each line is sent with its delivery: `exaggeration` (how much emotion: higher for a
louder booth, a bigger moment or a stronger mood), `cfg_weight` (pacing: lowered as the emotion goes up, which
keeps an excited line from rushing) and `speed`. A server that doesn't take those extra settings is asked again
without them, and SimCast remembers that for the session.

Two servers: Settings > Voices takes a main server (say, one on the graphics card) and an optional second one
(say, one on the processor's spare cores). The calls that matter (overtakes, crashes, the finish) go to the main
server, which is the quickest; the booth's chatter in quiet spells goes to the second one, so the two are made at
the same time. Either takes the other's work when it is busy or down. If neither answers in time, the line is
spoken by Kokoro (audio.py), as for any voice that can't be reached.

Voice ids are stored as 'chatterbox:<voice>' ('chatterbox:default' is the server's own default voice). The voices
offered are the ones the server lists, when it has a way to list them.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

DEFAULT = "default"
CHATTER_MAX = 30          # lines aired below this priority are the booth's chatter (filler is 20, calls 30 and up)
TIMEOUT_CALL = 8.0        # seconds a call may take before Kokoro says it instead
TIMEOUT_CHATTER = 13.0    # chatter isn't urgent: a slower server (the processor) gets longer
DOWN_FOR = 30.0           # a server that didn't answer is left alone this long
VOICE_PATHS = ("/v1/audio/voices", "/voices", "/v1/voices", "/get_predefined_voices", "/api/voices")
BASE_EXAGGERATION = {"broadcast": 0.5, "loose": 0.6, "unhinged": 0.75}
ENERGY_EXAGGERATION = (0.0, 0.05, 0.15, 0.3)
MOOD_EXAGGERATION = {"excited": 0.15, "thrilled": 0.2, "shocked": 0.15, "angry": 0.2, "frustrated": 0.05,
                     "gutted": 0.05, "amused": 0.1, "sarcastic": 0.1}

_lock = threading.Lock()
_voices: dict = {}        # server url -> [(label, 'chatterbox:<voice>')]
_busy: dict = {}          # server url -> requests in flight
_down: dict = {}          # server url -> monotonic time it may be tried again
_plain: set = set()       # servers that refused the extra settings: sent the plain request from then on
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # a local server: never through a proxy


def norm_url(url):
    """'localhost:8004/' or 'http://127.0.0.1:4123/v1' -> 'http://localhost:8004' / 'http://127.0.0.1:4123'."""
    u = str(url or "").strip().rstrip("/")
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    if u.endswith("/v1"):
        u = u[:-3]
    return u.rstrip("/")


def servers(cfg):
    """[main, second] servers that are set (the second only if it's a different one)."""
    out = []
    for k in ("chatterbox_url", "chatterbox_url2"):
        u = norm_url((cfg or {}).get(k))
        if u and u not in out:
            out.append(u)
    return out


def enabled(cfg):
    return bool(servers(cfg))


# ------------------------------------------------------------------------------------------------- voices
def _parse_voices(d):
    """Voice names from whatever a server sends: ["a", "b"], [{"name": ...}], {"voices": [...]}, {"a": {...}}."""
    if isinstance(d, dict):
        for k in ("voices", "data", "predefined_voices", "items"):
            if isinstance(d.get(k), (list, dict)):
                return _parse_voices(d[k])
        return [str(k) for k in d if isinstance(k, str)]
    out = []
    for v in d if isinstance(d, list) else []:
        if isinstance(v, str):
            name = v
        elif isinstance(v, dict):
            name = v.get("name") or v.get("voice") or v.get("id") or v.get("filename") or v.get("voice_id") or ""
        else:
            continue
        name = str(name).strip()
        if name and name not in out:
            out.append(name)
    return out


def _label(name):
    base = name.rsplit(".", 1)[0] if name.lower().endswith((".wav", ".mp3", ".flac")) else name
    return base.replace("_", " ").strip() or name


def fetch_voices(cfg, log=None, timeout=5.0):
    """The voices the main server lists, as (label, voice id) for Settings > Voices. Blocking."""
    srv = servers(cfg)
    if not srv:
        return []
    url = srv[0]
    names = []
    for path in VOICE_PATHS:
        try:
            with _opener.open(urllib.request.Request(url + path, headers={"Accept": "application/json",
                                                                         "User-Agent": "SimCast"}),
                              timeout=timeout) as resp:
                names = _parse_voices(json.loads(resp.read().decode("utf-8")))
        except Exception:
            continue
        if names:
            break
    out = [("Default voice - Chatterbox (your server)", f"chatterbox:{DEFAULT}")]
    out += sorted((f"{_label(n)} - Chatterbox (your server)", f"chatterbox:{n}") for n in names
                  if n.lower() != DEFAULT)
    with _lock:
        _voices[url] = out
    if log:
        log(f"Chatterbox: {len(names)} voices on {url}" if names else
            f"Chatterbox: {url} doesn't list its voices; its default voice is offered")
    return out


def voices(cfg):
    """The Chatterbox voices for Settings (the default voice at least, once a server is set)."""
    srv = servers(cfg)
    if not srv:
        return []
    with _lock:
        got = _voices.get(srv[0])
    return list(got) if got else [("Default voice - Chatterbox (your server)", f"chatterbox:{DEFAULT}")]


def fetch_in_background(cfg, log=None):
    srv = servers(cfg)
    if srv:
        with _lock:
            if srv[0] in _voices:
                return
        threading.Thread(target=fetch_voices, args=(dict(cfg), log), daemon=True, name="chatterbox-voices").start()


# ------------------------------------------------------------------------------------------------- delivery
def delivery(cfg, energy=1, mood="", rate=0):
    """(exaggeration, cfg_weight, speed) for one line."""
    ex = BASE_EXAGGERATION.get((cfg or {}).get("booth_tone", "broadcast"), 0.5)
    ex += ENERGY_EXAGGERATION[max(0, min(3, int(energy or 0)))]
    ex += MOOD_EXAGGERATION.get(mood or "", 0.0)
    ex = round(min(1.2, max(0.25, ex)), 2)
    cw = round(min(0.5, max(0.25, 0.5 - (ex - 0.5) * 0.4)), 2)
    speed = round(max(0.8, min(1.3, 1.0 + rate / 100.0)), 2)
    return ex, cw, speed


def body(text, voice, ex, cw, speed, plain=False):
    b = {"model": "chatterbox", "input": text, "response_format": "wav", "speed": speed}
    if voice and voice != DEFAULT:
        b["voice"] = voice
    elif plain:
        b["voice"] = "alloy"                 # OpenAI-style servers want some voice: theirs map it to the default
    if not plain:
        b.update(exaggeration=ex, cfg_weight=cw)
    return b


# ------------------------------------------------------------------------------------------------- routing
def route(cfg, priority):
    """The servers to try for a line, in order: calls on the main server (the second only if it's down or
    something fails), chatter on whichever is free, the second one first."""
    srv = servers(cfg)
    now = time.monotonic()
    with _lock:
        up = [u for u in srv if _down.get(u, 0) <= now] or srv
        busy = {u: _busy.get(u, 0) for u in up}
    if len(up) < 2:
        return up
    main, second = up[0], up[1]
    if priority >= CHATTER_MAX:
        return [main, second]
    if busy[second] and not busy[main]:
        return [main, second]
    return [second, main]


def _post(url, b, path, timeout):
    req = urllib.request.Request(url + "/v1/audio/speech", data=json.dumps(b).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "audio/wav",
                                          "User-Agent": "SimCast"})
    with _opener.open(req, timeout=timeout) as resp, open(path, "wb") as fh:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            fh.write(chunk)


def _speak_on(url, text, voice, ex, cw, speed, path, timeout):
    plain = url in _plain
    while True:
        try:
            _post(url, body(text, voice, ex, cw, speed, plain), path, timeout)
            return
        except urllib.error.HTTPError as e:
            if e.code in (400, 422) and not plain:         # it doesn't take the extra settings: send it plain
                plain = True
                with _lock:
                    _plain.add(url)
                continue
            raise


def synth(cfg, voice, text, path, energy=1, mood="", rate=0, priority=50):
    """Speak one line to a wav file on the best server for it. Raises if no server could."""
    order = route(cfg, priority)
    if not order:
        raise RuntimeError("no Chatterbox server set")
    ex, cw, speed = delivery(cfg, energy, mood, rate)
    deadline = time.monotonic() + (TIMEOUT_CALL if priority >= CHATTER_MAX else TIMEOUT_CHATTER)
    last = None
    for url in order:
        timeout = deadline - time.monotonic()
        if timeout < 1.5:                                  # out of time: Kokoro says it instead
            break
        with _lock:
            _busy[url] = _busy.get(url, 0) + 1
        try:
            _speak_on(url, text, voice, ex, cw, speed, path, timeout)
            with _lock:
                _down.pop(url, None)
            return url
        except urllib.error.HTTPError as e:
            last = e                                       # it answered: a bad voice or a server error, not down
        except Exception as e:                             # refused, unreachable or too slow
            last = e
            with _lock:
                _down[url] = time.monotonic() + DOWN_FOR
        finally:
            with _lock:
                _busy[url] = max(0, _busy.get(url, 1) - 1)
    raise last or RuntimeError("Chatterbox didn't answer")


def reset():
    """Forget what was learned about the servers (tests, and when the server settings change)."""
    with _lock:
        _voices.clear()
        _busy.clear()
        _down.clear()
        _plain.clear()
