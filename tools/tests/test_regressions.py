"""SimCast: faults that were found and fixed, each kept fixed. Sessions and restarts, pauses, sim events between
updates, the settings file, the voices when a service is slow or a big moment cuts in, the captions page."""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request

from _common import REPO, check, done

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="simcast-test-")
os.environ["SDL_AUDIODRIVER"] = "dummy"
sys.path.insert(0, REPO)
from simcast import app, assist, stream                 # noqa: E402
from simcast import audio as audio_mod                  # noqa: E402
from simcast import sims as sc                          # noqa: E402
from simcast.audio import BroadcastAudio, SimAudio      # noqa: E402
from simcast.race import RaceTracker                    # noqa: E402
from simcast.writer import Line                         # noqa: E402


# ---------------------------------------------------------------- sessions: each gets its own show
def field(d, moving, best=None):
    return [sc.field_entry(i, f"First{i} Driver{chr(65 + i)}", "F1", i + 1, max(0, int(x)), x % 1.0, False, None,
                           best, None, None, player=i == 3, speed=200.0 if moving else 0.0) for i, x in enumerate(d)]


def frame(d, moving, session="race", laps=4):
    f = sc.Frame("AMS2", "Spa", "F1", 0, 0.0, 0.0, 1, 0, 0, 4, 7000, 0, 0, False, False, track_len=3000.0,
                 session=session, position=4, cars=len(d), race_laps=laps if session == "race" else 0)
    f.field = field(d, moving, None if session == "race" else 60.0)
    return f


a = SimAudio()
cast = app.SimCast(dict(app.DEFAULTS), audio=a, booth=False, save=False, log=lambda m: None)
kinds, air = [], cast.director._air_event
cast.director._air_event = lambda e, now, **k: (kinds.append(e.kind), air(e, now, **k))[1]
t = 0.0


def session(dur, name):
    global t
    t0 = t
    kinds.clear()
    while t < t0 + dur:
        run = max(0.0, t - t0 - 10)
        cast.feed(frame([run / 40 * (1 - 0.01 * i) - i * 0.002 for i in range(8)], run > 0, name), t)
        cast.tick(t)
        a.tick(t)
        t += 1 / 30
    return list(kinds)


session(40, "qualifying")
for what in ("the race after qualifying", "a race that's restarted"):
    got = session(230, "race")
    check({"intro", "start", "winner"} <= set(got), f"sessions: {what} has its intro, start and winner ({got})")

# ---------------------------------------------------------------- a pause isn't an incident; no sim event is lost
tr = RaceTracker(log=lambda m: None)
ev, now, run = [], 0.0, 0.0
for k in range(30 * 60):
    now += 1 / 30
    run += 1 / 30
    ev += tr.update(frame([run / 40 - i * 0.002 for i in range(8)], True), now)
ev.clear()


def hairpin():
    """One car is crawling round a hairpin as the game is paused."""
    f = frame([run / 40 - i * 0.002 for i in range(8)], True)
    f.field[2]["speed"] = 12.0
    return f


for k in range(10):
    now += 1 / 30
    run += 1 / 30
    ev += tr.update(hairpin(), now)
now += 45.0                                             # the game was paused: nothing came in, nobody moved
for k in range(60):
    now += 1 / 30
    run += 1 / 30
    ev += tr.update(hairpin() if k < 10 else frame([run / 40 - i * 0.002 for i in range(8)], True), now)
bad = [e.kind for e in ev if e.kind in ("stopped", "slow", "incident", "spin", "retired")]
check(not bad, f"pause: a car in a slow corner isn't called stopped after one ({bad})")
heard = 0
for k in range(12):                                     # penalties in frames that fall between the tracker's updates
    now += 1 / 30
    f = frame([run / 40 - i * 0.002 for i in range(8)], True)
    f.sim_events = [{"type": "penalty", "car": k % 8, "seconds": 5}]
    heard += sum(e.kind == "penalty" for e in tr.update(f, now))
now += 0.2
heard += sum(e.kind == "penalty" for e in tr.update(frame([run / 40 - i * 0.002 for i in range(8)], True), now))
check(heard == 12, f"sim events: every one gets through, whichever frame it came in ({heard} of 12)")

from simcast.writer import _sentences                   # noqa: E402
check(_sentences("a eight-second lead. a eleventh place, a one-stopper") == "An eight-second lead. An eleventh place, a one-stopper",
      "wording: an eight, an eleven")

# ---------------------------------------------------------------- the settings file
d = tempfile.mkdtemp()
path = os.path.join(d, "config.json")
with open(path, "w", encoding="utf-8-sig") as fh:
    json.dump({"driver_name": "Sam", "openai_api_key": " sk-a\n b "}, fh)
cfg = app.load_config(path)
check(cfg["driver_name"] == "Sam" and cfg["openai_api_key"] == "sk-ab",
      "settings: a file saved by Notepad is read, and a key pasted with spaces in it works")
with open(path, "w", encoding="utf-8") as fh:
    fh.write('{"driver_name": "Sam", "openai_api_key": "sk-a",,}')
cfg = app.load_config(path)
app.save_config(cfg, path)
check(cfg["driver_name"] == "" and "sk-a" in open(path + ".bad", encoding="utf-8").read(),
      "settings: one that can't be read is kept, not written over")
cfg = app.clean_config(dict(app.DEFAULTS, f1_port="x", forza_port=9e99, window="axb", captions_pos=["a", 1],
                            speech_rate=float("inf")))
check((cfg["f1_port"], cfg["forza_port"], cfg["window"], cfg["captions_pos"], cfg["speech_rate"]) ==
      (20777, 65535, None, None, 0), "settings: nonsense in the file can't stop SimCast opening")
cast.update_settings({"driver_name": "Sam"})
check(not cast._reopen, "settings: the sims' readers are left alone ...")
cast.update_settings({"f1_port": 20999})
check(cast._reopen, "settings: ... until a port changes")

# ---------------------------------------------------------------- the voices
vcfg = dict(app.DEFAULTS, lead_voice="en-GB-RyanNeural")
spoken = []
au = BroadcastAudio(lambda: vcfg, on_line=lambda ln, at: spoken.append((ln.text, time.monotonic())), log=lambda m: None)
audio_mod.kokoro_usable = lambda: False
edge_calls = []


def fake_edge(ln, voice, c, p):
    edge_calls.append(ln.text)
    if "slow" in ln.text:
        time.sleep(3.0)
    if "offline" in ln.text:
        raise TimeoutError("no answer")
    import wave
    with wave.open(p, "wb") as w:                       # silence, in a format the player reads whatever its name
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 4800)


au._synth_edge = au._synth_google = fake_edge
au.say([Line("lead", "a slow one", 1)], 20, time.monotonic())
time.sleep(0.3)
au.interrupt()
t0 = time.monotonic()
au.say([Line("lead", "Contact!", 3)], 90, t0)
while not spoken and time.monotonic() - t0 < 5:
    time.sleep(0.02)
check(spoken and spoken[0][0] == "Contact!" and spoken[0][1] - t0 < 1.0,
      f"voices: a big moment doesn't wait for the voice of the line it cuts ({spoken and round(spoken[0][1] - t0, 2)} s)")
while au.speaking() and time.monotonic() - t0 < 5:
    time.sleep(0.02)
au._synth_google = lambda ln, voice, c, p: open(p, "wb").write(b"ID3") and None
got = au._synth(Line("lead", "offline now", 1))
n = len(edge_calls)
au._synth(Line("lead", "the next line", 1))
check(got and n == len(edge_calls) and "google" in au.engine_note,
      "voices: a service that can't be reached is left alone for a while, and a stand-in speaks")
au._rest.clear()
au._synth(Line("lead", "back again", 1))
check(au.engine_note == "", "voices: the note goes when the voice is back")
check(not [f for f in os.listdir(au._tmp) if f.count(".") > 1], "voices: no half-made files left behind")
au._synth_edge = lambda *a, **k: time.sleep(1.2) or fake_edge(*a, **k)
spoken.clear()
au.say([Line("lead", f"chat {k}", 1) for k in range(6)], 20, time.monotonic())
time.sleep(0.2)
au.interrupt()
au._synth_edge = fake_edge
t0 = time.monotonic()
au.say([Line("lead", "Into the wall!", 3)], 90, t0)
while not spoken and time.monotonic() - t0 < 5:
    time.sleep(0.02)
check(spoken and spoken[0][0] == "Into the wall!" and spoken[0][1] - t0 < 0.9,
      f"voices: nor for a whole conversation's voices still being made ({spoken and round(spoken[0][1] - t0, 2)} s)")
au.close()
check(au.pool._shutdown, "voices: closing SimCast stops the voice workers")

# ---------------------------------------------------------------- captions in OBS after SimCast restarts
lines = [{"seq": k, "who": "lead", "name": "Ben", "text": f"line {k}"} for k in (1, 2)]
srv = stream.CaptionServer(lambda: lines, 0, log=lambda m: None)
srv.start()
base = f"http://127.0.0.1:{srv.httpd.server_address[1]}/lines"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
r = json.loads(op.open(base + "?since=57&v=2", timeout=5).read())
check([x["text"] for x in r["lines"]] == ["line 2"] and r["seq"] == 2,
      "OBS captions: a page left open picks up again when SimCast has been restarted")
srv.stop()

# ---------------------------------------------------------------- Twitch off is off; settings only save what changed
class FakeChat:
    stopped = False

    def stop(self):
        self.stopped = True


chat = cast.chat = FakeChat()
cast.update_settings({"twitch_channel": "someone", "twitch_chat": False, "simhub_link": False})
check(chat.stopped and cast.chat is None and cast.director.chat is None, "Twitch: switched off, chat isn't read")
check(threading.active_count() < 40 and assist.ASSIST_CHOICES[0] == "auto", "no threads left behind")

# ---------------------------------------------------------------- files that can't be read are never written over
from simcast import app as app_mod, memory, recap       # noqa: E402
from simcast.app import DEFAULTS                         # noqa: E402
p = os.path.join(tempfile.mkdtemp(), "config.json")
app_mod.save_config(dict(DEFAULTS, lead_name="Bob", openai_api_key="k1"), p)
real_open = app_mod._open_patiently


def locked(path):
    raise PermissionError(13, "in use")


app_mod._open_patiently = locked
c = app_mod.load_config(p)
app_mod._open_patiently = real_open
app_mod.save_config(c, p)
check(c["lead_name"] == DEFAULTS["lead_name"] and app_mod.load_config(p + ".bad")["openai_api_key"] == "k1",
      "settings: a file another program had open is kept when SimCast saves its own")
p = os.path.join(tempfile.mkdtemp(), "memory.json")
with open(p, "w", encoding="utf-8") as fh:
    fh.write('{"races": [{"track": "Spa"}], "incid')
memory.Memory(p, log=lambda m: None).save()
check('"Spa"' in open(p + ".bad", encoding="utf-8").read(), "memory: a damaged file is kept")
rc = recap.Recap(tempfile.mkdtemp())
rc.start_t = 100.0
rc.events = [(700.0, "final_lap", 87, "the final lap", {})]
check(rc.chapters(600.0) == [(0.0, "Before the race"), (600.0, "Lights out"), (1200.0, recap.CHAPTER_KINDS["final_lap"])] and
      rc.chapters(0.0)[0] == (0.0, "Lights out"), f"recap: with a stream offset the chapters point at the race ({rc.chapters(600.0)})")
done()
