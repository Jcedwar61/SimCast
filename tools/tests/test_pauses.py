"""SimCast: games that go quiet. A pause isn't the end of the race, a restart is a new one, a closed game leaves
nothing to talk about; plus the driver swap in ACC, the hotkey picker, and a memory file that's in use."""
import os
import struct
import sys
import tempfile
import threading
import time

from _common import REPO, check, done

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="simcast-test-")
sys.path.insert(0, REPO)
from simcast import app, eleven, hotkeys, memory, sims as sc, solo      # noqa: E402
from simcast.acc_broadcast import ACCBroadcast                          # noqa: E402
from simcast.audio import SimAudio                                      # noqa: E402

real_monotonic = time.monotonic


class Clock:
    """The time as SimCast sees it, stepped by hand, so a 20-second pause takes no time."""
    t = 1000.0


class _Time:
    monotonic = staticmethod(lambda: Clock.t)

    def __getattr__(self, k):
        return getattr(time, k)


sc.time = app.time = _Time()


def processes(*names):
    sc._PROCS._started, sc._PROCS.state = True, (frozenset(names), {})


class Stop:
    """The app's stop flag: each wait() moves the clock on and plays the next bit of the script."""
    def __init__(self, script, show):
        self.script, self.show, self.over = script, show, False

    def is_set(self):
        return self.over

    def wait(self, _s):
        Clock.t += 1 / 30
        self.show.audio.tick(Clock.t)
        if next(self.script, "end") == "end":
            self.over = True


def live(readers, script, **cfg):
    """SimCast's own loop over these readers while the script feeds them packets. -> (events, lines)"""
    audio = SimAudio()
    cast = app.SimCast(dict(app.DEFAULTS, simhub_link=False, driver_name="Sam Carter", **cfg), audio=audio, booth=False,
                       save=False, log=lambda m: None)
    cast.scan_sims = lambda setup=False: []
    old, app.sims.available_readers = app.sims.available_readers, lambda cfg, log=print: readers
    events, add = [], cast.director.add

    def spy(ev, now):
        events.extend((now, e.kind) for e in ev)
        return add(ev, now)
    cast.director.add = spy
    t0 = Clock.t
    cast.run(Stop(script(cast), cast))
    app.sims.available_readers = old
    check(not cast.errors, f"no errors ({list(cast.errors)[:2]})")
    return [(round(t - t0, 1), k) for t, k in events], [(t - t0, ln.text) for t, ln in audio.spoken], cast


def kinds(events, *want):
    return [k for _, k in events if k in want]


# ---------------------------------------------------------------- EA WRC, DiRT Rally 2.0: silent while paused
WRC = struct.Struct(sc.WRC_FMT)


def wrc(t, d, stage=3):
    v = 0.0 if t <= 0 else 30.0
    return WRC.pack(0, t, d, 8000.0, v, 1.0, 0, 0, 4, 0, 10, 6000, 8000, v, v, v, v, 1, 2, stage)


def dr2(t, d, stage=3):
    f = [0.0] * 66
    f[0], f[1], f[2], f[7], f[61], f[33], f[37], f[63] = t + 1, t, d, 30.0 if t > 0 else 0.0, 8000.0 + stage, 3.0, 600.0, 800.0
    return struct.pack("<66f", *f)


def rally(cls, port, pkt, exe, breaks, stages=(3,)):
    """A 60-second stage, or part of one, again and again. breaks: [(from, to, seconds of silence after it)]"""
    r = cls(port)
    processes(*exe)

    def script(cast):
        for st in stages:
            for a, b, quiet in breaks:
                if a == 0:
                    for _ in range(90):
                        r._feed(pkt(0.0, 0.0, st))
                        yield
                for i in range(int((b - a) * 60 * 30) + 1):
                    p = a + i / 1800
                    r._feed(pkt(p * 60, p * 8000.0, st))
                    yield
                for _ in range(int(quiet * 30)):
                    yield
    ev, said, cast = live([r], script)
    r.close()
    return ev, said, cast


for cls, port, pkt, exe in ((sc.EAWRCReader, 53980, wrc, "wrc.exe"), (sc.DR2Reader, 53981, dr2, "dirtrally2.exe")):
    ev, said, cast = rally(cls, port, pkt, [exe], [(0, 0.4, 20), (0.4, 1.01, 1)])
    check(kinds(ev, "stage_intro", "stage_start", "split", "stage_finish") ==
          ["stage_intro", "stage_start", "split", "split", "split", "stage_finish"] and len(cast.stages.data) == 1,
          f"{cls.name}: a stage paused for 20 s carries on, and its time counts ({[k for _, k in ev]})")
ev, said, cast = rally(sc.EAWRCReader, 53980, wrc, ["wrc.exe"], [(0, 0.6, 5), (0, 1.01, 1)])
check(kinds(ev, "stage_restart", "stage_start", "stage_finish") == ["stage_start", "stage_restart", "stage_start", "stage_finish"],
      f"EA WRC: paused, then restarted ({[k for _, k in ev]})")
ev, said, cast = rally(sc.EAWRCReader, 53980, wrc, ["wrc.exe"], [(0, 1.01, 10)], stages=(3, 4))
check(kinds(ev, "stage_intro", "stage_finish") == ["stage_intro", "stage_finish"] * 2, "EA WRC: the next stage gets its own show")
ev, said, cast = rally(sc.EAWRCReader, 53980, wrc, ["steam.exe"], [(0, 0.4, 20)])
check(cast.source is None and cast.status.startswith("Waiting"), "EA WRC: the game closed: waiting for a sim")

# ---------------------------------------------------------------- AC Rally: a restart it doesn't mention
rt = solo.RallyTracker(log=lambda m: None)
got, now = [], 0.0


def ac(t, pct, laps=0, last=0.0):
    global now
    now += 0.1
    f = sc.Frame("AC Rally", "Alsace", "i20", laps, pct, 100.0, 1, 0, 0, 4, 7000, t, last, False, False, track_len=8000.0)
    got.extend(e.kind for e in rt.update(f, now))


for i in range(181):
    ac(i / 300 * 300, i / 300)
for i in range(299):
    ac(i * 0.9, i / 300)
ac(0.1, 0.997)                                                  # the clock is back a moment before the lap counts
ac(0.2, 0.0, 1, 270.0)
check(got == ["stage_intro", "stage_start", "split", "split", "stage_restart", "stage_start", "split", "split", "split",
              "stage_finish"], f"AC Rally: a restarted stage starts over, and still finishes ({got})")
check(abs(rt.store.get(rt.key)["profile"][30] - 81.0) < 2.0, "AC Rally: the splits kept are the finished run's")


# ---------------------------------------------------------------- F1
def f1_hdr(pid, uid):
    return struct.pack("<HBBBBB", 2025, 25, 1, 0, 1, pid) + struct.pack("<QfII", uid, 0.0, 0, 0) + bytes([0, 255])


NAMES = ["Sam Carter", "Lando Norris", "Max Verstappen", "Oscar Piastri"]


def f1_packets(uid, pos, v, track=11):
    ses = bytearray(400)
    ses[0:29], ses[32], ses[35], ses[36] = f1_hdr(1, uid), 5, 15, track
    struct.pack_into("<H", ses, 33, 5000)
    struct.pack_into("<H", ses, 38, 3600)
    par = bytearray(30 + 22 * 57)
    par[0:29], par[29] = f1_hdr(4, uid), 4
    laps = bytearray(29 + 22 * 57 + 2)
    laps[0:29] = f1_hdr(2, uid)
    tel = bytearray(29 + 22 * 60 + 3)
    tel[0:29] = f1_hdr(6, uid)
    order = sorted(range(4), key=lambda k: -pos[k])
    for k, n in enumerate(NAMES):
        par[30 + k * 57 + 3] = k
        par[30 + k * 57 + 7:30 + k * 57 + 7 + len(n)] = n.encode()
        o, lap = 29 + k * 57, max(0, int(pos[k] // 5000))
        struct.pack_into("<II", laps, o, 0, 1000)
        struct.pack_into("<f", laps, o + 20, pos[k] - lap * 5000)
        laps[o + 32], laps[o + 33], laps[o + 45] = order.index(k) + 1, lap + 1, 2
    for k in range(22):
        struct.pack_into("<Hfff", tel, 29 + k * 60, int(v * 3.6), 1.0, 0.0, 0.0)
        tel[29 + k * 60 + 15] = 5
    return [bytes(x) for x in (ses, par, laps, tel)]


def f1_run(plan):
    """plan: [(session id, seconds on the grid, seconds of racing, seconds of silence, start again?)]"""
    r = sc.F1Reader(53982)
    processes("f1_25.exe")

    def script(cast):
        pos = None
        for uid, grid, race, quiet, fresh in plan:
            if fresh:
                pos = [-16.0, 0.0, -8.0, -24.0]
            for i in range(int((grid + race) * 30)):
                v = 90.0 if i >= grid * 30 else 0.0
                for k in range(4):
                    pos[k] += (v - k * 0.1 if v else 0.0) / 30
                for p in f1_packets(uid, pos, v):
                    r._feed(p)
                yield
            for _ in range(int(quiet * 30)):
                yield
    out = live([r], script)
    r.close()
    return out


ev, said, cast = f1_run([(1, 3, 15, 25, True), (1, 0, 20, 0, False)])
check(kinds(ev, "intro", "start", "stopped") == ["intro", "start"], f"F1: a pause on lap one isn't a new race ({ev})")
talk = [x for t, x in said if 18 + 12 < t < 18 + 25]
check(not talk, f"F1: the booth waits while the game is paused ({talk})")
check([x for t, x in said if t < 18] and [x for t, x in said if t > 18 + 26], "F1: and talks on after it")
ev, said, cast = f1_run([(1, 3, 15, 1, True), (2, 3, 15, 0, True)])
check(kinds(ev, "intro", "start", "stopped") == ["intro", "start", "intro", "start"], f"F1: a race restarted on lap one is a new show ({ev})")


# ---------------------------------------------------------------- Forza
def forza(on=1, rt=0.0, lap_s=70.0, rolling=True):
    b, lap = bytearray(331), int(rt // lap_s)
    struct.pack_into("<iIfff", b, 0, on, 0, 8000.0, 900.0, 6000.0)
    struct.pack_into("<3f3f4f7fH6B3b", b, 232, 0, 0, 0, 50.0 if on and rolling else 0.0, 0, 0, 180, 180, 176, 176, 0, 0.5,
                     rt / lap_s * 3500.0, 0, lap_s if lap else 0.0, rt % lap_s, rt, lap, 5, 255, 0, 0, 0, 4, 0, 0, 0)
    return bytes(b)


def forza_run(plan):
    r = sc.ForzaReader(53983)
    processes("forzamotorsport.exe")

    def script(cast):
        rt = 0.0
        for on, secs in plan:
            for _ in range(int(secs * 30)):
                rt += on / 30
                r._feed(forza(on, rt, 20.0, rt > 0.1))
                yield
    out = live([r], script)
    r.close()
    return out


ev, said, cast = forza_run([(1, 30), (0, 6), (1, 25)])
check(kinds(ev, "intro", "start", "player_finish") == ["intro"], f"Forza: a pause isn't a new race ({ev})")
ev, said, cast = forza_run([(1, 41), (0, 40)])
check(kinds(ev, "intro", "player_finish") == ["intro", "player_finish"], f"Forza: the results screen after a lap is the finish ({ev})")
fz = sc.ForzaReader(53984)
rt_, now = 0.0, 0.0
for on, secs in ((1, 75), (0, 12), (1, 140)):
    for _ in range(secs * 30):
        now += 1 / 30
        rt_ += on / 30
        f = fz.parse(forza(on, rt_), now=now)
check(f.laps_done == 3 and not f.race_over and f.speed > 0, f"Forza: a long pause just after a lap: the race goes on ({f.laps_done}, {f.race_over})")
fz.close()


ev, said, cast = forza_run([(1, 15)])
check(kinds(ev, "intro", "start") == ["intro"], f"Forza: joined on the first lap, the race has started already ({ev})")

# ---------------------------------------------------------------- the formation lap, in the sims' own memory
ams, r3e = sc.AMS2Reader(), sc.R3EReader()
for state, want in ((1, True), (2, False), (3, None)):
    b = bytearray(40000)
    struct.pack_into("<iiI", b, 8, 2, 5, state)
    struct.pack_into("<ii", b, 20, 0, 1)
    b[28] = 1
    ams.m, ams.connected = sc._RawBlock(b), lambda: True
    f = ams.read()
    check(f is not None and f.session == "race" and f.formation is want, f"AMS2: race state {state}: formation {want}")
for phase, want in ((3, True), (4, True), (5, False), (-1, None)):
    b = bytearray(60000)
    struct.pack_into("<i", b, 0, 3)
    struct.pack_into("<i", b, 780, 2)
    struct.pack_into("<i", b, 796, phase)
    r3e.m, r3e.connected = sc._RawBlock(b), lambda: True
    f = r3e.read()
    check(f is not None and f.session == "race" and f.formation is want, f"RaceRoom: phase {phase}: formation {want}")


# ---------------------------------------------------------------- a paused game and another sim
class Other(sc.Reader):
    name, up = "Other sim", False

    def connected(self):
        return self.up

    def read(self):
        return None

    def close(self):
        pass


r1, r2 = sc.EAWRCReader(53985), Other()
processes("wrc.exe")
seen = []


def script(cast):
    for i in range(60):
        r1._feed(wrc(i / 30, i * 10.0))
        yield
    for i in range(300):
        r2.up = i > 150
        seen.append((cast.source, cast.status))
        yield


live([r1, r2], script)
check(seen[140] == ("EA WRC", "EA WRC: paused or in the menus") and seen[-1][0] == "Other sim",
      f"a game left in its menus makes way for the sim that's running ({seen[140]}, {seen[-1]})")
r1.close()


# ---------------------------------------------------------------- ACC: a driver swap
def s_(x):
    return struct.pack("<H", len(x)) + x.encode()


def acc_car(drv):
    lap = struct.pack("<iHHB", 1, 0, 0, 0) + bytes(4)
    bc.handle(bytes([3]) + struct.pack("<HHBBfffBHHHHfHi", 3, drv, 2, 4, 0, 0, 0, 1, 180, 1, 1, 1, .5, 3, 0) + lap * 3)
    return bc.field(sc.field_entry)[0]["name"]


bc = ACCBroadcast(tempfile.mkdtemp(), log=lambda m: None)
bc.handle(bytes([1]) + struct.pack("<iBB", 7, 1, 1) + s_(""))
bc.handle(bytes([6]) + struct.pack("<HB", 3, 1) + s_("Team") + struct.pack("<iBBHB", 88, 0, 0, 1, 2) + b"".join(
    s_(a) + s_(b) + s_("X") + struct.pack("<BH", 0, 1) for a, b in (("Ana", "Silva"), ("Ben", "Okoro"))))
check((acc_car(0), acc_car(1)) == ("Ana Silva", "Ben Okoro"), "ACC: a driver swap changes the name")


# ---------------------------------------------------------------- hotkeys, voices, memory
class Pad:
    down = {"key:Space"}

    def pressed(self):
        return set(self.down)


pad, one, two, fired = Pad(), [], [], []
hk = hotkeys.Hotkeys(lambda: {"hotkey_skip": "key:F5"}, fired.append, log=lambda m: None, source=pad)
hk.learn(one.append)
hk.learn(two.append)
hk.step()
check(one == [None] and two == [], "hotkeys: a second Set ends the first one, and the Space that pressed it isn't the key")
pad.down = {"key:F9"}
hk.step()
check(two == ["key:F9"], "hotkeys: the next press is")
hk.learn(two.append)
hk.forget()
pad.down = {"key:F5"}
hk.step()
check(fired == ["skip"], "hotkeys: with Settings closed, presses act again")


class Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return b'{"voices": [{"voice_id": "a", "name": "Bill"}, {"voice_id": "b", "name": "Bill"}]}'


eleven._req = lambda *a, **k: Resp()
v = eleven.fetch_voices({"elevenlabs_api_key": "k" * 20})
check(len({n for n, _ in v}) == 2 and {i for _, i in v} == {"eleven:a", "eleven:b"}, f"ElevenLabs: two voices of one name ({v})")

p = os.path.join(tempfile.mkdtemp(), "memory.json")
with open(p, "w", encoding="utf-8") as fh:
    fh.write('{"races": [{"track": "Spa"}]}')


def in_use(*a, **k):
    raise PermissionError(13, "in use")


copy2, memory.shutil.copy2, memory.open = memory.shutil.copy2, in_use, in_use
m = memory.Memory(p, log=lambda x: None)
del memory.open
memory.shutil.copy2 = copy2
m.save()
check(os.path.exists(p + ".bad") and '"Spa"' in open(p + ".bad", encoding="utf-8").read(), "memory: a file in use at the start isn't lost to the next save")
check(threading.active_count() < 40, "no threads left running wild")
done()
