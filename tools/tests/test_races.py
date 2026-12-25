"""SimCast: whole races from start to flag, built frame by frame, and what the booth makes of them: joining late,
formation laps, passes at the line, safety cars, laps that don't count, cars that leave and come back, the finish."""
import os
import random
import sys
import tempfile

from _common import REPO, check, done

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="simcast-test-")
sys.path.insert(0, REPO)
from simcast import app, sims as sc                     # noqa: E402
from simcast.audio import SimAudio                      # noqa: E402

NAMES = ["Ada Alpha", "Bob Bravo", "Cam Charlie", "Dan Delta", "Eve Echo", "Fay Foxtrot"]
FPS = 15


class Show:
    def __init__(self, seed=1, **cfg):
        self.audio = SimAudio()
        self.cast = app.SimCast(dict(app.DEFAULTS, **cfg), audio=self.audio, booth=False, save=False, log=lambda m: None)
        self.cast.director.writer.rng = random.Random(seed)
        self.events, self.t = [], 0.0
        add = self.cast.director.add

        def spy(ev, now):
            self.events += [(now, e.kind, [NAMES[c].split()[1] if isinstance(c, int) else c for c in e.cars], e.data) for e in ev]
            return add(ev, now)
        self.cast.director.add = spy

    def kinds(self, *kinds, since=0.0):
        return [(k, c) for t, k, c, _ in self.events if t >= since and (not kinds or k in kinds)]

    def said(self, since=0.0):
        return " | ".join(ln.text for t, ln in self.audio.spoken if t >= since)


def run(where, secs, laps=0, session="race", per_car=None, whole=None, speed=True, me=4, order=None, show=None, **cfg):
    """where(t) -> laps done by each car (None: not in the data). per_car(i, t) and whole(t) add to a car's entry
    and to the frame. The sim's order is by distance, or order(t)."""
    show = show or Show(**cfg)
    for k in range(int(secs * FPS)):
        t = k / FPS
        ds, nxt = where(t), where(t + 1 / FPS)
        ids = order(t) if order else sorted((i for i in range(len(ds)) if ds[i] is not None), key=lambda i: -ds[i])
        field = []
        for p, i in enumerate(ids):
            v = 200.0 if nxt[i] != ds[i] else 0.0
            e = dict(status=None, last=None, best=None, cls=None, in_pit=False, speed=v if speed else None)
            e.update(per_car(i, t) if per_car else {})
            field.append(sc.field_entry(i, NAMES[i], "F1", p + 1, int(max(ds[i], 0)), ds[i] % 1, player=i == me, **e))
        f = sc.Frame("AMS2", "Spa", "F1", 0, 0.0, 200.0, 1, 0, 0, 4, 7000, 0, 0, False, False, track_len=5000.0,
                     session=session, position=1, cars=len(field), race_laps=laps)
        f.field = field
        for a, v in (whole(t) if whole else {}).items():
            setattr(f, a, v)
        show.cast.feed(f, show.t)
        show.cast.tick(show.t)
        show.audio.tick(show.t)
        show.t += 1 / FPS
    check(not show.cast.errors, f"no errors in the race ({list(show.cast.errors)[:2]})")
    return show


def pack(t, lap=80.0, gap=0.02, start=5.0, n=6):
    return [-.002 - .004 * p if t < start else (t - start) / lap - .002 - gap * p for p in range(n)]


# ---------------------------------------------------------------- joining, and formation laps
s = run(lambda t: [6.4 + t / 80 - .02 * p for p in range(6)], 40, laps=20, speed=False)
check(s.events[0][3]["joined"] and not s.kinds("start") and "lights" not in s.said().lower() and "lining up" not in s.said(),
      "joining on lap 7, in a sim that doesn't give the cars' speeds: not called as the start")
s = run(lambda t: [.4 + t / 80 - .01 * p for p in range(6)], 60, laps=6, whole=lambda t: dict(formation=False))
check(s.events[0][3]["joined"] and not s.kinds("start"), "joining on the first lap: the race has started already")


def formation(t):
    if t < 10 or 100 <= t < 125:
        return [-.002 - .004 * p for p in range(6)]
    return [((t - 10) / 90.2 if t < 100 else (t - 125) / 80) - .002 - .004 * p for p in range(6)]


for name, whole in (("the sim's own phase", lambda t: dict(formation=t < 125)),
                    ("F1's events", lambda t: dict(sim_events=[
                        {"type": "safety_car", "kind": "formation", "phase": "deployed"}] if abs(t - 9) < .01 else [
                        {"type": "lights_out"}] if abs(t - 125) < .01 else None))):
    for spd in (True, False):
        s = run(lambda t: [min(d, .997) if t < 125 else d for d in formation(t)], 170, laps=8, whole=whole, speed=spd)
        starts = [t for t, k, _, _ in s.events if k == "start"]
        check(len(starts) == 1 and 124.5 < starts[0] < 126.5 and len(s.kinds("intro")) == 1 and not s.kinds("stopped"),
              f"a formation lap isn't the start ({name}, speeds {spd}: {starts}, {s.kinds('intro', 'stopped')})")


def redo(t):
    return pack(t) if t < 40 else pack(t - 40, start=12.0)


s = run(redo, 90, laps=8, speed=False)
check(len(s.kinds("intro")) == 2 and len(s.kinds("start")) == 2 and not s.kinds("stopped", "recovered"),
      f"restarted on the first lap, no speeds given: a new show ({s.kinds()})")

# ---------------------------------------------------------------- the finish
FLAG = 5 + 4 * 80


def dash(t):
    d = pack(t, gap=.004)
    if t > FLAG - 0.35:
        d[1] = d[0] + .0009                              # past in the last third of a second
    return d


s = run(dash, FLAG + 45, laps=4)
said = s.said(FLAG - 1)
check(s.kinds("winner") == [("winner", ["Bravo"])] and "pole to the flag" not in said and "victory for Bob Bravo, ahead of Alpha" in said,
      f"passed on the line: the one who crossed it first is the winner ({said[:160]})")
check(("podium", ["Alpha"]) in s.kinds("podium"), "a photo finish: second place is called too")
s = run(lambda t: pack(t, gap=.004), FLAG + 60, laps=4)
said = s.said(FLAG)
i2, i3 = said.find("second"), said.find("third")
check(0 < i2 < i3, f"second home is called before third ({said[:200]})")


def spread(t):
    d = pack(t)
    return [d[0]] + [d[0] * (1 - .035 * p) for p in range(1, 6)] if t >= 5 else d


s = run(spread, FLAG + 130, laps=4)
said = s.said(FLAG)
check(s.kinds("player_finish") and said.find("oodnight") > said.find("Echo") > 0 and
      said.rfind("the line in") < said.find("oodnight"), f"nobody signs off while the podium and the viewer are still racing ({said[-260:]})")
check([x["call"] for x in s.cast.tracker.standings()][:3] == ["Alpha", "Bravo", "Charlie"], "the result is in order")


def leavers(t):
    d = pack(t)
    if t > FLAG + 12:
        d[0] = None
    if t > FLAG + 15:
        d[1] = None
    return d


s = run(leavers, FLAG + 60, laps=4)
check([x["call"] for x in s.cast.tracker.standings()][:4] == ["Alpha", "Bravo", "Charlie", "Delta"],
      "the winner and then the second leave the server: the result stands")


# ---------------------------------------------------------------- the safety car
def bunched(t):
    lead = (t - 5) / 80 if t < 150 else 145 / 80 + (t - 150) / 200 if t < 300 else 145 / 80 + .75 + (t - 300) / 80
    if t < 5:
        return pack(t)
    return [lead - .002 - (.03 * p if t < 150 else max(.004 * p, .03 * p - (t - 150) * .001 * p)) for p in range(6)]


s = run(bunched, 420, laps=12, whole=lambda t: dict(flag="sc" if 150 < t < 300 else None))
check(not [e for e in s.events if 152 < e[0] < 300 and e[1] in ("battle", "closing", "stretch", "moment")],
      "behind the safety car nobody is fighting")
check(not s.kinds("moment"), "slow laps behind the safety car aren't time lost in a moment")
check(all(d["time"] < 90 for _, k, _, d in s.events if k == "fastest_lap"), "a safety car lap isn't a fastest lap")
under = " | ".join(ln.text for t, ln in s.audio.spoken if 165 < t < 300)
check(not any(w in under for w in ("scrap", "fight for", "make this stick", "quick laps", "easing clear")),
      f"nor does the booth say so ({under[:200]})")

# ---------------------------------------------------------------- laps that don't count, times that come late
LAPS = {0: [90, 80.0, 80.4], 1: [90, 80.2, 80.5], 2: [90, 80.4, 78.0], 3: [90, 80.6, 80.7]}      # Charlie's 78.0 is a cut


def on(i, t, late=0.0):
    x, n = t - 5 - 2 * i, 0
    done_ = []
    for lap in LAPS[i] + [90] * 9:
        if x < lap:
            break
        x -= lap
        done_.append(lap)
        n += 1
    timed = done_ if x >= late else done_[:-1]
    ok = [y for y in timed if y != 78.0]
    return n + max(0.0, min(.99, x / lap)), timed[-1] if timed else None, min(ok) if ok else None


for session in ("qualifying", "race"):
    s = run(lambda t: [on(i, t)[0] for i in range(4)], 300, laps=9 if session == "race" else 0, session=session,
            per_car=lambda i, t: dict(last=on(i, t)[1], best=on(i, t)[2]), me=3)
    ev = [d["time"] for _, k, _, d in s.events if k in ("quali_lap", "fastest_lap")]
    check(ev and min(ev) == 80.0 and s.cast.tracker.cars[2].best == 80.4,
          f"{session}: a lap the sim doesn't count is no best lap ({ev})")
s = run(lambda t: [on(i, t)[0] for i in range(4)], 200, session="qualifying", me=3,
        per_car=lambda i, t: dict(last=on(i, t, 0.9)[1], best=on(i, t, 0.9)[2]))
check([c.last for c in s.cast.tracker.cars.values()] == [80.0, 80.2, 80.4, 80.6],
      "lap times that arrive a moment after the lap belong to that lap")
s = run(lambda t: [None if i == 0 and t > 200 else on(i, t)[0] for i in range(4)], 240, session="qualifying", me=3,
        per_car=lambda i, t: dict(last=on(i, t)[1], best=on(i, t)[2]))
st = s.cast.tracker.standings()
check(st[0]["call"] == "Alpha" and st[0]["best"] == 80.0, "pole stands when its driver goes back to the garage")


# ---------------------------------------------------------------- classes, and cars that come back
s = run(lambda t: pack(t, gap=.01), 120, laps=8, per_car=lambda i, t: dict(cls="GTP" if i < 3 else "GT3"))
check(s.kinds("battle") and ("battle", ["Delta", "Charlie"]) not in s.kinds("battle"), "no battles between classes")


def back(t):
    d = pack(t)
    if 180 < t < 210:
        d[1] = None
    if t >= 210:
        d[1] -= .4
    return d


s = run(back, 300, laps=8)
check(s.kinds("retired") == [("retired", ["Bravo"])] and ("recovered", ["Bravo"]) in s.kinds("recovered") and not s.kinds("moment"),
      f"a car that was gone and is back: said so, and no 'moment' ({s.kinds('retired', 'recovered', 'moment')})")

# ---------------------------------------------------------------- the running order in a busy field


def busy(t):
    """Two cars at the back swap every half second, all race; Bravo passes Alpha for good at 100 s."""
    d = pack(t, gap=.01)
    if t > 20:
        d[5] = d[4] + (.001 if int(t * 2) % 2 else -.001)
    if t > 100:
        d[1] = d[0] + min(.004, (t - 100) * .002)
    return d


s = run(busy, 160, laps=8, me=2)
lead = [t for t, k, c, _ in s.events if k == "overtake" and c == ["Bravo", "Alpha"]]
check(len(lead) == 1 and lead[0] < 103, f"a pass for the lead is called while others swap places at the back ({lead})")


def late_move(t):
    """...and Echo is fifth at the line, having passed Delta just before it."""
    d = pack(t, gap=.01)
    if d[3] > 2.995:
        d[4] = d[3] + .002
    return d


s = run(late_move, 260, laps=3)
fin = [e["pos"] for _, k, c, e in s.events if k == "player_finish"]
check(fin == [4], f"the finishing position is the one at the line ({fin})")


def lost_leader(t):
    d = pack(t, gap=.004)
    if t > 100:
        d[0] = None
    if t > 101:
        d[2] = d[1] + .002                                   # second and third swap while the leader is missing
    return d


s = run(lost_leader, 130, laps=8)
check(not [c for k, c in s.kinds("overtake", since=99) if "Alpha" in c], f"a car that has vanished passes nobody ({s.kinds('overtake')})")
check(s.kinds("retired") == [("retired", ["Alpha"])], f"...and is out ({s.kinds('retired')})")


def leavers(t):
    """The first two leave soon after they finish; one that is only missing for a moment is still counted."""
    d = pack(t, gap=.05)
    for i in (0, 1):
        if d[i] > 3.03:
            d[i] = None
    return d


s = run(leavers, 290, laps=3)
fin = [(k, e["pos"]) for _, k, c, e in s.events if k in ("podium", "player_finish")]
check(fin == [("podium", 2), ("podium", 3), ("player_finish", 5)], f"finishing positions with cars leaving ({fin})")


def cut_laps(i, t):
    """Alpha is quickest, but no lap of Alpha's counts: the sim gives the time, and no best."""
    n = int(max(0, pack(t)[i]))
    lap = 79.0 if i == 0 else 80.0 + i / 10
    return dict(last=lap + (3 - n) if n else None, best=None if i == 0 or not n else lap + (3 - n))


s = run(pack, 230, laps=8, per_car=cut_laps)
fast = s.kinds("fastest_lap")
check(fast and ("fastest_lap", ["Alpha"]) not in fast, f"no fastest lap from laps that don't count ({fast})")


def all_gone(t):
    return pack(t, gap=.02) if t < 5 + 80 * 3.13 else [None] * 6


s = run(all_gone, 330, laps=3)
check(s.cast.mode == "field" and len(s.kinds("intro")) == 1 and s.cast.director.wrapped,
      f"everyone leaves after the race: signed off, not a new show ({s.cast.mode}, {len(s.kinds('intro'))} intros)")
s = run(lambda t: pack(t) if not 60 < t < 65 else [None] * 6, 90, laps=8)
check(s.cast.mode == "field" and len(s.kinds("intro")) == 1, "the other cars missing for five seconds: the same race goes on")

# ---------------------------------------------------------------- only your car
c = Show()
for k in range(200 * FPS):
    t = k / FPS
    d = max(0.0, (t - 5) / 80)
    f = sc.Frame("AC EVO", "Spa", "Ferrari 296 GT3", int(d), d % 1, 200.0, 1, 0, 0, 4, 7000, 0, 0, False, False,
                 track_len=5000.0, session="qualifying", position=9, cars=12)
    c.cast.feed(f, t)
    c.cast.tick(t)
    c.audio.tick(t)
check(c.kinds("personal_best") and "ole for" not in c.said() and "quickest" not in c.said(),
      "ninth in qualifying, only your car in the data: no pole")
done()
