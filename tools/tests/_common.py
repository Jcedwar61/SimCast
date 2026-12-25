"""Shared helpers for SimCast's tests: the repo's path, and pass/fail bookkeeping."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

_failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        _failures.append(what)
    return ok


def done():
    """Exit 0 when every check passed, 1 otherwise."""
    print(f"{'PASSED' if not _failures else f'FAILED ({len(_failures)})'}", flush=True)
    sys.exit(1 if _failures else 0)


def races(jobs):
    """headless_run(**job) for each job, as many at a time as there are processor cores:
    [{"lines": [[who, text, energy, mood]], "asides": [...]}], in the order of the jobs."""
    def one(job):
        r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "tests", "race_lines.py"), json.dumps(job)],
                           capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        if r.returncode:
            raise RuntimeError(r.stderr[-2000:])
        return json.loads(r.stdout.strip().splitlines()[-1])
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        return list(pool.map(one, jobs))
