"""SimCast's AI providers: Groq, OpenRouter, OpenAI, Google Gemini and DeepSeek through one client (their APIs all
speak the OpenAI chat format), and Anthropic's Claude through Anthropic's own SDK (claude.py), with fallback to
another provider that has a key, and the best model picked automatically.

Free first: Groq, Gemini and OpenRouter have a free tier (a free key, no card). With 'ai_free_first' on (the
default) they answer before any paid key does, on models the free tier includes. A free tier has small limits, so
when a model says it's had enough it's left alone for as long as it asks and the next one takes over: another free
model, another free provider, then a paid key. With only paid keys, or with the setting off, nothing changes.

The provider code comes from SimCoach (same author, same PolyForm Noncommercial licence); SimCast doesn't need SimCoach installed.
Automatic models: when a key is added, SimCast asks the provider which models the key can use (in the
background) and picks the best one for live commentary from PREFERRED. Until that answer is in, or if it can't
be asked, the first model in PREFERRED is used. A model picked by hand in Settings always wins.
Each job gets the model that suits it: reactions to a big moment have seconds to arrive, so they go to the
quickest good model; the booth's conversations are fetched ahead of time, so they go to the strongest writer
(the newest full-size model, not a lite or reasoning one).
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
from collections import OrderedDict

AUTO = "auto"

OPENAI_MODELS = ["gpt-6-luna", "gpt-6.1-terra", "gpt-5.6-luna"]


GEMINI_MODELS = ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-helium", "gemini-4-hydrogen", "gemini-3.1-pro-preview",
                 "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-latest"]


GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]


OPENROUTER_MODELS = ["openrouter/free"]            # OpenRouter's own pick of whichever free model is up


DEEPSEEK_MODELS = ["deepseek-chat", "deepseek-flash", "deepseek-v4-pro", "deepseek-reasoner"]


CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]


RETIRED_OPENAI_MODELS = ("gpt-4o", "gpt-4.1", "gpt-4-", "gpt-3.5")


AI_PROVIDERS = OrderedDict((
    ("openai", {"name": "OpenAI", "label": "OpenAI (GPT)", "base_url": None, "env": "OPENAI_API_KEY",
                "models": OPENAI_MODELS, "key_url": "https://platform.openai.com/api-keys",
                # Live commentary: light thinking, so the answer arrives while the moment is still on screen.
                "tokens": "max_completion_tokens", "extra": {"reasoning_effort": "low"}}),
    ("gemini", {"name": "Gemini", "label": "Google Gemini", "env": "GEMINI_API_KEY",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
                "models": GEMINI_MODELS, "key_url": "https://aistudio.google.com/apikey",
                # Short radio replies: keep thinking light so answers come back fast.
                "tokens": "max_tokens", "extra": {"reasoning_effort": "low"}}),
    ("deepseek", {"name": "DeepSeek", "label": "DeepSeek", "base_url": "https://api.deepseek.com",
                  "env": "DEEPSEEK_API_KEY", "models": DEEPSEEK_MODELS,
                  "key_url": "https://platform.deepseek.com/api_keys", "tokens": "max_tokens", "extra": {}}),
    # Anthropic's API isn't the OpenAI chat format: claude.py sends these requests with Anthropic's own SDK.
    ("anthropic", {"name": "Claude", "label": "Anthropic Claude", "base_url": None, "env": "ANTHROPIC_API_KEY",
                   "models": CLAUDE_MODELS, "key_url": "https://platform.claude.com/settings/keys",
                   "tokens": "max_tokens", "extra": {}}),
    ("groq", {"name": "Groq", "label": "Groq (free)", "base_url": "https://api.groq.com/openai/v1",
              "env": "GROQ_API_KEY", "models": GROQ_MODELS, "key_url": "https://console.groq.com/keys",
              "tokens": "max_completion_tokens", "extra": {"reasoning_effort": "low"}}),
    ("openrouter", {"name": "OpenRouter", "label": "OpenRouter (free models)",
                    "base_url": "https://openrouter.ai/api/v1", "env": "OPENROUTER_API_KEY",
                    "models": OPENROUTER_MODELS, "key_url": "https://openrouter.ai/keys", "tokens": "max_tokens",
                    "extra": {"reasoning": {"effort": "low", "exclude": True}}}),
))

# The free tiers, checked against each provider's own pages in December 2026. Which one goes first depends on the
# job: Groq answers in about a second, so it takes the reactions; Gemini writes better, so it takes the
# conversations and the write-ups. Using both also spreads the load over two sets of limits.
FREE_REACT = ("groq", "gemini", "openrouter")
FREE_CONVO = ("gemini", "groq", "openrouter")
FREE_MODELS = {        # best first, for each job; Gemini's Pro, Neon and Carbon models aren't on its free tier
    "groq": {"react": GROQ_MODELS, "convo": GROQ_MODELS},
    "openrouter": {"react": OPENROUTER_MODELS, "convo": OPENROUTER_MODELS},
    "gemini": {"react": ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-helium",
                         "gemini-4-hydrogen", "gemini-3.1-flash-lite"],
               "convo": ["gemini-4-hydrogen", "gemini-helium", "gemini-3.8-flash", "gemini-3.6-flash",
                         "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]},
}
ALWAYS_FREE = ("groq", "openrouter")               # only their free models are used, whatever the setting says
FREE_TRIES = 4                                     # free models of one provider tried for one request


_OPENAI_CLIENTS = {}
_NO_PARAM: set = set()        # (provider, model, option) a model has refused: not sent to it again


_OPENAI_LOCK = threading.Lock()


class OpenAIReplyError(RuntimeError):
    """The AI answered, but with nothing usable (empty, cut off, refused or filtered). The message is speakable."""


class OpenAITooSlow(OpenAIReplyError):
    """The AI is connected but the reply isn't coming in time."""


class Paced:
    """Go through items() on a thread of its own, with a limit on how long that may take: first seconds until
    flowing() is called, total seconds after that. A request's own timeout doesn't do: a provider that is busy keeps
    the line open with signs of life that never reach us, for minutes."""

    def __init__(self, name, items, first, total):
        self.name, self.t0, self.total = name, time.monotonic(), max(first, total)
        self.end = self.t0 + first
        self.q, self.dropped = queue.SimpleQueue(), False
        threading.Thread(target=self._run, args=(items,), daemon=True, name="ai-reply").start()

    def _run(self, items):
        try:
            for x in items():
                if self.dropped:
                    return
                self.q.put((x, None))
            self.q.put((None, StopIteration()))
        except BaseException as e:
            self.q.put((None, e))

    def flowing(self):
        self.end = self.t0 + self.total

    def __iter__(self):
        try:
            while True:
                try:
                    x, e = self.q.get(timeout=max(0.0, self.end - time.monotonic()))
                except queue.Empty:
                    raise OpenAITooSlow(f"{self.name} is answering too slowly.") from None
                if isinstance(e, StopIteration):
                    return
                if e is not None:
                    raise e
                yield x
        finally:
            self.dropped = True


def free_first(cfg):
    return bool((cfg or {}).get("ai_free_first", True))


def is_free(cfg, p):
    """Would this provider answer for free (on its free tier), with the model that's set? Gemini's key also works on
    a paid project, and its Pro models are paid only: one of those picked by hand counts as paid."""
    if p in ALWAYS_FREE:
        return True
    if p != "gemini" or not free_first(cfg):
        return False
    picked = ((cfg or {}).get("gemini_model") or AUTO).strip()
    return picked == AUTO or picked in FREE_MODELS["gemini"]["react"] or "flash" in picked


def ai_provider(cfg):
    """The main provider: a free one with a key (when free AI goes first), else the one picked in Settings, else
    whichever has a key."""
    cfg = cfg or {}
    if cfg.get("_main") in AI_PROVIDERS:                # chosen for this job already (convo_cfg, assist_cfg)
        return cfg["_main"]
    p = cfg.get("ai_provider") or "openai"
    p = p if p in AI_PROVIDERS else "openai"
    if free_first(cfg):
        free = next((f for f in (p,) + FREE_REACT if is_free(cfg, f) and ai_key(cfg, f)), None)
        if free:
            return free
    if ai_key(cfg, p):
        return p
    return next((x for x in AI_PROVIDERS if ai_key(cfg, x)), p)


def ai_key(cfg, provider=None):
    p = provider or ai_provider(cfg)
    return "".join(str((cfg or {}).get(f"{p}_api_key") or os.environ.get(AI_PROVIDERS[p]["env"]) or "").split())


def ai_model(cfg, provider=None):
    """The model to use: the one picked in Settings, or (the default) the best one this key can use."""
    p = provider or ai_provider(cfg)
    return _picked(cfg, p) or best_model(cfg, p)


def _picked(cfg, p):
    """The model picked by hand in Settings, or ''."""
    chosen = ((cfg or {}).get(f"{p}_model") or "").strip()
    return "" if chosen == AUTO else chosen


def model_label(p, model):
    """'Groq gpt-oss-120b': the provider and the model's own name, without its maker."""
    return f"{AI_PROVIDERS[p]['name']} {str(model).split('/')[-1]}"


# ---------------------------------------------------------------------------------------------------------------
# Who's asked, and in what order. A model that says it's rate limited, out of credit, down or gone rests for a
# while, so the next request goes straight to one that can answer.

_REST: dict = {}                # (provider, key fingerprint, model) -> (rested until, how many times in a row)
_REST_LOCK = threading.Lock()
_LAST = threading.local()       # .label: who wrote the last reply on this thread
_clock = time.monotonic


def _retry_after(e):
    """Seconds the provider asked us to wait, or None."""
    try:
        v = e.response.headers.get("retry-after")
        if v:
            return max(1.0, float(v))
    except Exception:
        pass
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?([\d.]+)s|(?:try again|retry) in ([\d.]+) ?s", str(e))
    return max(1.0, float(m.group(1) or m.group(2))) if m else None


def _down(e):
    """Is it the provider that can't be reached or doesn't get round to answering, rather than this one model?"""
    if isinstance(e, OpenAITooSlow):
        return True
    for sdk in ("openai", "anthropic"):
        m = sys.modules.get(sdk)
        if m is not None and isinstance(e, m.APIConnectionError):       # (a timeout is one too)
            return True
    return False


def _rest(cfg, p, model, e):
    """This model can't answer now: leave it alone for a while (all the provider's, when it's the provider)."""
    if _down(e):
        for m in _models_for(cfg, p):
            if m != model:
                _rest_one(cfg, p, m, e)
    _rest_one(cfg, p, model, e)


def _rest_one(cfg, p, model, e):
    k = (p, _fp(ai_key(cfg, p)), model)
    with _REST_LOCK:
        n = _REST.get(k, (0, 0))[1] + 1
        wait = _retry_after(e)
        if wait is None:
            wait = 600.0 if _out_of_credit(e) or _status(e) in (401, 403, 404) else min(900.0, 30.0 * 2 ** min(n, 5))
        _REST[k] = (_clock() + min(wait, 3600.0), n)


def _answered(cfg, p, model):
    with _REST_LOCK:
        _REST.pop((p, _fp(ai_key(cfg, p)), model), None)
    _LAST.label = model_label(p, model)


def last_label():
    """'Gemini gemini-3.8-flash': who wrote the last reply on this thread ('' before the first)."""
    return getattr(_LAST, "label", "")


def _models_for(cfg, p):
    """The models to try with this provider: one, or (on a free tier) a few, since each has its own limits."""
    picked = _picked(cfg, p)
    if picked:
        return [picked]
    if is_free(cfg, p):
        return free_models(cfg, p, (cfg or {}).get("_purpose"))[:FREE_TRIES]
    return [best_model(cfg, p)]


def route(cfg):
    """[(provider, model)] to try for a request, in order: the main provider, then (with 'ai_fallback' on) the
    others that have a key, free ones first when that's the setting. Resting models are left out, unless nothing
    else is left: then the one that's ready soonest."""
    order = [ai_provider(cfg)]
    if cfg.get("ai_fallback", True):
        free = [p for p in (FREE_CONVO if cfg.get("_purpose") == "convo" else FREE_REACT) if is_free(cfg, p)]
        rest = [p for p in AI_PROVIDERS if p not in free]
        pick = cfg.get("ai_provider")
        rest.sort(key=lambda p: p != pick)               # the paid one picked in Settings before the other paid ones
        for p in (free + rest if free_first(cfg) else rest + free):
            if p not in order and ai_key(cfg, p):
                order.append(p)
    every = [(p, m) for p in order for m in _models_for(cfg, p)]
    now = _clock()
    with _REST_LOCK:
        until = {pm: _REST.get((pm[0], _fp(ai_key(cfg, pm[0])), pm[1]), (0, 0))[0] for pm in every}
    awake = [pm for pm in every if until[pm] <= now]
    return awake or [min(every, key=lambda pm: until[pm])]


def ai_label(cfg, provider=None):
    """'Gemini gemini-3.6-flash': who answers, for the window."""
    p = provider or ai_provider(cfg)
    return model_label(p, ai_model(cfg, p))


def openai_client(key, base_url=None):
    """One client per (API key, endpoint), reused (each new client opens its own connection pool)."""
    import openai
    key = (key or "").strip()
    if not key:
        raise ValueError("no API key")
    with _OPENAI_LOCK:
        c = _OPENAI_CLIENTS.get((key, base_url))
        if c is None:
            c = _OPENAI_CLIENTS[(key, base_url)] = openai.OpenAI(api_key=key, base_url=base_url, timeout=20.0,
                                                                 max_retries=1)
        return c


_RE_UNSUPPORTED_MCT = re.compile(
    r"(?:unsupported|unknown|unrecognized)\s+(?:parameter|request argument)[^:]*:\s*['\"]?max_completion_tokens\b"
    r"|['\"]?max_completion_tokens['\"]?\s+(?:is\s+)?not\s+supported", re.IGNORECASE)


def _mct_unsupported(exc):
    """True only when the model rejects the max_completion_tokens parameter itself (older models want max_tokens),
    not for any other bad request that merely mentions it (a bad value, a context-length error...)."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error") if isinstance(body.get("error"), dict) else body
        if err.get("param") == "max_completion_tokens" and err.get("code") in ("unsupported_parameter", "unknown_parameter"):
            return True
        text = str(err.get("message") or exc)
    else:
        text = str(exc)
    return bool(_RE_UNSUPPORTED_MCT.search(text))


_RE_THINK = re.compile(r"^\s*<think>.*?(?:</think>|\Z)\s*", re.DOTALL)


def _no_think(text):
    """An open model's reply without the thinking some of them put in front of it."""
    return _RE_THINK.sub("", text or "").strip()


def _drop_refused(e, extra, provider, model):
    """A bad request about an optional tuning parameter: drop it (for this model from now on). False: it wasn't."""
    bad = next((k for k in extra if re.search(rf"\b{re.escape(k)}\b", str(e))), None)
    if bad is None:
        return False
    extra.pop(bad)
    _NO_PARAM.add((provider, model, bad))
    return True


def openai_chat(key, model, messages, max_tokens=300, timeout=20.0, provider="openai", retries=1):
    """Chat completion text from any provider in AI_PROVIDERS. max_completion_tokens counts a reasoning model's
    thinking too, so a small budget can come back empty or cut off: that is retried once with a bigger budget,
    then raised as OpenAIReplyError (never returned as '' or as half a sentence to be spoken)."""
    if provider == "anthropic":
        from . import claude
        return claude.chat(key, model, messages, max_tokens=max_tokens, timeout=timeout, retries=retries)
    import openai
    spec = AI_PROVIDERS.get(provider) or AI_PROVIDERS["openai"]
    name = spec["name"]
    client = openai_client(key, spec["base_url"]).with_options(timeout=timeout, max_retries=retries)
    kw = {"model": model, "messages": messages}
    extra = {k: v for k, v in spec["extra"].items() if (provider, model, k) not in _NO_PARAM}
    param = [spec["tokens"]]

    def request(budget):
        while True:
            try:
                # Provider-specific options go in the JSON body, so an older openai package never rejects them.
                return client.chat.completions.create(**kw, **{param[0]: budget}, **({"extra_body": extra} if extra else {}))
            except openai.BadRequestError as e:
                if param[0] == "max_completion_tokens" and _mct_unsupported(e):
                    param[0] = "max_tokens"
                    continue
                if not _drop_refused(e, extra, provider, model):
                    raise

    budgets = (max_tokens, max(1024, max_tokens * 4))
    for attempt, budget in enumerate(budgets):
        r = request(budget)
        if not r.choices:
            raise OpenAIReplyError(f"{name} sent back nothing. Try again.")
        choice = r.choices[0]
        msg = choice.message
        if getattr(msg, "refusal", None):
            raise OpenAIReplyError(f"{name} declined to answer that one.")
        if choice.finish_reason == "content_filter":
            raise OpenAIReplyError(f"{name} filtered that answer. Try asking it another way.")
        text = _no_think(msg.content)
        try:                                                  # for the cost estimate in Settings > AI
            from .usage import METER, estimate_tokens
            u = getattr(r, "usage", None)
            METER.chat(provider, getattr(u, "prompt_tokens", None) or
                       sum(estimate_tokens(m.get("content")) for m in messages),
                       getattr(u, "completion_tokens", None) or estimate_tokens(text))
        except Exception:
            pass
        cut = choice.finish_reason == "length"
        if text and not cut:
            return text
        if attempt == 0:
            continue
        raise OpenAIReplyError(f"{name} ran out of room for an answer. Try a shorter question or another model."
                               if cut else f"{name} sent an empty answer. Try again.")


def _status(e):
    return getattr(e, "status_code", None)


def _out_of_credit(e):
    """The account has no money left: every provider says it differently (402, or 400/429 with the reason in words)."""
    if _status(e) == 402:
        return True
    msg = str(e).lower()
    return _status(e) in (400, 403, 429) and any(x in msg for x in ("credit balance", "insufficient balance", "insufficient_quota",
                                                                    "billing_error", "billing_hard_limit"))


def _ai_transient(e):
    """A failure worth retrying on another provider: network, timeout, rate limit, no credit or a server-side error."""
    from . import claude
    if _out_of_credit(e) or claude.transient(e) or isinstance(e, OpenAITooSlow):
        return True
    try:
        import openai
    except Exception:
        return False
    return isinstance(e, (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError))


def _moves_on(e, free):
    """Should the next model or provider be asked? A free model gets less patience: whatever it trips over (too long
    a request for its limits, a model that's been withdrawn, an empty answer, a bad key), another one can answer."""
    return _ai_transient(e) or (free and (isinstance(e, OpenAIReplyError) or _status(e) in (400, 401, 403, 404, 413)))


def _ask(cfg, one, timeout):
    """Try route(cfg) in turn: one(provider, model, timeout, retries, wait) -> reply, wait being how long it may go
    on without a word. The whole search gets twice the time one request does: past that the moment has gone. A
    provider that can't be reached isn't asked again for its other models. A failure carries .ai_provider (who
    failed last), so the explanation names the right one."""
    todo, end = route(cfg), _clock() + 2 * timeout
    while todo:
        p, model = todo.pop(0)
        free, last = is_free(cfg, p), not todo
        try:
            left = max(2.0, min(timeout, end - _clock()))
            # with someone else to ask, don't ask twice, nor wait as long
            text = one(p, model, left, 0 if free or not last else 1, max(left, end - _clock()) if last else left)
            _answered(cfg, p, model)
            return text
        except Exception as e:
            try:
                e.ai_provider = p
            except Exception:
                pass
            if not _moves_on(e, free):
                raise
            _rest(cfg, p, model, e)
            if _down(e):
                todo = [pm for pm in todo if pm[0] != p]
            if not todo or _clock() > end - 1.0 or getattr(e, "ai_partial", False):
                raise


def ai_chat_ex(cfg, messages, max_tokens=300, timeout=20.0):
    """(reply, 'Provider model') from the main provider. With 'ai_fallback' on, a network, rate-limit, credit or
    server failure moves on to the other providers that have a key, so the booth keeps talking."""
    def one(p, model, left, retries, wait):
        for text in Paced(AI_PROVIDERS[p]["name"], lambda: [openai_chat(
                ai_key(cfg, p), model, messages, max_tokens=max_tokens, timeout=left, provider=p, retries=retries)],
                          wait + 1.0, wait + 1.0):       # (its own timeout first: that says more)
            return text
    return _ask(cfg, one, timeout), last_label()


def ai_chat(cfg, messages, max_tokens=300, timeout=20.0):
    return ai_chat_ex(cfg, messages, max_tokens, timeout)[0]


def ai_chat_stream(cfg, messages, on_text, max_tokens=300, timeout=20.0):
    """Like ai_chat, but the reply is streamed: on_text(piece) is called as it arrives, and the whole reply is
    returned at the end. If a provider fails before anything has arrived, the next is asked; if streaming itself is
    what doesn't work, the ordinary request is used instead."""
    got, end = [], _clock() + 2 * timeout

    def emit(piece):
        got.append(piece)
        on_text(piece)

    def one(p, model, left, retries, wait):
        try:
            if p == "anthropic":
                from . import claude
                return claude.stream(ai_key(cfg, p), model, messages, emit, max(max_tokens, 600), left, retries, wait)
            return _openai_stream(cfg, p, model, messages, emit, max_tokens, left, retries, wait)
        except Exception as e:
            if got:
                e.ai_partial = True                  # half a reply already went out: don't ask again
            raise
    try:
        return _ask(cfg, one, timeout)
    except Exception as e:
        left = end - _clock()
        if got or _ai_transient(e) or left < 2.0:
            raise
        text = ai_chat(cfg, messages, max_tokens, min(timeout, left / 2))
        on_text(text)
        return text


def _openai_stream(cfg, p, model, messages, emit, max_tokens, timeout, retries=1, wait=None):
    import openai
    spec = AI_PROVIDERS[p]
    client = openai_client(ai_key(cfg, p), spec["base_url"]).with_options(timeout=timeout, max_retries=retries)
    # stream_options: the last piece carries the token count, for the cost estimate
    extra = {k: v for k, v in dict(spec["extra"], stream_options={"include_usage": True}).items()
             if (p, model, k) not in _NO_PARAM}
    kw = {"model": model, "messages": messages, "stream": True, spec["tokens"]: max(max_tokens, 600)}

    def chunks():
        while True:
            try:
                stream = client.chat.completions.create(**kw, **({"extra_body": extra} if extra else {}))
                break
            except openai.BadRequestError as e:
                if "max_completion_tokens" in kw and _mct_unsupported(e):
                    kw["max_tokens"] = kw.pop("max_completion_tokens")
                elif not _drop_refused(e, extra, p, model):
                    raise
        try:
            yield from stream
        finally:
            getattr(stream, "close", lambda: None)()
    got, usage, held = [], None, ""
    thinking = None                                       # None: not known yet, True: inside <think>, False: the reply
    paced = Paced(spec["name"], chunks, wait or timeout, 2 * timeout)
    for chunk in paced:
        usage = getattr(chunk, "usage", None) or usage
        if not chunk.choices:
            continue
        piece = getattr(chunk.choices[0].delta, "content", None)
        if not piece:
            continue
        if thinking is not False:
            held += piece
            lead = held.lstrip()
            if thinking is None and not "<think>".startswith(lead[:7]):
                thinking, piece = False, held
            elif lead.startswith("<think>") and "</think>" in lead:
                thinking, piece = False, lead.split("</think>", 1)[1]
            else:
                thinking = True if lead.startswith("<think>") else None
                continue
            if not piece:
                continue
        paced.flowing()
        got.append(piece)
        emit(piece)
    text = "".join(got).strip()
    if text:
        try:
            from .usage import METER, estimate_tokens
            METER.chat(p, getattr(usage, "prompt_tokens", None) or sum(estimate_tokens(m.get("content")) for m in messages),
                       getattr(usage, "completion_tokens", None) or estimate_tokens(text))
        except Exception:
            pass
        return text
    raise OpenAIReplyError(f"{spec['name']} sent an empty answer.")


CONVO_CHOICES = ("auto", "same") + tuple(AI_PROVIDERS)
CONVO_ORDER = ("deepseek", "gemini", "openai", "anthropic", "groq", "openrouter")   # Automatic: the first of these with a key,
#                                                    after the main one (free ones first, when that's the setting)


def convo_provider(cfg):
    """Who writes the booth's conversations (the quiet spells and the chat that runs on from them): a second
    provider working alongside the main one, so reactions and conversation are written at the same time.
    'same' or no other key: the main provider."""
    primary = ai_provider(cfg)
    pick = (cfg or {}).get("ai_convo") or "auto"
    if pick in AI_PROVIDERS:
        return pick if ai_key(cfg, pick) else primary
    if pick == "auto":
        if free_first(cfg):
            free = [p for p in FREE_CONVO if is_free(cfg, p) and ai_key(cfg, p)]
            if free:
                return next((p for p in free if p != primary), free[0])
        return next((p for p in CONVO_ORDER if p != primary and ai_key(cfg, p)), primary)
    return primary


def convo_cfg(cfg):
    """The settings as the conversation booth sees them: its provider first, fallback as set."""
    return dict(cfg, _main=convo_provider(cfg))


def convo_chat(cfg, messages, max_tokens=300, timeout=20.0):
    return ai_chat_ex(convo_cfg(cfg), messages, max_tokens, timeout)[0]


def convo_label(cfg):
    return ai_label(dict(convo_cfg(cfg), _purpose="convo"))


def openai_problem(e, provider="openai"):
    """A short spoken explanation of an AI failure (the key test strips ' Check it in SimCast's Settings.')."""
    if isinstance(e, OpenAIReplyError):
        return str(e)
    provider = getattr(e, "ai_provider", None) or provider
    name = (AI_PROVIDERS.get(provider) or AI_PROVIDERS["openai"])["name"]
    msg = str(e).lower()
    if _status(e) == 429 and (provider in ALWAYS_FREE or (provider == "gemini" and "free" in msg)):
        return f"{name}'s free limit is used up for now. It comes back by itself."
    if isinstance(e, ValueError) and "api key" in msg:
        return f"There's no {name} API key. Check it in SimCast's Settings."
    from . import claude
    said = claude.problem(e)
    if said:
        return said
    if isinstance(e, ImportError):
        pkg = getattr(e, "name", None) or ("anthropic" if provider == "anthropic" else "openai")
        return f"The {pkg} package isn't installed. Run the setup again."
    try:
        import openai
    except Exception:
        return "The OpenAI package isn't installed. Run the setup again."
    if isinstance(e, openai.AuthenticationError):
        return f"{name} didn't accept the API key. Check it in SimCast's Settings."
    if isinstance(e, openai.PermissionDeniedError):
        return f"{name} refused access for this key. Check the key and model in Settings."
    if isinstance(e, openai.NotFoundError):
        return f"{name} couldn't find that model. Check it in SimCast's Settings."
    if isinstance(e, openai.RateLimitError):
        if _out_of_credit(e) or "quota" in msg or "billing" in msg or "balance" in msg:
            return f"The {name} account is out of credit. Top it up, then try again."
        return f"{name} is rate limiting us. Give it a few seconds."
    if isinstance(e, openai.APIStatusError) and _out_of_credit(e):
        return f"The {name} account is out of credit. Top it up, then try again."
    if isinstance(e, openai.APIConnectionError):
        return f"Can't reach {name} right now. Check the internet connection."
    if isinstance(e, openai.BadRequestError):
        if provider == "gemini" and "api key" in msg:
            return f"{name} didn't accept the API key. Check it in SimCast's Settings."
        return f"{name} rejected the request. Check the model in Settings."
    return f"The radio link to {name} dropped. Try again in a moment."


def _json_reply(raw):
    """A JSON object from a model reply: the whole reply, a fenced block, or the {...} inside some prose."""
    if not raw:
        return None
    j = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE).strip()
    for cand in (j, j[j.find("{"):j.rfind("}") + 1] if "{" in j else ""):
        if cand.startswith("{") and cand.endswith("}"):
            try:
                d = json.loads(cand)
            except Exception:
                continue
            if isinstance(d, dict):
                return d
    return None


# ---------------------------------------------------------------------------------------------------------------
# Automatic model choice

PREFERRED = {
    # Best first. Live commentary wants a fast reply (a reaction is only worth saying within seconds) that still
    # writes naturally, so quick models lead and slow reasoning models come last.
    "openai": OPENAI_MODELS,
    "gemini": GEMINI_MODELS,
    "deepseek": ["deepseek-chat", "deepseek-flash", "deepseek-v4-pro", "deepseek-reasoner"],
    # Opus 5.5 at low effort for everything; Sonnet and Haiku are quicker and cheaper, picked by hand in Settings.
    "anthropic": CLAUDE_MODELS,
    "groq": GROQ_MODELS,
    "openrouter": OPENROUTER_MODELS,
}
TTS_FALLBACK = "gpt-4o-mini-tts"
_NOT_CHAT = ("tts", "audio", "realtime", "transcribe", "whisper", "image", "dall-e", "embedding", "moderation",
             "search", "computer-use", "codex", "instruct", "davinci", "babbage", "sora")
_NOT_OPEN_CHAT = ("guard", "safety", "compound", "orpheus", "coder", "-vl", "ocr", "rerank", "content-")   # open models that don't chat
# OpenAI's -pro models (gpt-5.5-pro, gpt-5.4-pro-2026-03-05, ...) answer only on the Responses API: chat completions
# gets "404 This is not a chat model". Left in, the conversation ranking (which favours "pro") picked one every time.
_OPENAI_NOT_CHAT = re.compile(r"-pro(?:-\d{4}-\d{2}-\d{2})?$")
_DETECTED: dict = {}          # (provider, key fingerprint) -> {"chat": [...], "tts": [...], "t": time}
_DETECT_LOCK = threading.Lock()
_DETECTING: set = set()


def _fp(key):
    return hashlib.sha256((key or "").encode()).hexdigest()[:16]


def _usable_chat(provider, ids_created):
    """Chat models in the provider's list, best first: the PREFERRED ones in their order, then (for a model newer
    than this list) other chat models of the same family, newest first."""
    ids = {i for i, _ in ids_created}
    pref = [m for m in PREFERRED.get(provider, []) if m in ids]
    fam = {"openai": "gpt-", "gemini": "gemini-", "deepseek": "deepseek-", "anthropic": "claude-"}.get(provider, "")
    if provider in ALWAYS_FREE:                             # models from many makers: 'openai/gpt-oss-120b'
        others = sorted(((c or 0, i) for i, c in ids_created
                         if i not in pref and (provider != "openrouter" or i.endswith(":free"))
                         and not any(x in i for x in _NOT_CHAT + _NOT_OPEN_CHAT)), reverse=True)
        return (OPENROUTER_MODELS if provider == "openrouter" else pref) + [i for _, i in others]
    others = sorted(((c or 0, i) for i, c in ids_created
                     if i.startswith(fam) and i not in pref and not any(x in i for x in _NOT_CHAT)
                     and not any(i.startswith(r) for r in RETIRED_OPENAI_MODELS)
                     and not (provider == "openai" and _OPENAI_NOT_CHAT.search(i))), reverse=True)
    return pref + [i for _, i in others]


def detect_models(cfg, provider=None, timeout=10.0, log=None):
    """Ask the provider which models this key can use (blocking: call it from a background thread)."""
    p = provider or ai_provider(cfg)
    key = ai_key(cfg, p)
    if not key:
        return None
    try:
        if p == "anthropic":
            from . import claude
            ids_created = claude.list_models(key, timeout)
        else:
            spec = AI_PROVIDERS[p]
            client = openai_client(key, spec["base_url"]).with_options(timeout=timeout)
            items = list(client.models.list())
            # Gemini says 'models/gemini-...'; on Groq and OpenRouter the maker is part of the name
            ids_created = [(i if p in ALWAYS_FREE else i.split("/")[-1], getattr(m, "created", 0))
                           for m in items for i in [getattr(m, "id", "") or ""]]
        tts = [i for _, i in sorted(((c or 0, i) for i, c in ids_created if "tts" in i), reverse=True)]
        found = {"chat": _usable_chat(p, ids_created), "tts": tts, "t": time.time()}
        with _DETECT_LOCK:
            _DETECTED[(p, _fp(key))] = found
        if log:
            log(f"{AI_PROVIDERS[p]['name']}: best model {found['chat'][0] if found['chat'] else '(none found)'}")
        return found
    except Exception as e:
        if log:
            log(f"{AI_PROVIDERS[p]['name']}: couldn't list the models ({type(e).__name__}); using {PREFERRED[p][0]}")
        return None


def detect_in_background(cfg, log=None):
    """detect_models() for every provider with a key, once per key, without blocking the caller."""
    for p in AI_PROVIDERS:
        key = ai_key(cfg, p)
        if not key:
            continue
        k = (p, _fp(key))
        with _DETECT_LOCK:
            if k in _DETECTED or k in _DETECTING:
                continue
            _DETECTING.add(k)

        def run(p=p, k=k):
            try:
                detect_models(cfg, p, log=log)
            finally:
                with _DETECT_LOCK:
                    _DETECTING.discard(k)
        threading.Thread(target=run, daemon=True, name=f"models-{p}").start()


def detected(cfg, provider):
    with _DETECT_LOCK:
        return _DETECTED.get((provider, _fp(ai_key(cfg, provider))))


def _version(m):
    v = re.search(r"(\d+(?:\.\d+)?)", m)
    return float(v.group(1)) if v else 0.0


def rank_for(models, purpose):
    """The models best first for a job. 'react' keeps the speed-first order. 'convo' wants the best writer:
    full-size models over lite/mini/nano/flash ones, the newest version first, and reasoning models last
    (they think for longer than a conversation can wait)."""
    models = list(models)
    if purpose != "convo":
        return models

    def penalty(m):
        m = m.lower()
        p = 0
        if any(x in m for x in ("lite", "nano", "mini", "haiku")):
            p += 2
        if "sonnet" in m:
            p += 1
        if "flash" in m:
            p += 1
        if "reasoner" in m or re.match(r"o\d", m):
            p += 4
        if "pro" in m:
            p -= 1
        return p
    return sorted(models, key=lambda m: (penalty(m), -_version(m), models.index(m)))


def free_models(cfg, provider, purpose=None):
    """The provider's free models, best first for the job, as far as this key can use them."""
    known = FREE_MODELS[provider]["convo" if purpose == "convo" else "react"]
    d = detected(cfg, provider)
    if not d or not d["chat"]:
        return list(known)
    have = [m for m in known if m in d["chat"]]
    if provider in ALWAYS_FREE:
        have += [m for m in d["chat"] if m not in have]
    return have or [m for m in d["chat"] if "flash" in m] or list(known)      # Gemini's newer Flash models


def best_model(cfg, provider, purpose=None):
    purpose = purpose or (cfg or {}).get("_purpose") or "react"
    if is_free(dict(cfg or {}, gemini_model=AUTO), provider):
        return free_models(cfg, provider, purpose)[0]
    d = detected(cfg, provider)
    if d and d["chat"]:
        return rank_for(d["chat"], purpose)[0]
    return rank_for(PREFERRED.get(provider, OPENAI_MODELS), purpose)[0]


def model_choices(cfg, provider):
    """What Settings offers: the models this key can use (when known), else the PREFERRED list."""
    d = detected(cfg, provider)
    return (d["chat"] if d and d["chat"] else list(PREFERRED.get(provider, [])))[:12]


def tts_model(cfg):
    """OpenAI speech model: picked in Settings, else the newest one the key can use."""
    chosen = ((cfg or {}).get("openai_tts_model") or "").strip()
    if chosen and chosen != AUTO:
        return chosen
    d = detected(cfg, "openai")
    return d["tts"][0] if d and d["tts"] else TTS_FALLBACK


def import_simcoach_keys():
    """AI keys and provider from SimCoach's settings, if SimCoach is on this PC (only when the user asks)."""
    path = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SimCoach", "config.json")
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        return {}
    out = {k: d[k] for k in ("openai_api_key", "gemini_api_key", "deepseek_api_key", "anthropic_api_key") if (d.get(k) or "").strip()}
    if d.get("ai_provider") in AI_PROVIDERS:
        out["ai_provider"] = d["ai_provider"]
    return out
