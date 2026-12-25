"""Not a test: runs one silent test race with the settings given as JSON and prints what was said, so that a test can
have several running at once (see _common.races)."""
import json
import os
import sys
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="simcast-test-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from simcast.app import headless_run                    # noqa: E402

c = headless_run(log=lambda m: None, **json.loads(sys.argv[1]))
print(json.dumps({"lines": [[ln.who, ln.text, ln.energy, ln.mood] for _, ln in c.audio.spoken],
                  "asides": sorted(c.director.writer.asides_done)}))
