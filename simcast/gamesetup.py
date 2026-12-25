"""One-time game settings SimCast makes for you, so the sims send it their data without you editing files.

  EA SPORTS WRC     a telemetry packet for SimCast (Documents\\My Games\\WRC\\telemetry: udp\\simcast.json and an
                    entry in config.json sending it to 127.0.0.1:20790)
  DiRT Rally 2.0    UDP telemetry on, with the extra data (Documents\\My Games\\DiRT Rally 2.0\\hardwaresettings\\
                    hardware_settings_config.xml: <udp enabled="true" extradata="3" port="20777" ...>)
  ACC               the broadcasting port (Documents\\Assetto Corsa Competizione\\Config\\broadcasting.json)
  F1 25             UDP telemetry on (Documents\\My Games\\F1 25\\hardwaresettings\\hardware_settings_config.xml)
  Assetto Corsa     the CrewChiefEx Python app: copied into AC's apps\\python from CrewChief's own folder when
                    CrewChief is installed but hasn't put it there, then switched on (Documents\\Assetto Corsa\\cfg\\
                    python.ini), for the whole grid

Each file is only touched when the setting is missing or off, and the original is kept next to it as
*.simcast-backup. A game reads these when it starts, so a game that's running needs a restart afterwards.
"""
from __future__ import annotations

import json
import os
import re
import shutil

from . import acc_broadcast
from .sims import WRC_CHANNELS, WRC_PORT, _documents_dir

WRC_STRUCTURE = "simcast"


def _backup(path):
    try:
        if os.path.exists(path) and not os.path.exists(path + ".simcast-backup"):
            with open(path, "rb") as a, open(path + ".simcast-backup", "wb") as b:
                b.write(a.read())
    except Exception:
        pass


def setup_ea_wrc(documents, log=print):
    base = os.path.join(documents, "My Games", "WRC", "telemetry")
    cfg_path = os.path.join(base, "config.json")
    if not os.path.isfile(cfg_path):
        return False
    try:
        with open(cfg_path, encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
    except Exception as e:
        log(f"EA WRC: couldn't read its telemetry settings ({e})")
        return False
    packets = cfg.setdefault("udp", {}).setdefault("packets", [])
    if any(p.get("port") == WRC_PORT and p.get("bEnabled") for p in packets if isinstance(p, dict)):
        return False                                         # already sending on SimCast's port
    udp_dir = os.path.join(base, "udp")
    versions = {"schema": 1, "data": 3}
    try:                                                     # match the format version of the game's own file
        with open(os.path.join(udp_dir, "wrc.json"), encoding="utf-8-sig") as fh:
            versions = json.load(fh).get("versions") or versions
    except Exception:
        pass
    structure = {"versions": versions, "id": WRC_STRUCTURE,
                 "packets": [{"id": "session_update", "channels": [name for name, _ in WRC_CHANNELS]}]}
    try:
        os.makedirs(udp_dir, exist_ok=True)
        with open(os.path.join(udp_dir, f"{WRC_STRUCTURE}.json"), "w", encoding="utf-8") as fh:
            json.dump(structure, fh, indent=2)
        _backup(cfg_path)
        packets[:] = [p for p in packets if not (isinstance(p, dict) and p.get("structure") == WRC_STRUCTURE)]
        packets.append({"structure": WRC_STRUCTURE, "packet": "session_update", "ip": "127.0.0.1",
                        "port": WRC_PORT, "frequencyHz": 60, "bEnabled": True})
        with open(cfg_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        log("EA WRC: telemetry for SimCast switched on (port 20790). Restart EA WRC if it's running.")
        return True
    except Exception as e:
        log(f"EA WRC: couldn't switch on telemetry ({e})")
        return False


_DR2_UDP = re.compile(r"<udp\b[^>]*/>")


def setup_dirt_rally_2(documents, log=print):
    path = os.path.join(documents, "My Games", "DiRT Rally 2.0", "hardwaresettings", "hardware_settings_config.xml")
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            xml = fh.read()
    except Exception as e:
        log(f"DiRT Rally 2.0: couldn't read its settings ({e})")
        return False
    m = _DR2_UDP.search(xml)
    if m is None:
        return False
    tag = m.group(0)
    if re.search(r'enabled="true"', tag) and re.search(r'extradata="3"', tag):
        return False

    def attr(t, k, v):
        return re.sub(rf'{k}="[^"]*"', f'{k}="{v}"', t) if re.search(rf'\b{k}="', t) else t.replace("/>", f' {k}="{v}" />')
    new = attr(attr(tag, "enabled", "true"), "extradata", "3")
    if 'port="' not in new:
        new = attr(new, "port", "20777")
    try:
        _backup(path)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(xml.replace(tag, new, 1))
        log("DiRT Rally 2.0: UDP telemetry switched on. Restart the game if it's running.")
        return True
    except Exception as e:
        log(f"DiRT Rally 2.0: couldn't switch on telemetry ({e})")
        return False


def _udp_tag(path):
    try:
        with open(path, encoding="utf-8") as fh:
            m = _DR2_UDP.search(fh.read())
        return m.group(0) if m else None
    except (OSError, UnicodeDecodeError):
        return None


def ea_wrc_on(documents):
    try:
        with open(os.path.join(documents, "My Games", "WRC", "telemetry", "config.json"), encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
        return any(p.get("port") == WRC_PORT and p.get("bEnabled") for p in cfg.get("udp", {}).get("packets", [])
                   if isinstance(p, dict))
    except Exception:
        return False


def dr2_on(documents):
    tag = _udp_tag(os.path.join(documents, "My Games", "DiRT Rally 2.0", "hardwaresettings",
                                "hardware_settings_config.xml"))
    return bool(tag and 'enabled="true"' in tag and 'extradata="3"' in tag)


F1_DIR = os.path.join("My Games", "F1 25", "hardwaresettings")


def f1_udp_on(documents):
    """True / False, or None before the game has made its settings file."""
    tag = _udp_tag(os.path.join(documents, F1_DIR, "hardware_settings_config.xml"))
    return None if tag is None else 'enabled="true"' in tag


def setup_f1_25(documents, log=print):
    path = os.path.join(documents, F1_DIR, "hardware_settings_config.xml")
    if f1_udp_on(documents) is not False:
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            xml = fh.read()
        tag = _DR2_UDP.search(xml).group(0)
        new = re.sub(r'enabled="[^"]*"', 'enabled="true"', tag)
        if 'port="' not in new:
            new = new.replace("/>", ' port="20777" />')
        _backup(path)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(xml.replace(tag, new, 1))
        log("F1 25: UDP telemetry switched on. Restart the game if it's running.")
        return True
    except Exception as e:
        log(f"F1 25: couldn't switch on telemetry ({e})")
        return False


def _ac_python_ini(documents):
    return os.path.join(documents, "Assetto Corsa", "cfg", "python.ini")


def crewchiefex_active(documents):
    try:
        with open(_ac_python_ini(documents), encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
    except OSError:
        return False
    m = re.search(r"^\[CREWCHIEFEX\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S | re.I)
    return bool(m and re.search(r"^[ \t]*ACTIVE[ \t]*=[ \t]*1[ \t]*$", m.group(1), re.M))


def crewchief_dirs():
    """Where CrewChief (CrewChiefV4) is installed on this PC."""
    out = []
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots += [os.path.join(local, "Programs"), local]
    for root in filter(None, roots):
        for sub in (os.path.join("Britton IT Ltd", "CrewChiefV4"), "CrewChiefV4", os.path.join("Britton IT Ltd", "CrewChief"),
                    "CrewChief"):
            d = os.path.join(root, sub)
            if os.path.isdir(d) and d.lower() not in (x.lower() for x in out):
                out.append(d)
    return out


def crewchiefex_source(dirs=None):
    """CrewChief's own copy of the CrewChiefEx AC app (a CrewChiefEx folder with CrewChiefEx.py), or None."""
    for base in (crewchief_dirs() if dirs is None else dirs):
        depth0 = base.rstrip("\\/").count(os.sep)
        for root, subdirs, files in os.walk(base):
            if os.path.basename(root).lower() == "crewchiefex" and "CrewChiefEx.py" in files:
                return root
            if root.count(os.sep) - depth0 >= 6:
                subdirs[:] = []
    return None


def install_crewchiefex(ac_dir, log=print, source=None):
    """Assetto Corsa: put the CrewChiefEx app in AC's apps\\python from CrewChief's folder, when CrewChief is
    installed and the app isn't there yet (CrewChief normally does it the first time it's run for AC)."""
    if not ac_dir or not os.path.isdir(os.path.join(ac_dir, "apps", "python")):
        return False
    dst = os.path.join(ac_dir, "apps", "python", "CrewChiefEx")
    if os.path.isdir(dst):
        return False
    src = source or crewchiefex_source()
    if not src:
        return False
    tmp = dst + ".simcast-tmp"                               # renamed when it's all there: half a copy would stay
    try:                                                     # half a copy for good
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        os.replace(tmp, dst)
        log("Assetto Corsa: installed the CrewChiefEx app from CrewChief (the whole grid).")
        return True
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        log(f"Assetto Corsa: couldn't install the CrewChiefEx app from CrewChief ({e}). Run CrewChief once with "
            "Assetto Corsa selected and it installs it.")
        return False


def setup_crewchiefex(documents, ac_dir, log=print, source=None):
    """Assetto Corsa: switch on the CrewChiefEx Python app (it shares every car), installing it from CrewChief's
    folder first if it's missing."""
    copied = install_crewchiefex(ac_dir, log=log, source=source)
    if not ac_dir or not os.path.isdir(os.path.join(ac_dir, "apps", "python", "CrewChiefEx")):
        return False
    if crewchiefex_active(documents):
        return copied
    path = _ac_python_ini(documents)
    if not os.path.isdir(os.path.dirname(path)):
        return False
    try:
        text = ""
        if os.path.exists(path):                             # surrogateescape: bytes that aren't UTF-8 (an app's
            with open(path, encoding="utf-8", errors="surrogateescape") as fh:     # accented name) go back as they were
                text = fh.read()
        m = re.search(r"^\[CREWCHIEFEX\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S | re.I)
        if m:
            body = m.group(1)
            body = re.sub(r"^[ \t]*ACTIVE[ \t]*=.*$", "ACTIVE=1", body, flags=re.M) \
                if re.search(r"^[ \t]*ACTIVE[ \t]*=", body, re.M) \
                else "\nACTIVE=1" + body
            text = text[:m.start(1)] + body + text[m.end(1):]
        else:
            text = text.rstrip("\n") + ("\n\n" if text.strip() else "") + "[CREWCHIEFEX]\nACTIVE=1\n"
        _backup(path)
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(text)
        log("Assetto Corsa: switched on the CrewChiefEx app (the whole grid). Restart AC if it's running.")
        return True
    except Exception as e:
        log(f"Assetto Corsa: couldn't switch on CrewChiefEx ({e})")
        return False


def setup_all(log=print, documents=None, sims=None):
    """Every game SimCast can set up; returns the names it changed. sims: detect.scan() (for AC's folder)."""
    documents = documents or _documents_dir()
    ac = next((s for s in (sims or []) if s.key == "ac" and s.found), None)
    done = []
    for name, fn in (("EA WRC", setup_ea_wrc), ("DiRT Rally 2.0", setup_dirt_rally_2), ("F1 25", setup_f1_25),
                     ("ACC", lambda d, log: acc_broadcast.ensure_config(d, log=log)),
                     ("Assetto Corsa", lambda d, log: setup_crewchiefex(d, ac.extra.get("dir") if ac else "", log=log))):
        try:
            if fn(documents, log=log):
                done.append(name)
        except Exception as e:
            log(f"{name}: setup skipped ({e})")
    return done
