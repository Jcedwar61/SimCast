"""The race as a TV timing system sees it: every car on the grid, the gaps between them measured at timing loops
around the lap, and the moments a commentator would talk about (overtakes, battles, pit stops, fastest laps,
cars in trouble, the start and the finish).

Input is a sims.Frame with Frame.field (one dict per car, see sims.field_entry). Output is a list of
Events per update. Nothing here talks or plays sound, so it can be tested on its own with a simulated clock.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

from .history import RaceContext
from .lanes import ALONGSIDE_LAT, ALONGSIDE_LONG, LaneMap, lane_word

N_LOOPS = 40                 # timing loops per lap; gaps are measured where both cars crossed the same loop
UPDATE_EVERY = 0.1           # seconds between updates (the sims send 60 a second; 10 is plenty for timing)
ORDER_SETTLE = 0.8           # a new running order must hold this long before it counts (no flicker at the line)
BATTLE_GAP = 1.0             # within a second: a battle ...
BATTLE_HOLD = 12.0           # ... once it has lasted this long
BATTLE_END_GAP = 1.8
STOPPED_KMH = 25.0
STOPPED_HOLD = 2.5
MOMENT_LOSS = 3.0            # seconds lost over a few loops compared to the lap before: a spin or a trip off
LAPS_KEPT = 200              # lap times kept per car (only the last few are ever read)
MISSING_HOLD = 8.0           # a car gone from the field this long during a race has retired (or left)
CAUTION_FLAGS = {"fcy", "sc", "vsc"}
RESTART_HOLD = 1.0           # a field back on no laps for this long: the race was restarted
PAUSE_GAP = 1.0              # no frames for longer than this: a pause, unless the cars moved on meanwhile


@dataclass
class Event:
    kind: str
    t: float
    priority: int
    cars: tuple = ()
    data: dict = field(default_factory=dict)
    ttl: float = 12.0
    key: str = ""

    def age(self, now):
        return now - self.t

    def fresh(self, now):
        return now - self.t <= self.ttl


_SUFFIX = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}


def call_name(name: str) -> str:
    """How a commentator says a driver's name: the surname ('Max Verstappen' -> 'Verstappen'). Names that are
    already short or are just a number ('Car 7') stay whole; iRacing's trailing digits ('Sam Driver2') go."""
    n = re.sub(r"\s+", " ", (name or "").replace("_", " ")).strip()
    if not n.lower().startswith("the "):                     # 'the Ferrari 296 GT3' is a car: its number stays
        n = re.sub(r"(?<=[A-Za-z])\d+$", "", n)
    parts = n.split(" ")
    if len(parts) < 2 or parts[-1].isdigit() or parts[0].lower() in ("car", "ai", "driver", "#", "the", "our"):
        return n or name
    last = parts[-1]
    if last.lower() in _SUFFIX and len(parts) > 2:
        last = parts[-2]
    return last


class Car:
    def __init__(self, cid, e, now):
        self.id = cid
        self.name = e["name"]
        self.call = call_name(e["name"])
        self.car, self.cls = e.get("car") or "", e.get("cls") or ""
        self.player = bool(e.get("player"))
        self.position = self.sim_pos = e.get("position") or 0
        self.grid = None
        self.stop_pos = None                             # where it was when it stopped on track
        self.laps = e.get("laps") or 0
        self.pct = e.get("pct") or 0.0
        self.peak_laps = self.laps                       # the most it has done (back to 0 means a restart)
        self.dist: Optional[float] = None
        self._dist_t = now
        self._mismatch_since = None
        self.g = None                                    # last timing loop crossed (laps * N_LOOPS + loop)
        self.cross: dict[int, float] = {}
        self.in_pit = bool(e.get("in_pit"))
        self.status = e.get("status")
        self.last = None
        self.best = None
        self.pb = None                                   # its best lap by our own reckoning, before the one just done
        self.lap_due = None                              # a lap just finished whose time the sim hasn't given yet
        self.sim_best = None
        self.fast_due = None                             # a quick lap the sim's best doesn't confirm (yet)
        self.sim_last = None                             # the last lap time as the sim gives it
        self.final_pos = None                            # where it finished
        self.laps_timed: list[float] = []
        self.lap_start = None
        self.pit_lap = False                             # this lap went through the pit lane
        self.pits = 0
        self.pit_in_t = self.pit_in_pos = None
        self.pit_out_t = None
        self.pit_out_pending = None
        self.speed: Optional[float] = None
        self.slow_since = None
        self.stopped = False
        self.moment_lap = -1
        self.trouble_t = None                            # last stop, spin or recovery: passes on it don't count
        self.seen = now
        self.gone = False
        self.finished = False
        self.interval: Optional[float] = None            # to the car ahead on the road order
        self.gap: Optional[float] = None                 # to the leader
        self.laps_down = 0
        self.mentioned = -1e9
        self.number = e.get("number")                    # from the sims that say (iRacing, rF2/LMU)
        self.team = e.get("team")
        self.incidents = e.get("incidents")
        self.tyre = e.get("tyre")
        self.penalties = e.get("penalties")
        self.tyre_in = None                              # the compound it came into the pits on
        self.xyz = None                                  # where it is in the world (Assetto Corsa with CrewChiefEx)
        self.lat = None                                  # metres from the track's average line, + towards the outside

    def __repr__(self):
        return f"<Car {self.call} P{self.position}>"


class RaceTracker:
    """Feed it frames with update(frame, now); it returns the new Events. Read the state through cars,
    order (ids, leader first), standings(), battles and the session attributes."""

    def __init__(self, log=print, history_loader=None):
        self.log = log
        # The real race behind this one (Historic Roster), see history.py: called as
        # loader(game, track, log, folder=..., layout=...) -> RaceContext or None.
        self.history_loader = history_loader or RaceContext.load
        self.on_new_session = None                       # called with now just before update() starts a new session
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self, session=None, track=None):
        self.session, self.track = session, track
        self.game = self.player_car = None
        self.cars: dict = {}
        self.cond: dict = {}                             # weather, temperatures, the viewer's fuel and tyres
        self.order: list = []
        self._swapped = {}                              # (ahead, behind) in our order, since when it's the other way
        self.track_len = 4000.0
        self.race_laps = 0
        self.time_left = None
        self.flag = None
        self.started = False
        self.on_grid = False
        self.start_t = None
        self._start_review_due = None
        self.finished = False
        self.winner = None
        self.fastest = None                              # (time, car id, lap)
        self.battles: dict = {}                          # (ahead id, behind id) -> battle dict
        self._pair_hist: dict = {}                       # (ahead id, behind id) -> [(laps of behind, interval)]
        self._closing_told: dict = {}
        self._stretch_told = -99
        self.leader_laps = 0
        self._time_marks = set()
        self._last_lap_at = None                         # a timed race: the leader's laps when the clock ran out
        self._laps_at_win = {}
        self._intro_done = False
        self._last_update = -1e9
        self._sim_keys = {}
        self._neutral_t = -2e9                           # when the race was last under a safety car or full yellow
        self._held = False                               # a formation lap: the cars move, but it isn't the race
        self._sim_formation = False                      # the sim's own events say so (F1)
        self._sim_waiting: list = []                     # the sim's own events from the frames between two updates
        self._zero_since = None                          # the field has looked like a fresh grid since then
        self._first_seen = None
        self._incident = None
        self.lanes = LaneMap()                           # the groove, learned from where the cars drive
        self.alongside: list = []                        # groups of cars side by side right now, low to high
        self._sbs: dict = {}                             # frozenset of car ids -> {"since", "told"}
        self._sbs_last = -1e9
        self.history: Optional[RaceContext] = None      # the real race (Historic Roster), looked up once per session
        self._history_checked = False

    def update(self, f, now) -> list:
        """One frame in, new events out. Frames without a field (sims or sessions SimCoach can't see the whole
        grid in) give no events."""
        if not f or not f.field:
            return []
        session = f.session or "practice"
        if self.session is not None and (session != self.session or f.track != self.track or f.restart or
                                         self._restarted(f, session, now)):
            self.log(f"New session: {session} at {f.track}")
            if self.on_new_session is not None:
                self.on_new_session(now)
            self.reset(session, f.track)
        self.session, self.track, self.game = session, f.track, f.game
        if not self._history_checked:
            self._history_checked = True
            try:
                self.history = self.history_loader(self.game, self.track, self.log,
                                                   folder=getattr(f, "track_folder", "") or "",
                                                   layout=getattr(f, "track_layout", "") or "")
            except Exception as e:                       # a bad file must never stop the commentary
                self.log(f"Historic Roster race context: {e}")
                self.history = None
        if f.sim_events:                                 # each is reported once: keep them for the next update
            self._sim_waiting = (self._sim_waiting + list(f.sim_events))[-60:]
        if now - self._last_update < UPDATE_EVERY:
            return []
        dt = now - self._last_update if self._last_update > 0 else UPDATE_EVERY
        self._last_update = now
        self._blind = dt > PAUSE_GAP                         # frames missing: a line crossed meanwhile can't be timed
        if dt > PAUSE_GAP and self._paused(f):
            self._skip_time(dt - UPDATE_EVERY)
        if self._first_seen is None:
            self._first_seen = now
        self.track_len = f.track_len or self.track_len
        self.race_laps = f.race_laps or 0
        self._conditions(f)
        prev_tl, self.time_left = self.time_left, f.time_left
        ev: list = []
        self._ingest(f.field, now, dt, ev)
        waiting, self._sim_waiting = self._sim_waiting, []
        self._sim_events(waiting, now, ev)
        if self.session == "race":
            self._race(f, now, prev_tl, ev)
        else:
            self._timed_session(now, ev)
        return ev

    def _restarted(self, f, session, now):
        """'Restart race' on the same track, in the sims that don't say so: the whole field is back on no laps, or
        (on the first lap) standing still again, and stays that way for a moment."""
        fresh = session == "race" and self.session == "race" and all(not e["laps"] for e in f.field)
        if fresh:
            raced = [c for c in self.cars.values() if c.peak_laps and not c.gone]
            here = {e["id"] for e in f.field}
            fresh = bool(raced) and sum(c.id in here for c in raced) * 2 >= len(raced)
            if not raced and self.start_t is not None and now - self.start_t > 8.0 and len(f.field) >= 3 and \
                    f.flag not in CAUTION_FLAGS:
                fresh = all(v is not None and v < 5 for v in (
                    e["speed"] if e["speed"] is not None else getattr(self.cars.get(e["id"]), "speed", None)
                    for e in f.field))
        if not fresh:
            self._zero_since = None
            return False
        if self._zero_since is None:
            self._zero_since = now
        return now - self._zero_since >= RESTART_HOLD

    def _paused(self, f):
        """No frames for a while: was the race paused (the cars are where they were), or did it go on unseen?"""
        ratio = []
        gap = self._last_update - max((c._dist_t for c in self.cars.values()), default=self._last_update)
        for e in f.field:
            c = self.cars.get(e["id"])
            if c is None or c.dist is None or not c.speed or c.speed < 20 or gap <= 0:
                continue
            ran = abs(e["laps"] + e["pct"] - c.dist) * self.track_len
            ratio.append(ran / (c.speed / 3.6 * gap))
        return bool(ratio) and statistics.median(ratio) < 0.5

    def _skip_time(self, gap):
        """The race stood still for gap seconds: everything timed so far moves on by that much, so no lap, stop,
        fight or timing loop has the pause in it."""
        for c in self.cars.values():
            c.cross = {k: t + gap for k, t in c.cross.items()}
            for k in ("_dist_t", "_mismatch_since", "lap_start", "pit_in_t", "pit_out_t", "pit_out_pending",
                      "slow_since", "trouble_t", "seen"):
                t = getattr(c, k)
                if t is not None:
                    setattr(c, k, t + gap)
        for b in self.battles.values():
            b["since"] += gap
            b["last_close"] += gap
        for k in ("start_t", "_start_review_due"):
            if getattr(self, k) is not None:
                setattr(self, k, getattr(self, k) + gap)
        self._swapped = {k: t + gap for k, t in self._swapped.items()}
        self._neutral_t += gap

    # ------------------------------------------------------------------ cars and timing loops
    def _ingest(self, entries, now, dt, ev):
        seen = set()
        for e in entries:
            cid = e["id"]
            seen.add(cid)
            c = self.cars.get(cid)
            if c is None or (c.name != e["name"] and not self._same_car(c, e)):
                c = self.cars[cid] = Car(cid, e, now)
            elif c.name != e["name"]:
                c.name, c.call = e["name"], call_name(e["name"])     # a driver swap: same car, new driver
            if c.gone:                                       # it's back: what it missed isn't time lost on track
                c.gone, c.g, c.lap_start, c.lap_due = False, None, None, None
                c.cross.clear()
                c.moment_lap = c.laps
                if self.session == "race" and self.started and not self.finished:
                    ev.append(Event("recovered", now, 45, (cid,), {"pos": c.position}, ttl=15,
                                    key=f"rec{cid}.back.{int(now)}"))
            c.seen = now
            c.player = bool(e.get("player"))
            if c.player:
                self.player_car = cid
            c.sim_pos = e.get("position") or 0
            # a sim that doesn't say (yet): where the car is in our own order. With one car that would be the lead.
            c.position = c.sim_pos or (0 if getattr(self, "solo", False) else self.pos_of(cid))
            c.status = e.get("status")
            self._extras(c, e, now, ev)
            self._move(c, e, now, dt)
            self._pit(c, bool(e.get("in_pit")), now, ev)
            self._lap(c, e, now, ev)
        self._lanes(now, ev)
        for c in self.cars.values():
            if c.id not in seen and not c.gone and now - c.seen > MISSING_HOLD:
                c.gone = True
                if self.session == "race" and self.started and not c.finished and not self.finished:
                    ev.append(Event("retired", now, 75 if c.position <= 3 or c.player else 55, (c.id,),
                                    {"why": "gone", "pos": c.position}, ttl=30, key=f"ret{c.id}"))

    @staticmethod
    def _same_car(c, e):
        """A new name on a car id we know: a driver swap in a team or endurance race (the same car, where it was), or
        another car taking over the slot (a new one)."""
        if e.get("car") and c.car and e.get("car") != c.car:
            return False
        if c.dist is None:
            return True
        raw = (e.get("laps") or 0) + (e.get("pct") or 0.0)
        return min(abs(raw - c.dist), abs(raw - 1 - c.dist), abs(raw + 1 - c.dist)) < 0.5

    def _move(self, c, e, now, dt):
        raw = (e.get("laps") or 0) + (e.get("pct") or 0.0)
        c.laps, c.pct = e.get("laps") or 0, e.get("pct") or 0.0
        c.peak_laps = max(c.peak_laps, c.laps)
        prev = c.dist
        if prev is None:
            dist = raw
        else:
            # The lap counter and the lap fraction don't always change in the same frame at the line: take the
            # reading nearest to where the car was, and only accept a different lap count once it has held.
            dist = min((raw - 1, raw, raw + 1), key=lambda x: abs(x - prev))
            if abs(dist - prev) > 0.3:
                dist = raw                                  # a reset, a teleport to the pits, a new session
            if dist != raw:
                if c._mismatch_since is None:
                    c._mismatch_since = now
                elif now - c._mismatch_since > 1.0:
                    dist = raw
            else:
                c._mismatch_since = None
        if prev is not None and abs(dist - prev) > 0.3:
            c.cross.clear()                                 # no loop times across a jump: they'd all be one instant
            c.g = None
        sim_speed = e.get("speed")
        if sim_speed is not None:
            c.speed = sim_speed
        elif prev is not None and dt > 0:
            v = max(0.0, (dist - prev)) * self.track_len / dt * 3.6
            c.speed = v if c.speed is None else c.speed * 0.6 + v * 0.4
        g = int(dist * N_LOOPS)
        if c.g is not None and prev is not None and g > c.g and g - c.g <= N_LOOPS and dist > prev:
            t0 = c._dist_t
            for i in range(c.g + 1, g + 1):
                frac = (i / N_LOOPS - prev) / (dist - prev)
                c.cross[i] = t0 + (now - t0) * min(1.0, max(0.0, frac))
            if len(c.cross) > 4 * N_LOOPS:
                for k in [k for k in c.cross if k < g - 3 * N_LOOPS]:
                    del c.cross[k]
        c.g = g
        c.dist, c._dist_t = dist, now

    # ------------------------------------------------------------------ what the sims add
    def _conditions(self, f):
        """Weather, temperatures and the viewer's fuel and tyres, from the sims that report them."""
        cond = self.__dict__.setdefault("cond", {})
        for k in ("air_temp", "track_temp", "sky", "rain", "precip", "rain_in_10", "rain_in_30", "tyre", "incidents"):
            v = getattr(f, k, None)
            if v is not None:
                cond[k] = v
        fuel = getattr(f, "fuel", None)
        if fuel and fuel > 0:
            lap = getattr(f, "laps_done", None)
            prev = cond.get("_fuel_lap")
            if prev is None or lap is None or lap < prev[0]:
                cond["_fuel_lap"] = (lap, fuel)
            elif lap > prev[0]:
                used = (prev[1] - fuel) / (lap - prev[0])
                if 0.05 < used < 50:                         # not a refuel, not a reset
                    old = cond.get("fuel_per_lap")
                    cond["fuel_per_lap"] = used if old is None else old * 0.6 + used * 0.4
                cond["_fuel_lap"] = (lap, fuel)
            cond["fuel"] = fuel
            if cond.get("fuel_per_lap"):
                cond["fuel_laps"] = fuel / cond["fuel_per_lap"]

    def _extras(self, c, e, now, ev):
        """Numbers, teams, tyres, incident points and penalties. A jump in incident points or a new penalty is
        news."""
        for k in ("number", "team", "tyre"):
            if e.get(k):
                setattr(c, k, e[k])
        c.xyz = e.get("xyz")
        racing = self.session == "race" and self.started and not self.finished
        inc = e.get("incidents")
        if inc is not None:
            if racing and c.incidents is not None and inc - c.incidents >= 4:
                ev.append(Event("incident", now, 60 if c.player else 45, (c.id,),
                                {"points": inc - c.incidents, "total": inc}, ttl=12, key=f"inc{c.id}.{inc}"))
            c.incidents = inc
        pen = e.get("penalties")
        if pen is not None:
            if racing and c.penalties is not None and pen > c.penalties:
                ev.append(Event("penalty", now, 70 if c.player else 55, (c.id,), {"total": pen}, ttl=15,
                                key=f"pen{c.id}.{pen}"))
            c.penalties = pen

    # ------------------------------------------------------------------ lanes (sims that share world positions)
    def _lanes(self, now, ev):
        """Learn the groove, put every car in its lane, and call cars that stay side by side or three-wide."""
        moving = []
        for c in self.cars.values():
            if c.xyz is None or c.gone or c.in_pit or (c.speed or 0) < 60:
                c.lat = None
                continue
            x, _, z = c.xyz
            self.lanes.feed(c.pct, x, z)
            lat = self.lanes.lateral(c.pct, x, z)
            c.lat = None if lat is None else (lat if c.lat is None else c.lat * 0.5 + lat * 0.5)
            if c.lat is not None and c.dist is not None and not c.finished and not c.stopped:
                moving.append(c)
        self.alongside = []
        racing = self.session == "race" and self.started and not self.finished and self.flag not in CAUTION_FLAGS
        if not moving:
            return
        moving.sort(key=lambda c: -c.dist)
        groups, i = [], 0
        while i < len(moving):
            grp = [moving[i]]
            j = i + 1
            while j < len(moving) and (moving[i].dist - moving[j].dist) * self.track_len < ALONGSIDE_LONG:
                grp.append(moving[j])
                j += 1
            if len(grp) >= 2:
                grp.sort(key=lambda c: c.lat)
                grp = grp[:3]
                if all(b.lat - a.lat >= ALONGSIDE_LAT for a, b in zip(grp, grp[1:])):
                    groups.append(grp)
            i = j if len(grp) >= 2 else i + 1
        self.alongside = groups
        live = set()
        for grp in groups:
            key = frozenset(c.id for c in grp)
            live.add(key)
            st = self._sbs.setdefault(key, {"since": None, "told": -1e9})
            if st["since"] is None:
                st["since"] = now                        # alongside from now: it has to hold a second
            if not racing or (self.start_t is not None and now - self.start_t < 12.0):
                continue
            if now - st["since"] < 1.0 or now - st["told"] < 30.0 or now - self._sbs_last < 8.0:
                continue
            pos = min(self.pos_of(c.id) or 99 for c in grp)
            mine = any(c.player for c in grp)
            prio = 86 if pos == 1 else 80 if mine else 70 if pos <= 3 else 55 if pos <= 10 else 35
            if len(grp) == 3:
                prio += 8
            st["told"] = self._sbs_last = now
            ev.append(Event("side_by_side", now, prio, tuple(c.id for c in grp), {"pos": pos, "wide": len(grp)},
                            ttl=6, key=f"sbs{'.'.join(str(c.id) for c in grp)}@{int(now)}"))
        for key in [k for k in self._sbs if k not in live]:
            if now - self._sbs[key]["told"] > 30.0:
                del self._sbs[key]
            else:
                self._sbs[key]["since"] = None           # broke apart: called again only after the cool-down

    def _pit(self, c, in_pit, now, ev):
        racing = self.session == "race" and self.started
        if in_pit and not c.in_pit:
            c.in_pit = True
            c.pit_lap = True
            c.pit_out_pending = None                          # straight back in: that stop isn't over
            c.pit_in_t, c.pit_in_pos = now, c.position
            c.tyre_in = c.tyre
            if racing and not c.finished:
                c.pits += 1
                prio = 85 if c.player else 72 if c.position == 1 else 55 if c.position <= 5 else 38
                ev.append(Event("pit_in", now, prio, (c.id,), {"pos": c.position, "stop": c.pits}, ttl=12,
                                key=f"pin{c.id}.{c.pits}"))
        elif not in_pit and c.in_pit:
            c.in_pit = False
            c.pit_out_t = now
            if racing and c.pit_in_t is not None and c.pits and not c.finished:
                c.pit_out_pending = now + 3.0             # let the running order settle before saying where he is
        if c.pit_out_pending and now >= c.pit_out_pending:
            c.pit_out_pending = None
            took = (c.pit_out_t - c.pit_in_t) if c.pit_in_t else None
            prio = 80 if c.player else 62 if (c.position or 99) <= 3 or (c.pit_in_pos or 99) <= 3 else 40
            ev.append(Event("pit_out", now, prio, (c.id,), {"pos": c.position, "was": c.pit_in_pos,
                                                            "lane_time": took, "tyre": c.tyre,
                                                            "tyre_was": c.tyre_in}, ttl=14,
                            key=f"pout{c.id}.{c.pits}"))

    def _lap(self, c, e, now, ev):
        laps = e.get("laps") or 0
        prev_laps = getattr(c, "_laps_seen", None)
        c._laps_seen = laps
        c.laps_before = prev_laps
        sim_best, sim_last = e.get("best"), e.get("last")
        was_last, c.sim_last, c.sim_best = c.sim_last, sim_last, sim_best
        if sim_best is not None:
            c.best = sim_best                                # the sim knows which laps counted
        if prev_laps is None:
            c.lap_start = None
            c.pb = sim_best
            return
        if laps > prev_laps:
            pit_lap, c.pit_lap = c.pit_lap or c.in_pit, c.in_pit
            took = (now - c.lap_start) if c.lap_start is not None else None
            neutral = self.flag in CAUTION_FLAGS or self._neutral_t > (c.lap_start or -1e9)
            c.lap_start = now
            if self._blind:
                took = c.lap_start = None
            c.fast_due = None
            c.lap_due = (laps, took, pit_lap, neutral, now + 1.5)
            if sim_last is None or sim_last != was_last:
                self._lap_done(c, took if sim_last is None else sim_last, sim_best, now, ev)
        elif c.lap_due is not None:                          # some sims give the time a moment after the lap
            took = c.lap_due[1]
            if sim_last is not None and sim_last != was_last:
                self._lap_done(c, sim_last, sim_best, now, ev)
            elif now >= c.lap_due[4]:                        # the same time twice running, or never given
                same = took is None or (sim_last is not None and abs(sim_last - took) < 0.3)
                self._lap_done(c, sim_last if same else took, sim_best, now, ev)
        if c.fast_due is not None:
            lap_time, n, improved, until = c.fast_due
            if sim_best is not None and sim_best <= lap_time + 0.002:
                c.fast_due = None
                c.last = lap_time
                c.laps_timed.append(lap_time)
                del c.laps_timed[:-LAPS_KEPT]
                self._quick_lap(c, lap_time, n, improved, now, ev)
            elif now >= until:                               # a cut or a deleted lap: it doesn't count
                c.fast_due = None

    def _lap_done(self, c, lap_time, sim_best, now, ev):
        """A lap finished and its time known: into the pace, and maybe a fastest lap."""
        (laps, _, pit_lap, neutral, _), c.lap_due = c.lap_due, None
        if lap_time is None or not 15.0 < lap_time < 3600.0:
            return
        first_racing_lap = self.session == "race" and laps <= 1
        improved = c.pb is None or lap_time < c.pb - 1e-3
        unsure = lap_time < sim_best - 0.002 if sim_best is not None else self._bests_given()
        if not unsure:
            c.last = lap_time
            if not pit_lap and not first_racing_lap and not neutral:
                c.laps_timed.append(lap_time)
                del c.laps_timed[:-LAPS_KEPT]
        if improved and not unsure:
            c.pb = lap_time
        if sim_best is None and not unsure:
            c.best = lap_time if c.best is None else min(c.best, lap_time)
        if self.session != "race" or pit_lap or first_racing_lap or neutral:
            return
        if unsure:
            c.fast_due = (lap_time, laps, improved, now + 1.5)
        else:
            self._quick_lap(c, lap_time, laps, improved, now, ev)

    def _bests_given(self):
        """The sim gives everyone's best lap, so a car without one hasn't done a lap that counts."""
        ran = [c for c in self.cars.values() if c.laps and not c.gone]
        return sum(c.sim_best is not None for c in ran) * 2 >= len(ran) > 2

    def _quick_lap(self, c, lap_time, laps, improved, now, ev):
        if improved:
            c.pb = lap_time if c.pb is None else min(c.pb, lap_time)
        if self.fastest is None or lap_time < self.fastest[0] - 1e-3:
            prev = self.fastest
            self.fastest = (lap_time, c.id, laps)
            prio = 80 if c.player else 60 if c.position <= 5 else 48
            ev.append(Event("fastest_lap", now, prio, (c.id,), {"time": lap_time, "lap": laps,
                                                                 "prev": prev[0] if prev else None,
                                                                 "prev_car": prev[1] if prev else None},
                            ttl=25, key=f"fl{c.id}.{laps}"))
        elif c.player and improved and len(c.laps_timed) >= 2:
            ev.append(Event("personal_best", now, 52, (c.id,), {"time": lap_time}, ttl=20, key=f"pb{laps}"))

    # ------------------------------------------------------------------ order, gaps
    def _sort(self):
        if self.session == "race":
            cars = [c for c in self.cars.values() if not c.gone and c.seen >= self._last_update]
            if cars and all(c.sim_pos > 0 for c in cars):
                out = [c.id for c in sorted(cars, key=lambda c: c.sim_pos)]
            else:
                out = [c.id for c in sorted(cars, key=lambda c: -(c.dist or 0.0))]
            # The sim moves everyone up when a car leaves. One that has finished keeps its place, and so does one
            # that's only missing from the data (not called gone yet).
            away = []
            for i, cid in enumerate(self.order):
                c = self.cars.get(cid)
                if c is not None and c.seen < self._last_update and \
                        (c.final_pos or not (c.gone or c.status in ("dnf", "dsq"))):
                    away.append(((c.final_pos or i + 1) - 1, i, cid))
            for i, _, cid in sorted(away):
                out.insert(i, cid)
            return out
        cars = [c for c in self.cars.values() if not c.gone or c.best is not None]    # a time stands when its car leaves
        return [c.id for c in sorted(cars, key=lambda c: (c.best is None, c.best or 0.0, c.sim_pos or 999))]

    def _gaps(self):
        order = [self.cars[i] for i in self.order if i in self.cars]
        if not order:
            return
        lead = order[0]
        lead.interval = lead.gap = None
        lead.laps_down = 0
        for a, b in zip(order, order[1:]):
            b.interval = self._time_between(a, b)
            b.gap = self._time_between(lead, b)
            b.laps_down = int((lead.dist or 0) - (b.dist or 0)) if b.gap is None else 0

    @staticmethod
    def _time_between(a, b):
        """Seconds a is ahead of b, measured at the last timing loop b crossed (None if a is a lap or more ahead
        or there's no common loop yet)."""
        if b.g is None or a.dist is None or b.dist is None or a.dist - b.dist >= 1.0:
            return None
        tb, ta = b.cross.get(b.g), a.cross.get(b.g)
        if tb is None or ta is None:
            return None
        return max(0.0, tb - ta)

    # ------------------------------------------------------------------ race logic
    def _race(self, f, now, prev_tl, ev):
        cars = [c for c in self.cars.values() if not c.gone]
        speeds = [c.speed for c in cars if c.speed is not None and not c.in_pit]
        med = statistics.median(speeds) if speeds else 0.0
        leader = self.cars.get(self.order[0]) if self.order else None
        most = max((c.laps for c in cars), default=0)
        # The formation lap, in the sims that say so. (Two laps in, it isn't one whatever the sim says.)
        forming = getattr(f, "formation", None)
        was_held, self._held = self._held, (forming is True and most < 2) or (self._sim_formation and most < 1)
        if not self._intro_done:
            self._intro_done = True
            joined = most > 0 and (not speeds or med > 40)
            if forming is False and most == 0:                   # racing already, on the first lap
                joined = med > 40 or (not speeds and any(0.03 < c.pct < 0.9 for c in cars))
            joined = joined and not self._held
            self.started = self.started or joined               # the sim may have said lights out this frame
            self.order = self._sort()
            self._gaps()
            ev.append(Event("intro", now, 70, (), {"joined": joined, "cars": len(cars)}, ttl=90, key="intro"))
            if not joined and med < 5:
                self.on_grid = True
        if not self.started:
            if was_held and not self._held:
                self._start(now, ev, standing=med < 30)
            elif med < 5:
                if not self.on_grid:
                    self.on_grid = True
            elif self._held:
                pass
            elif (self.on_grid and med > 30) or (not self.on_grid and leader and leader.dist and leader.dist >= 1.0):
                self._start(now, ev, standing=self.on_grid)
            for c in cars:
                c.grid = c.position or c.grid
        self._order(now, ev)
        self._gaps()
        if not self.started:
            return
        if self._start_review_due and now >= self._start_review_due:
            self._start_review_due = None
            self._start_review(now, ev)
        self._flags(f, now, ev)
        self._incidents(now, ev)
        self._battles(now, ev)
        self._milestones(f, now, prev_tl, ev)
        self._finish(f, now, ev)

    def _start(self, now, ev, standing=True):
        self.started, self.start_t = True, now
        self._start_review_due = now + 22.0
        for c in self.cars.values():
            c.grid = c.grid or c.position
            c.lap_start = now if standing else c.lap_start
            c.pits = 0
        if not self._sim_keys.get("lights"):
            ev.append(Event("start", now, 100, (), {"standing": standing}, ttl=6, key="start"))

    def _start_review(self, now, ev):
        moves = []
        for c in self.cars.values():
            if c.grid and c.position and not c.gone:
                moves.append((c.grid - c.position, c))
        if not moves:
            return
        moves.sort(key=lambda m: m[0])
        gainer, loser = moves[-1], moves[0]
        me = next((m for m in moves if m[1].player), None)
        ev.append(Event("start_review", now, 74, (), {
            "gainer": gainer[1].id if gainer[0] >= 2 else None, "gained": gainer[0],
            "loser": loser[1].id if loser[0] <= -2 else None, "lost": -loser[0],
            "me": me[1].id if me else None, "me_change": me[0] if me else 0,
            "leader": self.order[0] if self.order else None}, ttl=20, key="startreview"))

    def _order(self, now, ev):
        cand = self._sort()
        if cand == self.order:
            self._swapped = {}
            return
        if self.started and self.order:
            cand = self._settled(cand, now)
            if cand == self.order:
                return
        old, self.order = self.order, cand
        if not old or not self.started or self.session != "race" or self.finished:
            return
        old_idx = {cid: i for i, cid in enumerate(old)}
        new_idx = {cid: i for i, cid in enumerate(cand)}
        passes: dict = {}
        for i, cid in enumerate(cand):
            j = old_idx.get(cid)
            if j is None or i >= j:
                continue
            a = self.cars[cid]
            for victim in old[:j]:
                if victim not in self.cars or new_idx.get(victim, -1) <= i:
                    continue
                b = self.cars[victim]
                if self._real_pass(a, b, now):
                    passes.setdefault(cid, []).append(victim)
        for cid, victims in passes.items():
            a = self.cars[cid]
            pos = new_idx[cid] + 1
            vs = [self.cars[v] for v in victims]
            involved = a.player or any(v.player for v in vs)
            lead = pos == 1
            prio = 95 if lead else 90 if involved else 80 if pos <= 3 else 66 if pos <= 10 else 48
            gap_before = vs[0].interval if vs else None
            ev.append(Event("overtake", now, prio, (cid,) + tuple(victims),
                            {"pos": pos, "lead": lead, "multi": len(vs) > 1, "battle_len": self._battle_len(vs[0], a, now),
                             "gap_before": gap_before, "lane": lane_word(a.lat, vs[0].lat) if vs else None}, ttl=10, key=f"ovt{cid}>{victims[0]}@{int(now)}"))

    def _settled(self, cand, now):
        """Our order with the changes that have held for a moment. Each pair of cars is timed on its own: in a big
        field somebody is always swapping, and that mustn't hold up everyone else's."""
        at = {cid: i for i, cid in enumerate(cand)}
        out = [cid for cid in self.order if cid in at]
        known = set(out)
        swapped = {}
        for i, a in enumerate(out):
            for b in out[i + 1:]:
                if at[b] < at[a]:
                    swapped[a, b] = self._swapped.get((a, b), now)
        self._swapped = swapped
        ready = {k for k, t in swapped.items() if now - t >= ORDER_SETTLE}
        moved = bool(ready)
        while moved:
            moved = False
            for i in range(len(out) - 1):
                if (out[i], out[i + 1]) in ready:
                    out[i], out[i + 1] = out[i + 1], out[i]
                    moved = True
        for i, cid in enumerate(cand):                       # new ones, and ones that are back
            if cid not in known:
                out.insert(i, cid)
        return out

    def _battle_len(self, ahead, behind, now):
        b = self.battles.get((ahead.id, behind.id))
        return now - b["since"] if b else 0.0

    def _real_pass(self, a, b, now):
        """A position change on track, not a pit stop, a stopped car, lapped traffic or a different class."""
        if a.in_pit or b.in_pit or b.stopped or b.finished or a.finished or b.gone or b.status in ("dnf", "dsq"):
            return False
        for c in (a, b):
            if c.pit_in_t is not None and now - c.pit_in_t < 40.0:
                return False
            if c.pit_out_t is not None and now - c.pit_out_t < 25.0:
                return False
        if a.dist is not None and b.dist is not None and abs(a.dist - b.dist) > 0.5:
            return False
        if a.cls and b.cls and a.cls != b.cls:
            return False
        if b.speed is not None and a.speed and b.speed < 0.5 * a.speed:
            return False                                    # b is slowing to a stop: that's an incident, not a pass
        if b.trouble_t is not None and now - b.trouble_t < 12.0:
            return False                                    # b is getting going again after a spin or a stop
        return True

    def _flags(self, f, now, ev):
        fl = f.flag if f.flag in CAUTION_FLAGS else None
        if fl:
            self._neutral_t = now
        if fl != self.flag:
            prev, self.flag = self.flag, fl
            if fl and not self._sim_keys.get("sc_dep"):
                ev.append(Event("caution", now, 88, (), {"kind": fl}, ttl=15, key=f"caution{int(now)}"))
            elif prev and not fl:
                self._sim_keys.pop("sc_dep", None)          # the next caution is told from the flag again
                ev.append(Event("green", now, 86, (), {"was": prev}, ttl=10, key=f"green{int(now)}"))

    def _incidents(self, now, ev):
        for c in self.cars.values():
            if c.gone or c.in_pit or c.finished or c.speed is None or c.status in ("dnf", "dsq"):
                c.slow_since = None
                continue
            pit_recent = c.pit_out_t is not None and now - c.pit_out_t < 8.0
            if c.speed < STOPPED_KMH and not pit_recent and self.flag is None:
                if c.slow_since is None:
                    c.slow_since = now
                elif not c.stopped and now - c.slow_since >= STOPPED_HOLD:
                    c.stopped = True
                    c.stop_pos = c.position
                    c.moment_lap = c.laps
                    c.trouble_t = now
                    self._incident = (now, c.dist % 1.0 if c.dist is not None else 0.0)
                    prio = 92 if c.player else 86 if c.position <= 3 else 72 if c.position <= 10 else 60
                    ev.append(Event("stopped", now, prio, (c.id,), {"pos": c.position, "lap": c.laps}, ttl=12,
                                    key=f"stop{c.id}.{c.laps}"))
            else:
                if c.stopped and c.speed > 60:
                    c.stopped = False
                    c.trouble_t = now
                    prio = 75 if c.player else 55 if c.position <= 10 else 40
                    ev.append(Event("recovered", now, prio, (c.id,), {"pos": c.position, "was": c.stop_pos}, ttl=15,
                                    key=f"rec{c.id}.{c.laps}.{int(now)}"))
                c.slow_since = None
            # Time lost in the last few loops compared with the same loops a lap earlier: a spin or a trip off.
            if c.g is None or c.stopped or c.moment_lap == c.laps or self.flag or pit_recent or c.pit_lap:
                continue
            i, w = c.g, 6
            now_seg = (c.cross.get(i), c.cross.get(i - w))
            prev_seg = (c.cross.get(i - N_LOOPS), c.cross.get(i - N_LOOPS - w))
            if None in now_seg or None in prev_seg or c.laps < 1 or now_seg[1] <= self._neutral_t:
                continue                                    # (slow behind the safety car isn't time lost)
            loss = (now_seg[0] - now_seg[1]) - (prev_seg[0] - prev_seg[1])
            if loss >= MOMENT_LOSS:
                c.moment_lap = c.laps
                c.trouble_t = now
                inc = self._incident
                if inc is not None and now - inc[0] < 12.0:
                    continue        # caught up in an incident just ahead (a car stopped, someone spun): not his own
                self._incident = (now, c.dist % 1.0 if c.dist is not None else 0.0)
                prio = 88 if c.player else 76 if c.position <= 3 else 60 if c.position <= 10 else 45
                ev.append(Event("moment", now, prio, (c.id,), {"loss": loss, "pos": c.position}, ttl=12,
                                key=f"mom{c.id}.{c.laps}"))
        for c in self.cars.values():
            if c.status in ("dnf", "dsq") and not getattr(c, "_ret_told", False) and self.started:
                c._ret_told = True
                if not c.gone:
                    ev.append(Event("retired", now, 75 if c.position <= 3 or c.player else 55, (c.id,),
                                    {"why": c.status, "pos": c.position}, ttl=30, key=f"ret{c.id}"))

    def _battles(self, now, ev):
        if self.flag in CAUTION_FLAGS:                      # nose to tail behind the safety car is no fight
            self.battles.clear()
            self._pair_hist.clear()
            return
        order = [self.cars[i] for i in self.order if i in self.cars]
        live = set()
        quiet = self.start_t is not None and now - self.start_t < 40.0    # everyone's nose to tail after the start
        for a, b in zip(order, order[1:]):
            if a.in_pit or b.in_pit or b.interval is None or a.stopped or b.stopped or \
                    a.status in ("dnf", "dsq") or b.status in ("dnf", "dsq") or a.finished or b.finished or \
                    (a.cls and b.cls and a.cls != b.cls):
                continue
            key = (a.id, b.id)
            bt = self.battles.get(key)
            if b.interval <= BATTLE_GAP:
                live.add(key)
                if bt is None:
                    bt = self.battles[key] = {"since": now, "told": False, "last_close": now, "pos": b.position}
                bt["last_close"], bt["pos"] = now, b.position
                if not bt["told"] and now - bt["since"] >= BATTLE_HOLD and not quiet:
                    bt["told"] = True
                    involved = a.player or b.player
                    prio = 82 if involved else 70 if a.position == 1 else 62 if a.position <= 3 else 50 if a.position <= 10 else 35
                    ev.append(Event("battle", now, prio, (b.id, a.id), {"pos": a.position, "gap": b.interval}, ttl=20,
                                    key=f"bat{a.id}.{b.id}.{int(bt['since'])}"))
            elif bt is not None and b.interval < BATTLE_END_GAP:
                live.add(key)
            # Closing in: the interval at the end of each of the chaser's laps.
            hist = self._pair_hist.setdefault(key, [])
            if not hist or hist[-1][0] != b.laps:
                hist.append((b.laps, b.interval))
                del hist[:-4]
                if len(hist) >= 3 and hist[-1][0] - hist[-3][0] == 2:
                    gain = hist[-3][1] - hist[-1][1]
                    told = self._closing_told.get(key, -99)
                    if gain >= 0.6 and 1.0 < b.interval < 6.0 and b.laps - told >= 4:
                        self._closing_told[key] = b.laps
                        involved = a.player or b.player
                        prio = 72 if involved else 56 if a.position <= 3 else 44 if a.position <= 10 else 30
                        ev.append(Event("closing", now, prio, (b.id, a.id),
                                        {"gap": b.interval, "per_lap": gain / 2, "pos": a.position}, ttl=20,
                                        key=f"close{a.id}.{b.id}.{b.laps}"))
                    if a.position == 1 and gain <= -1.0 and b.laps - self._stretch_told >= 5 and b.interval > 1.5:
                        self._stretch_told = b.laps
                        ev.append(Event("stretch", now, 46, (a.id, b.id), {"gap": b.interval, "per_lap": -gain / 2},
                                        ttl=25, key=f"str{b.laps}"))
        if len(self._pair_hist) > 4 * len(self.cars) + 40:
            self._prune_pairs()
        for key in list(self.battles):
            bt = self.battles[key]
            if key not in live and now - bt["last_close"] > 8.0:
                del self.battles[key]
                a, b = self.cars.get(key[0]), self.cars.get(key[1])
                if not (bt["told"] and a and b) or a.in_pit or b.in_pit or a.gone or b.gone or a.stopped:
                    continue
                if self.pos_of(a.id) and self.pos_of(b.id) and self.pos_of(a.id) < self.pos_of(b.id):
                    ev.append(Event("battle_over", now, 30 if not (a.player or b.player) else 55, (a.id, b.id),
                                    {"gap": b.interval}, ttl=15, key=f"bo{key}{int(now)}"))

    def _prune_pairs(self):
        """Forget the lap-by-lap intervals of pairs that haven't been nose to tail for a few laps (the closing check
        only reads the last three laps of a pair, and a long race meets thousands of pairs)."""
        for key in list(self._pair_hist):
            b = self.cars.get(key[1])
            hist = self._pair_hist[key]
            if b is None or b.gone or not hist or hist[-1][0] < b.laps - 3:
                del self._pair_hist[key]
        for key in list(self._closing_told):
            b = self.cars.get(key[1])
            if key not in self._pair_hist and (b is None or b.laps - self._closing_told[key] >= 4):
                del self._closing_told[key]

    def _milestones(self, f, now, prev_tl, ev):
        leader = self.cars.get(self.order[0]) if self.order else None
        if leader is None or self.finished:
            return
        if leader.laps > self.leader_laps:
            self.leader_laps = leader.laps
            n = leader.laps
            if self.race_laps:
                to_go = self.race_laps - n
                if to_go == 1:
                    ev.append(Event("final_lap", now, 87, (leader.id,), {}, ttl=25, key="finallap"))
                elif to_go in (5, 10) or (to_go == 3 and self.race_laps <= 12):
                    ev.append(Event("laps_to_go", now, 40, (leader.id,), {"to_go": to_go}, ttl=30, key=f"togo{to_go}"))
                elif self.race_laps >= 8 and n == self.race_laps // 2:
                    ev.append(Event("halfway", now, 38, (leader.id,), {}, ttl=30, key="halfway"))
            if n == 1:
                ev.append(Event("lap_one", now, 64, (leader.id,), {}, ttl=25, key="lapone"))
        # A timed race: when the clock runs out the leader finishes the lap they're on. The sims stop reporting the
        # clock at zero (time_left goes to None), so it's the clock running out that says so, not a reading of 0.
        expired = (self.time_left is not None and self.time_left <= 0) or \
            (self.time_left is None and prev_tl is not None and prev_tl < 60)
        if expired and not self.race_laps and "last" not in self._time_marks and leader.laps >= 1:
            self._time_marks.add("last")
            self._last_lap_at = leader.laps
            ev.append(Event("final_lap", now, 87, (leader.id,), {"timed": True}, ttl=25, key="finallap"))
        tl = self.time_left
        if tl is not None and prev_tl is not None and not self.race_laps:
            for mark, label in ((600, "ten minutes"), (300, "five minutes"), (120, "two minutes")):
                if prev_tl > mark >= tl and mark not in self._time_marks:
                    self._time_marks.add(mark)
                    ev.append(Event("time_to_go", now, 42, (leader.id,), {"label": label}, ttl=30, key=f"t{mark}"))

    def _finish(self, f, now, ev):
        # As they cross the line, not the order that has settled: a pass on the run to the flag counts.
        order = self._sort() if self.winner is None else []
        leader = self.cars.get(order[0]) if order else None
        if leader is not None:
            last_lap_at = self._last_lap_at
            won = leader.status == "finished" or (self.race_laps and leader.laps >= self.race_laps) or \
                (last_lap_at is not None and leader.laps > last_lap_at) or (leader.player and f.race_over)
            if won:
                self.winner, self.finished, self.order = leader.id, True, order
                leader.finished, leader.final_pos = True, 1
                # (one that crossed the line right behind the winner, in this same update, has finished too)
                self._laps_at_win = {c.id: getattr(c, "laps_before", None) or c.laps
                                     if (leader.dist or 0) - (c.dist or 0) < 0.5 else c.laps
                                     for c in self.cars.values()}
                ev.append(Event("winner", now, 100, (leader.id,), {}, ttl=30, key="winner"))
        if self.winner is None:
            return
        order = order or self._sort()
        for c in self.cars.values():
            if c.finished or c.gone or c.status in ("dnf", "dsq"):
                continue
            done = c.status == "finished" or c.laps > self._laps_at_win.get(c.id, c.laps) or \
                (c.player and f.race_over)
            if not done:
                continue
            c.finished = True
            pos = order.index(c.id) + 1 if c.id in order else c.position
            c.final_pos = pos or None
            if c.player:
                ev.append(Event("player_finish", now, 88, (c.id,), {"pos": pos, "grid": c.grid}, ttl=40,
                                key="pfin"))
            elif pos in (2, 3):
                ev.append(Event("podium", now, 90, (c.id,), {"pos": pos}, ttl=45, key=f"pod{pos}"))

    # ------------------------------------------------------------------ qualifying and practice
    def _timed_session(self, now, ev):
        before = list(self.order)
        self.order = self._sort()
        self._gaps_quali()
        if not self._intro_done:
            self._intro_done = True
            ev.append(Event("intro", now, 70, (), {"joined": True, "cars": len(self.cars)}, ttl=90, key="intro"))
            self._best_seen = {c.id: c.best for c in self.cars.values()}
            return
        seen = getattr(self, "_best_seen", {})
        for c in self.cars.values():
            if c.best is not None and c.best != seen.get(c.id):
                old = seen.get(c.id)
                seen[c.id] = c.best
                if old is not None and c.best >= old - 1e-3:
                    continue
                pos = self.order.index(c.id) + 1 if c.id in self.order else 0
                was = before.index(c.id) + 1 if c.id in before and old is not None else None
                top = pos == 1
                quali = self.session == "qualifying"
                prio = (88 if quali else 60) if top else 82 if c.player else (60 if quali else 40) if pos <= 3 else 30
                ev.append(Event("quali_lap", now, prio, (c.id,), {"pos": pos, "was": was, "time": c.best, "top": top},
                                ttl=20, key=f"q{c.id}.{c.best:.3f}"))
        self._best_seen = seen

    def _gaps_quali(self):
        order = [self.cars[i] for i in self.order if i in self.cars]
        top = order[0].best if order and order[0].best else None
        prev = None
        for c in order:
            c.gap = (c.best - top) if (c.best and top) else None
            c.interval = (c.best - prev.best) if (prev and c.best and prev.best) else None
            prev = c

    # ------------------------------------------------------------------ events the sim reports itself
    def _sim_events(self, events, now, ev):
        for e in events:
            k = e.get("type")
            car = self.cars.get(e.get("car"))
            other = self.cars.get(e.get("other"))
            if k == "collision" and car and other and self.started:
                prio = 92 if (car.player or other.player) else 84 if min(car.position, other.position) <= 5 else 66
                ev.append(Event("contact", now, prio, (car.id, other.id), {}, ttl=10, key=f"col{car.id}.{other.id}.{int(now)}"))
            elif k == "accident" and car and self.started:
                prio = 92 if car.player else 82 if car.position <= 5 else 62
                ev.append(Event("accident", now, prio, (car.id,), {"pos": car.position}, ttl=10,
                                key=f"acc{car.id}.{int(now)}"))
            elif k == "penalty" and car and self.started:
                prio = 80 if car.player else 58
                ev.append(Event("penalty", now, prio, (car.id,), {"seconds": e.get("seconds") or 0}, ttl=20,
                                key=f"pen{car.id}.{int(now)}"))
            elif k == "safety_car":
                if e.get("phase") == "deployed" and e.get("kind") in ("sc", "vsc"):
                    self._sim_keys["sc_dep"] = True
                    ev.append(Event("caution", now, 90, (), {"kind": e["kind"]}, ttl=15, key=f"caution{int(now)}"))
                elif e.get("kind") == "formation":
                    self._sim_formation = e.get("phase") == "deployed" and not self.started
                elif e.get("phase") == "in" and e.get("kind") != "vsc":     # (a virtual one has nobody to come in)
                    ev.append(Event("sc_in", now, 80, (), {"kind": e.get("kind")}, ttl=15, key=f"scin{int(now)}"))
            elif k == "lights_out" and (not self.started or (
                    self.start_t is not None and now - self.start_t > 20 and not any(c.peak_laps for c in self.cars.values()))):
                # (already 'started' with nobody a lap in: that was the formation lap)
                self._sim_keys["lights"] = True
                self._sim_formation = False
                for c in self.cars.values():
                    c.stopped, c.slow_since = False, None
                self._start(now, ev, standing=True)
                ev.append(Event("start", now, 100, (), {"standing": True}, ttl=6, key="lights"))

    # ------------------------------------------------------------------ views
    def car(self, cid) -> Optional[Car]:
        return self.cars.get(cid)

    def player(self) -> Optional[Car]:
        return self.cars.get(self.player_car)

    def leader(self) -> Optional[Car]:
        return self.cars.get(self.order[0]) if self.order else None

    def at(self, pos) -> Optional[Car]:
        return self.cars.get(self.order[pos - 1]) if 0 < pos <= len(self.order) else None

    def pos_of(self, cid):
        return self.order.index(cid) + 1 if cid in self.order else 0

    def standings(self):
        out = []
        battling = {i for k in self.battles for i in k if self.battles[k].get("told")}
        for i, cid in enumerate(self.order):
            c = self.cars[cid]
            out.append({"pos": i + 1, "id": cid, "name": c.name, "call": c.call, "car": c.car, "cls": c.cls,
                        "laps": c.laps, "interval": c.interval, "gap": c.gap, "laps_down": c.laps_down,
                        "last": c.last, "best": c.best, "in_pit": c.in_pit, "pits": c.pits, "player": c.player,
                        "status": "finished" if c.finished else ("stopped" if c.stopped else c.status),
                        "battle": cid in battling, "grid": c.grid,
                        "fastest": bool(self.fastest and self.fastest[1] == cid)})
        return out
