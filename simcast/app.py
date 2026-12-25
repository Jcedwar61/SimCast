"""SimCast's engine room: reads the sim (or the demo race), keeps the race tracker and the director going, and
holds what the window shows. Settings live in %APPDATA%\\SimCast\\config.json, the log in simcast.log next to it."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import traceback
from collections import deque

from .audio import BroadcastAudio, SimAudio
from .link import DUCK_LEVELS, SimCoachLink
from .demo import DemoRace
from .director import Director
from .memory import Memory
from .history import RaceContext, context_path
from .race import RaceTracker
from .nascar import NascarTracker
from .solo import RallyTracker, SoloTracker, StageStore
from . import ai as ai_mod
from . import keystore, nascar, persona, providers, sims
from .assist import ASSIST_CHOICES, assist_label

APP_NAME = "SimCast"
APP_VERSION = "1.23"
APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SimCast")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "simcast.log")
_LOG_LOCK = threading.Lock()


def file_log(msg):
    """One line in %APPDATA%\\SimCast\\simcast.log (kept under 2 MB: the old one goes to simcast.log.old)."""
    try:
        with _LOG_LOCK:
            os.makedirs(APP_DIR, exist_ok=True)
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + str(msg).rstrip() + "\n")
                big = fh.tell() > 2_000_000
            if big:
                os.replace(LOG_PATH, LOG_PATH + ".old")
    except Exception:
        pass

LOOP_HZ = 30
DEFAULTS = {
    "lead_name": "Ben", "analyst_name": "Kate", "pit_name": "Mia",
    "lead_voice": "en-GB-RyanNeural", "analyst_voice": "en-GB-SoniaNeural", "pit_voice": "en-AU-NatashaNeural",
    "tts": "on", "speech_rate": 0,
    "volume": 0.9, "audio_out": "", "simcoach_duck": "under",
    "chatter": "normal", "focus": "balanced", "pit_reporter": True, "ai_colour": True,
    "driver_name": "", "ai_provider": "openai", "ai_fallback": True, "ai_free_first": True,
    "groq_api_key": "", "openrouter_api_key": "", "groq_model": "auto", "openrouter_model": "auto",
    "openai_api_key": "", "gemini_api_key": "", "deepseek_api_key": "", "anthropic_api_key": "",
    "elevenlabs_api_key": "", "anthropic_model": "auto",
    "openai_model": "auto", "gemini_model": "auto", "deepseek_model": "auto", "openai_tts_model": "auto",
    "f1_port": 20777, "dr2_port": 20779, "forza_port": 5300, "udp_share_simhub": True, "game_setup": True, "guide_seen": False,
    "captions": False, "captions_pos": None, "window": None,
    "check_updates": True, "update_skip": "",
    "nascar": "auto", "nascar_stages": "", "nascar_voices": True,
    "booth_tone": "broadcast", "swearing": False, "banter": "normal", "driver_pronouns": "auto",
    "ai_convo": "auto", "drive_mode": "stream", "race_sponsor": "", "race_name": "",
    "history": True, "history_spoilers": "after",
    "memory": True, "roster_file": "", "obs_captions": False, "obs_port": 8686, "twitch_channel": "",
    "simhub_link": True, "simhub_port": 8687,
    "twitch_chat": True, "twitch_only_booth": False, "twitch_moderate": True,
    "ai_assist": "auto", "recap_ai": True, "season_stories": True,
    "recap": True, "recap_offset": 0, "ai_rates": "", "hotkey_skip": "", "hotkey_mute": "", "hotkey_me": "", "hotkey_mode": "", "hotkey_nascar": "", "my_sponsors": "", "driver_sponsors": "", "invent_sponsors": True,
}
STYLES = {   # the booth in one click; Custom is anything else
    "tv": {"chatter": "normal", "focus": "balanced", "booth_tone": "broadcast", "swearing": False, "banter": "normal"},
    "late": {"chatter": "chatty", "focus": "balanced", "booth_tone": "loose", "swearing": True, "banter": "lots"},
    "pub": {"chatter": "chatty", "focus": "me", "booth_tone": "unhinged", "swearing": True, "banter": "lots"},
}


NASCAR_VOICES = {"lead": "en-US-AndrewMultilingualNeural", "analyst": "en-US-AvaMultilingualNeural",
                 "pit": "en-US-EmmaMultilingualNeural"}         # the most natural free American voices


def style_of(cfg):
    """The style the settings match, or 'custom'."""
    return next((k for k, v in STYLES.items() if all(cfg.get(x) == y for x, y in v.items())), "custom")


CHOICES = {"tts": ("on", "off"), "chatter": ("quiet", "normal", "chatty"),
           "focus": ("field", "balanced", "me"), "ai_provider": tuple(providers.AI_PROVIDERS),
           "simcoach_duck": tuple(DUCK_LEVELS), "booth_tone": persona.TONES, "banter": persona.BANTER,
           "driver_pronouns": persona.PRONOUN_CHOICES, "ai_convo": providers.CONVO_CHOICES,
           "ai_assist": ASSIST_CHOICES,
           "drive_mode": ("stream", "driver"), "nascar": nascar.CHOICES,
           "history_spoilers": ("after", "always", "never")}
SECRET_KEYS = ("openai_api_key", "gemini_api_key", "deepseek_api_key", "anthropic_api_key", "groq_api_key",
               "openrouter_api_key", "elevenlabs_api_key")
UDP_PORTS = ("f1_port", "dr2_port", "forza_port")


_UNREAD = set()          # settings files that are there but couldn't be opened: copied aside before the first save


def _open_patiently(path):
    """Open a settings file; one that's in use for a moment (antivirus, backup, OneDrive) is waited for."""
    for wait in (0.1, 0.2, 0.4, 0.8, None):
        try:
            return open(path, encoding="utf-8-sig")        # -sig: Notepad may have saved it with a byte order mark
        except FileNotFoundError:
            raise
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def load_config(path=None):
    path = path or CONFIG_PATH
    cfg = dict(DEFAULTS)
    try:
        with _open_patiently(path) as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            cfg.update({k: v for k, v in d.items() if k in DEFAULTS})
            for k in SECRET_KEYS:                          # stored encrypted for this Windows account (keystore.py)
                cfg[k] = keystore.unprotect(cfg.get(k))
    except FileNotFoundError:
        pass
    except Exception as e:
        # Kept, not overwritten by the next save: it holds the keys, and a typo in it can be put right by hand.
        kept = ""
        if isinstance(e, ValueError):
            try:
                os.replace(path, path + ".bad")
                kept = f" The old file is kept as {path}.bad."
            except OSError:
                _UNREAD.add(path)
        else:
            _UNREAD.add(path)
        msg = f"Settings unreadable ({e}); using defaults.{kept}"
        print(msg)
        file_log(msg)
    return clean_config(cfg)


def clean_config(cfg):
    if cfg.get("tts") in ("edge", "kokoro", "google", "openai"):      # settings from SimCast 1.0
        cfg["tts"] = "on"
    for k, usual in DEFAULTS.items():                      # a hand-edited or damaged file: only text where text goes
        if isinstance(usual, str) and not isinstance(cfg.get(k), str):
            v = cfg.get(k)
            cfg[k] = str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else usual
        elif isinstance(usual, bool) and not isinstance(cfg.get(k), bool):
            cfg[k] = bool(cfg[k]) if isinstance(cfg.get(k), (int, float)) else usual
    for k, opts in CHOICES.items():
        if cfg.get(k) not in opts:
            cfg[k] = DEFAULTS[k]
    try:
        cfg["volume"] = max(0.0, min(1.0, float(cfg.get("volume", 0.9))))
    except (TypeError, ValueError):
        cfg["volume"] = 0.9
    try:
        cfg["speech_rate"] = max(-30, min(30, int(cfg.get("speech_rate", 0))))
    except (TypeError, ValueError, OverflowError):
        cfg["speech_rate"] = 0
    for k in ("lead_name", "analyst_name", "pit_name", "driver_name"):
        cfg[k] = " ".join(str(cfg.get(k) or "").split())[:40]
    for k in ("race_sponsor", "my_sponsors", "race_name"):
        cfg[k] = " ".join(str(cfg.get(k) or "").split())[:120]
    cfg["driver_sponsors"] = str(cfg.get("driver_sponsors") or "").strip()[:2000]
    cfg["nascar_stages"] = nascar.clean_stages(cfg.get("nascar_stages"))
    for k in ("swearing", "invent_sponsors", "nascar_voices", "twitch_moderate", "recap_ai", "season_stories",
              "ai_free_first", "ai_fallback"):
        cfg[k] = bool(cfg.get(k, DEFAULTS[k]))
    for k in UDP_PORTS + ("obs_port", "simhub_port"):
        try:
            cfg[k] = max(1024, min(65535, int(cfg.get(k) or DEFAULTS[k])))
        except (TypeError, ValueError, OverflowError):
            cfg[k] = DEFAULTS[k]
    for k in SECRET_KEYS:                                  # pasted keys come with spaces and line breaks
        cfg[k] = "".join(str(cfg.get(k) or "").split())
    if not re.fullmatch(r"\d{3,5}x\d{3,5}", str(cfg.get("window") or "")):
        cfg["window"] = None
    pos = cfg.get("captions_pos")
    if not (isinstance(pos, list) and len(pos) == 2 and
            all(isinstance(v, (int, float)) and abs(v) < 100000 for v in pos)):
        cfg["captions_pos"] = None
    cfg["twitch_channel"] = str(cfg.get("twitch_channel") or "").strip()[:80]
    for k in ("lead_voice", "analyst_voice", "pit_voice"):
        if str(cfg.get(k) or "").startswith("chatterbox:"):       # a voice from SimCast 1.22, taken out since
            cfg[k] = DEFAULTS[k]
    try:
        cfg["recap_offset"] = max(0, min(36000, int(cfg.get("recap_offset") or 0)))
    except (TypeError, ValueError, OverflowError):
        cfg["recap_offset"] = 0
    cfg["check_updates"] = bool(cfg.get("check_updates", True))
    cfg["update_skip"] = str(cfg.get("update_skip") or "")[:40]
    return cfg


def save_config(cfg, path=None):
    path = path or CONFIG_PATH
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if path in _UNREAD and os.path.exists(path):
            shutil.copy2(path, path + ".bad")              # (if even that fails, this save does too)
        _UNREAD.discard(path)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({k: keystore.protect(cfg.get(k)) if k in SECRET_KEYS else cfg.get(k) for k in DEFAULTS},
                      fh, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        print(f"Couldn't save settings: {e}")


class SimCast:
    def __init__(self, cfg=None, audio=None, log=print, booth=True, save=True):
        self.cfg = clean_config(dict(DEFAULTS, **(cfg or load_config())))
        self.save_enabled = save
        self.log = log
        sims._LOG[0] = log
        self.lines: deque = deque(maxlen=200)
        self.line_seq = 0                                  # numbers the lines, for the OBS captions page
        self.captions_server = None
        self.simhub_link = None                            # simhub.py: the booth on a SimHub dashboard
        self.chat = None
        self.events_seen = 0
        self.stages = StageStore(os.path.join(APP_DIR, "stages.json") if save else None)
        self.mode = "field"
        self._mode_cand, self._mode_n = "field", 0
        self.nascar_race = None                            # the NASCAR button: on/off for this race, None: Settings
        self._nascar_race_track = None
        self.tracker = RaceTracker(log=log)
        if audio is None:
            audio = BroadcastAudio(self.config, on_line=self._on_line, log=log, openai_client=self._openai_client,
                                   link=SimCoachLink(log=log))
        else:
            audio.on_line = self._on_line
        self.audio = audio
        self.booth = ai_mod.AIBooth(self.config, providers.ai_chat, providers._json_reply,
                                    label_fn=providers.ai_label, log=log,
                                    stream_fn=providers.ai_chat_stream) if booth else None
        # a second booth for the conversations, on its own provider (DeepSeek, say) and its own thread
        self.convo_booth = ai_mod.AIBooth(self.config, providers.convo_chat, providers._json_reply,
                                          label_fn=providers.convo_label, log=log) if booth else None
        if booth:
            providers.detect_in_background(self.cfg, log=log)
            from . import eleven
            eleven.fetch_in_background(self.cfg, log=log)
        self.director = Director(self.tracker, self.audio, self.config, booth=self.booth, log=log,
                                 convo_booth=self.convo_booth)
        self.memory = Memory(os.path.join(APP_DIR, "memory.json"), log=log) if save else None
        self.director.set_memory(self.memory)
        from .recap import Recap
        self.director.recap = Recap(os.path.join(APP_DIR, "Recaps"), log=log) if save else None
        self._ready_race = (-1e9, None, None)       # (checked at, file mtime, event name): Historic Roster's race
        self.status = "Waiting for a sim..."
        self.source = None
        self.demo = None
        self.readers = None
        self._reopen = False                               # a UDP port changed: open the sims' readers again
        self.last_frame_t = None
        self.lock = threading.RLock()
        self.sims = []                     # detect.scan(): the supported sims installed on this PC
        self.errors = deque(maxlen=5)

    # -------------------------------------------------------------- settings
    def config(self):
        cfg = dict(self.cfg)
        cfg["_nascar"] = self.__dict__.get("mode") in ("nascar", "nascar_solo")
        # The real race Historic Roster set up (history.py): the race's name when none is typed. Kept out of
        # "race_name" so the Settings window never shows or saves it.
        hist = getattr(self.__dict__.get("tracker"), "history", None)
        cfg["_real_race"] = hist.name if hist is not None and cfg.get("history", True) else ""
        if cfg["_nascar"] and cfg.get("nascar_voices", True):
            for who, vid in NASCAR_VOICES.items():          # American voices, where the default is still chosen
                if cfg.get(f"{who}_voice") == DEFAULTS[f"{who}_voice"]:
                    cfg[f"{who}_voice"] = vid
        return cfg

    def update_settings(self, changes):
        """From the Settings window. Unknown keys are ignored; key fields are only replaced when something's typed."""
        with self.lock:
            ports = [self.cfg.get(k) for k in UDP_PORTS + ("udp_share_simhub",)]
            for k, v in (changes or {}).items():
                if k not in DEFAULTS:
                    continue
                if k in SECRET_KEYS and not str(v or "").strip():
                    continue
                if isinstance(DEFAULTS[k], bool):
                    v = bool(v)
                self.cfg[k] = v.strip() if isinstance(v, str) else v
            self.cfg = clean_config(self.cfg)
            if ports != [self.cfg.get(k) for k in UDP_PORTS + ("udp_share_simhub",)]:
                self._reopen = True
            if self.save_enabled:
                save_config(self.cfg)
        if self.captions_server is not None or self.chat is not None or any(
                k in (changes or {}) for k in ("obs_captions", "obs_port", "twitch_channel", "twitch_chat",
                                               "simhub_link", "simhub_port")):
            try:
                self.sync_stream()
            except Exception as e:
                self.log(f"Streaming: {e}")
        if self.booth is not None and (changes or {}).get("elevenlabs_api_key"):
            from . import eleven
            eleven.fetch_in_background(self.cfg, log=self.log)
        if self.booth is not None and any(k in SECRET_KEYS for k in (changes or {})):
            providers.detect_in_background(self.cfg, log=self.log)

    @staticmethod
    def _openai_client(cfg):
        return providers.openai_client(providers.ai_key(cfg, "openai"))

    # -------------------------------------------------------------- what's said
    def _on_line(self, line, t):
        cfg = self.config()
        name = cfg.get(f"{line.who}_name") or line.who
        self.line_seq += 1
        self.lines.append({"seq": self.line_seq, "who": line.who, "name": name, "text": line.text, "energy": line.energy,
                           "mood": getattr(line, "mood", ""),
                           "t": time.time()})
        self.director.heard(line, t)
        self.log(f"{name.upper():>6} | {line.text}")

    # -------------------------------------------------------------- frames in
    MODE_LABEL = {"field": "Whole field", "solo": "Your car only", "rally": "Rally stage", "nascar": "NASCAR",
                  "nascar_solo": "NASCAR, your car only"}

    def _make_tracker(self, mode):
        name = lambda: self.cfg.get("driver_name") or ""
        if mode == "rally":
            return RallyTracker(log=self.log, name_fn=name, store=self.stages)
        if mode in ("solo", "nascar_solo"):
            tr = SoloTracker(log=self.log, name_fn=name)
            tr.nascar_words = mode == "nascar_solo"     # the broadcast's words and voices; no field for stages
            return tr
        if mode == "nascar":
            return NascarTracker(log=self.log, stages_fn=lambda: self.cfg.get("nascar_stages") or "")
        return RaceTracker(log=self.log)

    NASCAR_PAIR = {"field": "nascar", "nascar": "field", "solo": "nascar_solo", "nascar_solo": "solo"}

    def _convert(self, mode):
        """Whole field <-> NASCAR (and your car only <-> NASCAR your car only) on the running tracker, so switching
        mid-race keeps the race so far."""
        tr = self.tracker
        if mode == "nascar":
            NascarTracker.adopt(tr, lambda: self.cfg.get("nascar_stages") or "")
        elif mode == "field":
            tr.__class__ = RaceTracker
        else:
            tr.nascar_words = mode == "nascar_solo"
        self.mode = mode
        self.director.writer.forget()
        self.log(f"Commentary mode: {self.MODE_LABEL[mode]}")

    def nascar_on(self):
        """Is the broadcast NASCAR now (or, with no sim running, will the next race be)?"""
        if self.source or self.demo is not None:
            return self.mode in ("nascar", "nascar_solo")
        if self.nascar_race is not None:
            return self.nascar_race
        return self.cfg.get("nascar") == "on"

    def toggle_nascar(self):
        """The NASCAR button: NASCAR on or off for this race (this track), whatever Settings says. A different track
        goes back to the setting."""
        with self.lock:
            self.nascar_race = not self.nascar_on()
            self._nascar_race_track = self.tracker.track if (self.source or self.demo is not None) else None
            self._nascar_key = None
            self.log("NASCAR mode " + ("on" if self.nascar_race else "off") + " for this race")
            want = {"field": "nascar", "solo": "nascar_solo"} if self.nascar_race else \
                {"nascar": "field", "nascar_solo": "solo"}
            if self.mode in want:
                self._convert(want[self.mode])

    def _pick_mode(self, frame):
        """Whole field when the sim shares every car (NASCAR for stock cars and ovals), rally for stages, else the
        car being driven. A change has to hold for about a second (ACC's grid arrives a moment after the car)."""
        mode = "rally" if frame.game in sims.RALLY_GAMES else ("field" if frame.field else "solo")
        if mode in ("field", "solo") and self._is_nascar(frame):
            mode = "nascar" if mode == "field" else "nascar_solo"
        if mode == self.mode:
            self._mode_n = 0
            return
        if self.NASCAR_PAIR.get(self.mode) == mode and self.last_frame_t is not None:
            self._convert(mode)                       # same race, NASCAR or not: keep what's been followed so far
            self._mode_n = 0
            return
        if mode != self._mode_cand:
            self._mode_cand, self._mode_n = mode, 0
        self._mode_n += 1
        need, tr = 30, self.tracker
        if self.mode in ("field", "nascar") and mode in ("solo", "nascar_solo") and frame.track == tr.track and \
                (frame.session or "practice") == tr.session:
            if tr.finished:                          # the race is over and everyone has left: nothing new to follow
                return
            need = 300                               # the same race: the other cars are most likely back in a moment
        if self._mode_n >= need or self.last_frame_t is None:
            self.mode = mode
            self.tracker = self._make_tracker(mode)
            self.director.set_tracker(self.tracker)
            self.log(f"Commentary mode: {self.MODE_LABEL[mode]}")

    def _is_nascar(self, frame):
        """nascar.detect, worked out again only when the setting, the track or the cars change."""
        if self.nascar_race is not None:
            if self._nascar_race_track is None:
                self._nascar_race_track = frame.track         # switched before the race: it's for this one
            if frame.track == self._nascar_race_track:
                return self.nascar_race
            self.nascar_race = None                           # a new track: back to the setting
            self.log("New track: NASCAR mode follows Settings again")
        setting = self.cfg.get("nascar", "auto")
        key = (setting, frame.track, frame.car, getattr(frame, "track_type", None), len(frame.field or ()),
               frame.session)
        if key != self.__dict__.get("_nascar_key"):
            self._nascar_key, self._nascar_is = key, nascar.detect(frame, setting)
        return self._nascar_is

    def feed(self, frame, now):
        if frame is None:
            return
        with self.lock:
            self._pick_mode(frame)
        self.last_frame_t = self.director.data_t = now
        with self.lock:
            try:
                ev = self.tracker.update(frame, now)
            except Exception as e:
                self._error("Race tracker", e)
                return
            if ev:
                self.events_seen += len(ev)
                self.director.add(ev, now)
            self.director.recording = self.demo is None       # demo races aren't remembered
            try:
                self.director.driver_input(frame, now)
            except Exception as e:
                self._error("Driver mode", e)

    # -------------------------------------------------------------- streaming: OBS captions, Twitch chat
    def sync_stream(self):
        """Start or stop the OBS captions page, the SimHub link and the Twitch chat reader to match the settings."""
        from . import assist, simhub, stream
        cfg = self.config()
        try:
            hub_port = int(cfg.get("simhub_port") or simhub.PORT)
        except (TypeError, ValueError):
            hub_port = simhub.PORT
        want_hub = bool(cfg.get("simhub_link", True))
        hub = self.simhub_link
        if hub is not None and (not want_hub or hub.port != hub_port):
            hub.stop()
            self.simhub_link = hub = None
        if want_hub and hub is None:
            hub = simhub.SimHubLink(self.state, self.config, self.hotkey, port=hub_port, log=self.log)
            if hub.start():
                self.simhub_link = hub
        want = bool(cfg.get("obs_captions"))
        srv = self.captions_server
        if srv is not None and (not want or srv.port != int(cfg.get("obs_port") or 8686)):
            srv.stop()
            self.captions_server = srv = None
        if want and srv is None:
            srv = stream.CaptionServer(lambda: list(self.lines), cfg.get("obs_port") or 8686, log=self.log)
            if srv.start():
                self.captions_server = srv
        want_chat = bool(cfg.get("twitch_chat", True) and stream.clean_channel(cfg.get("twitch_channel")))
        if not want_chat and self.chat is not None:
            self.chat.stop()
            self.chat = None
        if want_chat and self.chat is None:
            self.chat = stream.TwitchChat(lambda: self.config().get("twitch_channel"),
                                          lambda: "!booth" if self.config().get("twitch_only_booth") else "",
                                          log=self.log, allow_fn=assist.Moderator(self.config, log=self.log).allow)
            self.chat.start()
        self.director.chat = self.chat

    # -------------------------------------------------------------- hotkeys
    def toggle_air(self):
        d = self.director
        d.on_air = not d.on_air
        if not d.on_air:
            self.audio.interrupt(None)
        self.log("Booth " + ("on air" if d.on_air else "off air"))

    def hotkey(self, action, now=None):
        """A key or wheel button was pressed (hotkeys.py)."""
        now = time.monotonic() if now is None else now
        if action == "skip":
            self.audio.interrupt(None)
        elif action == "mute":
            self.toggle_air()
        elif action == "mode":
            new = "stream" if self.cfg.get("drive_mode") == "driver" else "driver"
            self.update_settings({"drive_mode": new})
            self.log("Mode: " + ("Driving" if new == "driver" else "Stream"))
        elif action == "nascar":
            self.toggle_nascar()
        elif action == "me":
            with self.lock:
                self.director.talk_about_me(now)

    def tick(self, now):
        with self.lock:
            try:
                self.director.tick(now)
            except Exception as e:
                self._error("Director", e)

    def _error(self, where, e):
        msg = f"{where}: {type(e).__name__}: {e}"
        if not self.errors or self.errors[-1] != msg:
            self.errors.append(msg)
            self.log(msg)
            try:
                file_log(traceback.format_exc())
            except Exception:
                pass

    # -------------------------------------------------------------- demo
    def start_demo(self, laps=None):
        with self.lock:
            cfg = self.config()
            self.demo = DemoRace(laps=laps or 8, seed=int(time.time()) % 1000,
                                 player_name=cfg.get("driver_name") or "")
            self.mode = "nascar" if (cfg.get("nascar") == "on" if self.nascar_race is None else self.nascar_race) \
                else "field"
            self.tracker = self._make_tracker(self.mode)
            self.director.set_tracker(self.tracker)
            self.director.reset()
            self.audio.interrupt(time.monotonic())
            self.status = "Demo race"
            self.source = "Demo"

    def stop_demo(self):
        with self.lock:
            if self.demo is not None:
                self.demo = None
                self.audio.interrupt(time.monotonic())
                self.tracker.reset()
                self.director.reset()
                self.status = "Waiting for a sim..."
                self.source = None

    # -------------------------------------------------------------- live loop
    def run(self, stop):
        """Read the demo or the first sim that's running, LOOP_HZ times a second, until stop is set."""
        active = None
        lost = (None, -1e9)                     # a sim reader that failed and when: back soon, it's the same race
        RECONNECT_KEEP = 30.0                   # seconds
        next_check = 0.0
        dt = 1.0 / LOOP_HZ
        last = time.monotonic()
        self.scan_sims(setup=True)
        while not stop.is_set():
            now = time.monotonic()
            step, last = now - last, now
            try:
                if self.demo is not None:
                    if active is not None or self.readers is not None:
                        active = None
                        self._close_readers()
                    fr = self.demo.read(min(step, 0.25))
                    self.feed(fr, now)
                    if self.demo is not None and self.demo.finished and self.director.wrapped and \
                            not self.audio.speaking(now):
                        self.status = "Demo finished"
                else:
                    if self._reopen:                       # a port was changed in Settings: listen on the new one
                        self._reopen = False
                        if active is not None:
                            lost = (active.name, now)
                        active, next_check = None, 0.0
                        self._close_readers()
                    if active is None and now >= next_check:
                        next_check = now + 2.0
                        if self.readers is None:
                            self.readers = sims.available_readers(self.cfg, log=self.log)
                        up = [r for r in self.readers if self._safe(r.connected)]
                        active = next((r for r in up if not self._silent(r)), up[0] if up else None)
                        if active is None:
                            self.source = None
                            other = self._safe(sims.unsupported_sim)
                            hint = None if other else self._safe(lambda: sims.waiting_hint(self.cfg))
                            self.status = f"{other[0]} isn't supported" if other else (hint or "Waiting for a sim...")
                        if active is not None:
                            self.source = active.name
                            self.status = f"Live: {active.name}"
                            if lost[0] == active.name and now - lost[1] < RECONNECT_KEEP:
                                # a reader hiccup: the same race carries on (a new session or track still
                                # starts afresh in the tracker)
                                self.log(f"Back on {active.name}")
                            else:
                                self.log(f"Connected to {active.name}")
                                self.last_frame_t = None
                                self.tracker.reset()
                                self.director.reset()
                    if active is not None:
                        quiet = self._silent(active)
                        other = None
                        if quiet and now >= next_check:      # paused, or left in its menus for another sim?
                            next_check = now + 2.0
                            other = next((r for r in self.readers if r is not active and self._safe(r.connected)
                                          and not self._silent(r)), None)
                        if other is not None:
                            self.log(f"{active.name} is idle; {other.name} is running")
                            lost = (None, -1e9)
                            active, self.source, next_check = None, None, 0.0
                        elif not self._safe(active.connected):
                            self.log(f"{active.name} closed")
                            lost = (None, -1e9)          # the sim closed or left the session: a new race next
                            active, self.source, self.status = None, None, "Waiting for a sim..."
                        else:
                            fr = active.read()
                            if fr is not None:
                                self.status = f"Live: {fr.game}  ·  {self.MODE_LABEL[self.mode]}"
                                if fr.game == "AC" and not fr.field:
                                    self.status += "  ·  no CrewChiefEx: your car only"
                            elif quiet:
                                self.status = f"{active.name}: paused or in the menus"
                            self.feed(fr, now)
                self.tick(now)
            except Exception as e:
                self._error("Loop", e)
                if active is not None:
                    lost = (active.name, time.monotonic())
                active = None
                stop.wait(1.0)
            rem = dt - (time.monotonic() - now)
            if rem > 0:
                stop.wait(rem)
        self._close_readers()

    def scan_sims(self, setup=False):
        """Find the supported sims installed here; with setup, switch on what they need (only for those)."""
        from . import detect
        try:
            sims = detect.scan()
            self.log(detect.summary(sims))
            if setup and self.cfg.get("game_setup", True) and any(s.found for s in sims):
                from .gamesetup import setup_all
                if setup_all(log=self.log, sims=sims):
                    sims = detect.scan()                   # statuses after the changes
            self.sims = sims
        except Exception as e:
            self._error("Finding sims", e)
        return self.sims

    def _close_readers(self):
        """Let go of every sim reader (their shared memory, UDP ports and threads); found again when needed."""
        for r in self.readers or ():
            self._safe(r.close)
        self.readers = None

    def _silent(self, reader):
        return self._safe(getattr(reader, "silent", bool))

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except Exception:
            return False

    # -------------------------------------------------------------- what the window shows
    def state(self):
        with self.lock:
            return self._state()

    def _real_race_ready(self):
        """The race Historic Roster has set up for Assetto Corsa (its event name), when the file is fresh. Read at
        most every few seconds, and again only when the file changes."""
        checked, mtime, name = self._ready_race
        now = time.monotonic()
        if now - checked < 3.0:
            return name
        try:
            m = os.path.getmtime(context_path())
        except OSError:
            m = None
        if m is None:
            name = None
        elif m != mtime or name is None:
            ctx = RaceContext.read()
            name = ctx.name if ctx and ctx.name else None
        self._ready_race = (now, m, name)
        return name

    def _state(self):
        tr = self.tracker
        cfg = self.config()
        ld = tr.leader()
        lap = None
        if ld is not None and tr.session == "race":
            lap = min(ld.laps + 1, tr.race_laps) if tr.race_laps else ld.laps + 1
        standings = []
        for s in tr.standings():
            s = dict(s)
            s["call"] = self.director.writer.n(s["id"])
            standings.append(s)
        public = {k: v for k, v in cfg.items() if k in DEFAULTS and k not in SECRET_KEYS}
        public["keys"] = {k: bool(providers.ai_key(cfg, k.split("_")[0])) for k in SECRET_KEYS
                          if k.split("_")[0] in providers.AI_PROVIDERS}
        public["keys"]["elevenlabs_api_key"] = bool(str(cfg.get("elevenlabs_api_key") or "").strip())
        return {
            "app": APP_NAME, "version": APP_VERSION, "status": self.status, "source": self.source, "mode": self.mode,
            "session": tr.session, "track": tr.track, "real_race": cfg.get("_real_race") or None,
            "real_race_ready": self._real_race_ready() if cfg.get("history", True) and not self.source else None,
            "lap": lap, "laps": tr.race_laps or None,
            "time_left": tr.time_left, "flag": tr.flag, "started": tr.started, "finished": tr.finished,
            "standings": standings, "lines": list(self.lines)[-40:], "on_air": self.director.on_air,
            "speaking": self.audio.speaking(time.monotonic()),
            "ai": self.booth.label() if self.booth else "",
            "ai_convo": (lambda c: c if c and c != (self.booth.label() if self.booth else "") else "")(
                self.convo_booth.label() if self.convo_booth else ""), "ai_error": self.booth.last_error if self.booth else "",
            "ai_assist": assist_label(cfg),
            "demo": self.demo is not None, "nascar": self.nascar_on(), "settings": public, "errors": list(self.errors),
            "voice_note": getattr(self.audio, "engine_note", ""),
            "simcoach": bool(getattr(self.audio, "link", None) and self.audio.link.connected()),
            "simhub": bool(self.simhub_link is not None and self.simhub_link.connected()),
            "sims": [{"key": s.key, "name": s.name, "status": s.status, "ok": s.ok, "where": s.where}
                     for s in self.sims if s.found],
        }


def headless_run(laps=6, seed=3, cfg=None, booth=None, max_t=3600.0, log=print, events=True, convo_booth=None,
                 memory=None, recap=None):
    """A whole demo race on a simulated clock with silent audio: returns the SimCast (lines in .lines and
    .audio.spoken). Used by --test and the tests."""
    cfg = dict(DEFAULTS, **(cfg or {}))
    audio = SimAudio()
    cast = SimCast(cfg, audio=audio, log=log, booth=False, save=False)
    if booth is not None:
        cast.booth = booth
        cast.director.booth = booth
        booth.clock = lambda: clock[0]
    if convo_booth is not None:
        cast.convo_booth = cast.director.convo_booth = convo_booth
        convo_booth.clock = lambda: clock[0]
    if memory is not None:
        cast.memory = memory
        cast.director.set_memory(memory)                  # the test race counts as a real one
    if recap is not None:
        cast.director.recap = recap
    import random
    cast.director.writer.rng = random.Random(seed)        # the same race, said the same way: tests repeat exactly
    demo = DemoRace(laps=laps, seed=seed, player_name=cfg.get("driver_name", ""), events=events)
    dt = 1.0 / LOOP_HZ
    clock = [0.0]
    while clock[0] < max_t:
        t = clock[0]
        cast.feed(demo.read(dt), t)
        cast.tick(t)
        audio.tick(t)
        if demo.finished and cast.director.wrapped and not audio.speaking(t):
            break
        clock[0] += dt
    cast.director.finish_recap(demo=True)
    return cast
