"""SimCast: free AI first (providers.py), end to end: the real `openai` package against stand-in providers served
from this PC, which answer, run out of their free limit, refuse, stream and think out loud as the real ones do."""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from _common import REPO, check, done

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="simcast-test-")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
for _v in ("GROQ", "GEMINI", "OPENROUTER", "OPENAI", "DEEPSEEK", "ANTHROPIC"):
    os.environ.pop(_v + "_API_KEY", None)
sys.path.insert(0, REPO)
from simcast import ai as ai_mod                        # noqa: E402
from simcast import assist, providers                   # noqa: E402
from simcast.app import DEFAULTS, clean_config          # noqa: E402
from simcast.usage import METER, Meter                  # noqa: E402

asked = []                                              # (provider, model) of every request, in order
bodies = []
says = {}                                               # (provider, model) or provider -> (status, headers, body) or text
LINES = '{"lines": [{"who": "analyst", "text": "One."}, {"who": "lead", "text": "Two."}]}'


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, headers=(), ctype="application/json"):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in dict(headers).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("/")[1]
        self._send(200, json.dumps({"object": "list", "data": [
            {"id": i, "object": "model", "created": c, "owned_by": "x"} for i, c in MODELS.get(p, [])]}))

    def do_POST(self):
        p = self.path.split("/")[1]
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        asked.append((p, d["model"]))
        bodies.append(d)
        r = says.get((p, d["model"]), says.get(p, f"{p} here"))
        if r == "hang":                                  # the line stays open, with signs of life and no answer
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if d.get("stream") else "application/json")
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b": still here\n\n" if d.get("stream") else b" \n")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass
            return
        if isinstance(r, tuple):
            return self._send(r[0], json.dumps({"error": {"message": r[2], "code": "x"}}), r[1])
        if not d.get("stream"):
            return self._send(200, json.dumps({
                "id": "1", "object": "chat.completion", "created": 1, "model": d["model"],
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": r}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1010}}))
        out = []
        for k in range(0, len(r), 5):
            out.append({"choices": [{"index": 0, "delta": {"content": r[k:k + 5]}, "finish_reason": None}]})
        out.append({"choices": [], "usage": {"prompt_tokens": 1234, "completion_tokens": 7, "total_tokens": 1241}})
        base = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": d["model"]}
        self._send(200, "".join(f"data: {json.dumps(dict(base, **c))}\n\n" for c in out) + "data: [DONE]\n\n",
                   ctype="text/event-stream")


MODELS = {
    "groq": [("openai/gpt-oss-120b", 5), ("openai/gpt-oss-20b", 4), ("whisper-large-v3", 3),
             ("openai/gpt-oss-safeguard-20b", 6), ("someone/new-chat-9", 9)],
    "openrouter": [("big/paid-model", 9), ("small/nice:free", 8), ("x/embedding:free", 7)],
    "gemini": [("models/gemini-3.1-pro-preview", 1), ("models/gemini-3.8-flash", 2), ("models/gemini-helium", 3)],
}
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
for name in ("groq", "gemini", "openrouter", "openai", "deepseek"):
    providers.AI_PROVIDERS[name]["base_url"] = f"http://127.0.0.1:{srv.server_port}/{name}"
clock = [1000.0]
providers._clock = lambda: clock[0]


def cfg(*keys, **kw):
    return dict(DEFAULTS, **{f"{k}_api_key": f"key-{k}" for k in keys}, **kw)


def fresh(**answers):
    asked.clear()
    bodies.clear()
    says.clear()
    says.update(answers)
    providers._REST.clear()


MSG = [{"role": "user", "content": "Go."}]
LIMIT = (429, {"retry-after": "30"}, "Rate limit reached for this model on tokens per minute")

# ---------------------------------------------------------------- who goes first
every = cfg("groq", "gemini", "openrouter", "openai", "deepseek", "anthropic")
check(providers.ai_provider(every) == "groq" and providers.convo_provider(every) == "gemini" and
      assist.assist_provider(every) == "gemini", "free first: Groq reacts, Gemini talks and writes the reports")
off = dict(every, ai_free_first=False)
check(providers.ai_provider(off) == "openai" and providers.convo_provider(off) == "deepseek" and
      assist.assist_provider(off) == "deepseek", "free first: switched off, the paid ones answer as before")
paid = cfg("openai", "deepseek")
check([p for p, _ in providers.route(paid)] == ["openai", "deepseek"] and providers.convo_provider(paid) == "deepseek",
      "free first: with only paid keys nothing changes")
check(providers.ai_provider(cfg("deepseek")) == "deepseek" and providers.ai_provider(cfg("anthropic")) == "anthropic",
      "one key: the provider that has it answers, whichever is picked in Settings")
order = [p for p, _ in providers.route(every)]
check(order.index("openrouter") < order.index("openai") and order[-3:] == ["openai", "deepseek", "anthropic"],
      f"free first: every free one is tried before a paid one ({order})")
check([p for p, _ in providers.route(dict(every, ai_provider="deepseek"))][-3] == "deepseek",
      "free first: the paid one picked in Settings leads the paid ones")
check(providers.convo_provider(dict(every, ai_convo="openai")) == "openai" and
      providers.route(providers.convo_cfg(dict(every, ai_convo="openai")))[0][0] == "openai",
      "free first: a provider picked by hand for the conversations is used")
check({p for p, _ in providers.route(dict(every, ai_fallback=False))} == {"groq"},
      "fallback off: only the first provider is asked")
check(providers.ai_provider(cfg("gemini", "openai", gemini_model="gemini-3.1-pro-preview")) == "openai",
      "free first: a paid-only Gemini model picked by hand isn't counted as free")
check(clean_config(dict(DEFAULTS))["ai_free_first"] is True and
      clean_config(cfg(ai_provider="groq", ai_convo="openrouter", ai_assist="groq"))["ai_convo"] == "openrouter",
      "settings: free first is on by default, and the new providers can be picked")

# ---------------------------------------------------------------- limits: the next one takes over
fresh(groq=LIMIT)
reply, label = providers.ai_chat_ex(every, MSG)
check(reply == "gemini here" and label == "Gemini gemini-3.6-flash" and
      [p for p, _ in asked] == ["groq"] * 3 + ["gemini"], f"limits: every Groq model, then Gemini ({asked})")
asked.clear()
providers.ai_chat_ex(every, MSG)
check(asked == [("gemini", "gemini-3.6-flash")], "limits: a model that's had enough isn't asked again straight away")
clock[0] += 31
says.clear()
asked.clear()
check(providers.ai_chat_ex(every, MSG)[0] == "groq here", "limits: ... and is asked again when it said to")
fresh(groq=LIMIT, gemini=(429, {}, "You exceeded your current quota (free tier)"), openrouter=LIMIT)
check(providers.ai_chat_ex(every, MSG)[0] == "openai here", "limits: with every free one used up, the paid key answers")
fresh(groq=LIMIT)
try:
    providers.ai_chat_ex(cfg("groq"), MSG)
    err = None
except Exception as e:
    err = e
check(err is not None and "free limit is used up" in providers.openai_problem(err),
      f"limits: said plainly when there's nobody else ({providers.openai_problem(err)})")
asked.clear()
t0 = time.monotonic()
try:
    providers.ai_chat_ex(cfg("groq"), MSG)
except Exception:
    pass
check(len(asked) == 1 and time.monotonic() - t0 < 3, "limits: then one short try at a time, no waiting for the limit")
fresh(groq=(401, {}, "Invalid API Key"))
check(providers.ai_chat_ex(cfg("groq", "openai"), MSG)[0] == "openai here",
      "a free key that doesn't work doesn't silence the paid one")
fresh(openai=(401, {}, "Invalid API Key"))
try:
    providers.ai_chat_ex(cfg("openai", "deepseek"), MSG)
    err = None
except Exception as e:
    err = e
check(err is not None and "didn't accept the API key" in providers.openai_problem(err), "a bad paid key is still said out loud")
for code, text in ((402, "Insufficient Balance"), (429, "You exceeded your current quota: insufficient_quota")):
    fresh(openai=(code, {}, text))
    got = providers.ai_chat_ex(cfg("openai", "deepseek"), MSG)[0]
    check(got == "deepseek here" and asked.count(("openai", asked[0][1])) == 1, f"out of credit ({code}): the other key answers")

# ---------------------------------------------------------------- streamed reactions
fresh(groq=LIMIT, gemini=LINES)
got = []
METER.race.clear()
whole = providers.ai_chat_stream(every, MSG, got.append)
check(whole == LINES and "".join(got) == LINES and len(got) > 3 and asked[-1][0] == "gemini",
      "streaming: a provider at its limit is passed over, and the next one's reply streams")
check(METER.race.get("gemini") == [1234, 7], f"streaming: the tokens are the provider's own count ({METER.race})")
fresh(groq="<think>\nHmm, {\"lines\": [{\"text\": \"draft\"}]}\n</think>\n" + LINES)
got.clear()
check(providers.ai_chat_stream(every, MSG, got.append) == LINES and "".join(got).strip() == LINES and
      providers.ai_chat_ex(every, MSG)[0] == LINES, "an open model's thinking never reaches the booth")
fresh(groq=LINES)
booth = ai_mod.AIBooth(lambda: every, providers.ai_chat, providers._json_reply, log=lambda m: None,
                       stream_fn=providers.ai_chat_stream)
booth.sync = True
said = []
booth.request("t", "b", lambda lines, info: said.extend(ln.text for ln in lines))
check(said == ["One.", "Two."] and bodies[-1]["reasoning_effort"] == "low", f"the booth talks for free ({said})")

# ---------------------------------------------------------------- models, labels, cost
fresh()
providers.detect_models(every, "groq")
providers.detect_models(every, "openrouter")
providers.detect_models(every, "gemini")
check(providers.free_models(every, "groq") == ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "someone/new-chat-9"],
      f"models: Groq's chat models, whole names kept ({providers.free_models(every, 'groq')})")
check(providers.free_models(every, "openrouter") == ["openrouter/free", "small/nice:free"],
      "models: only OpenRouter's free models are ever used")
check(providers.free_models(every, "gemini", "convo") == ["gemini-helium", "gemini-3.8-flash"],
      "models: only Gemini models on its free tier")
check(providers.ai_label(every) == "Groq gpt-oss-120b" and providers.convo_label(every) == "Gemini gemini-helium",
      "models: named without their maker")
check(Meter.cost({"groq": [9e6, 9e6], "openrouter": [9e6, 9e6]}) == 0.0, "cost: free is free")
seen = {}
kr = assist.test_keys(cfg("groq", "openrouter"), chat_fn=lambda p, k, m: seen.update({p: (k, m)}))
check(set(kr) == {"groq", "openrouter"} and all(ok for ok, _ in kr.values()), "test keys: the free ones too")

# ---------------------------------------------------------------- a provider that connects and then says nothing
for stream in (True, False):
    fresh(groq="hang", gemini="Gemini here")
    got, t0 = [], time.monotonic()
    c = cfg("groq", "gemini")
    text = providers.ai_chat_stream(c, MSG, got.append, timeout=1.0) if stream else providers.ai_chat(c, MSG, timeout=1.0)
    took = time.monotonic() - t0
    check(text == "Gemini here" and [p for p, _ in asked] == ["groq", "gemini"] and took < 3.5,
          f"a stalled provider (stream {stream}): asked once, then the next one answers ({asked}, {took:.1f} s)")
    asked.clear()
    providers.ai_chat(c, MSG, timeout=1.0)
    check([p for p, _ in asked] == ["gemini"], f"and all its models are left alone for a while ({asked})")
fresh(openai="hang")
t0 = time.monotonic()
try:
    providers.ai_chat_stream(cfg("openai"), MSG, lambda x: None, timeout=1.0)
    check(False, "a stalled provider with nobody else to ask: an error")
except providers.OpenAITooSlow as e:
    check(time.monotonic() - t0 < 3.0 and "too slowly" in str(e) and len(asked) == 1,
          f"a stalled provider with nobody else to ask: given up in time ({time.monotonic() - t0:.1f} s, {asked})")
from simcast.usage import parse_rates                   # noqa: E402
check(parse_rates("openai 2.0.5/8, groq ., deepseek .3/1.2, elevenlabs 40") == {"deepseek": (0.3, 1.2), "elevenlabs": (40.0,)},
      "cost rates: a typo is skipped, not an error that locks Settings")
srv.shutdown()
# ---------------------------------------------------------------- what models write around the words
from simcast import ai as ai_text                                         # noqa: E402

for raw, want in (("**What** a *move*!", "What a move!"), ("(laughs) Right.", "Right."), ("[pause] Go on.", "Go on."),
                  ("*chuckles* Oh, Kate.", "Oh, Kate."), ("Ben: hello there", "hello there"), ("\U0001f525 Wow! \U0001f525", "Wow!"),
                  ("<think>hm</think>Yes.", "Yes."), ("Well (sighs), it's gone.", "Well, it's gone."),
                  ("He's P3 (out of 20).", "He's P3 (out of 20)."), ("Kate, look: Ben's right.", "Kate, look: Ben's right."),
                  ("Lead change! Carter", "Lead change! Carter")):
    got = ai_text.spoken_text(raw, ("Ben", "Kate"))
    check(got == want, f"spoken text: {raw!r} -> {got!r}")
for raw, want in (('{"lines": [{"who": "lead", "text": "Yes", "energy": 1e999}]}', ["Yes"]),
                  ('[{"who": "lead", "text": "Hi there"}, {"who": "analyst", "text": "Yes"}]', ["Hi there", "Yes"]),
                  ('{"lines": [{"who": "lead", "text": "One"}, {"who": "analyst", "text": "Tw', ["One"]),
                  ('{"lines": [{"who": "lead", "text": ["a"]}, {"who": "lead", "text": null}, 5]}', []),
                  ("null", []), ("no JSON here", []), ("", [])):
    got = [ln.text for ln in ai_text.parse_lines(raw, providers._json_reply)]
    check(got == want, f"AI reply {raw[:44]!r} -> {got}")

# ---------------------------------------------------------------- a settings file with the wrong things in it
for junk in (None, [1, 2], {"a": 1}, 5, True, "", 1e308):
    cfg = clean_config({k: junk for k in DEFAULTS})
    bad = [k for k, v in DEFAULTS.items() if isinstance(v, (str, bool)) and not isinstance(cfg[k], type(v))]
    check(not bad, f"settings all set to {junk!r}: text stays text, switches stay switches ({bad[:4]})")
done()
