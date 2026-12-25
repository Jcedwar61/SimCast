"""Claude (Anthropic) as one of SimCast's AI providers, through Anthropic's own Python SDK (the `anthropic` package).

providers.py sends every request for the "anthropic" provider here; the rest of SimCast doesn't know the
difference. Messages arrive in the chat format the other providers use ({"role": "system"|"user"|"assistant",
"content": ...}) and are turned into a Messages API request: the system messages become `system`, the turns
become `messages`.

Every request:
- asks for low effort (output_config.effort): commentary lines are short and have seconds to arrive, and on the
  newest models thinking can't be switched off, only kept light. The budget (max_tokens) is generous because
  thinking counts towards it.
- turns on Anthropic's server-side fallback (fallbacks="default", beta server-side-fallback-2026-07-01): if a
  model's safety check declines a request, the API runs it again on the model Anthropic recommends for that
  case, in the same call. Haiku models have no server-side fallback, so it's left off for them.
- checks stop_reason before reading the reply: a refusal, or a reply cut off by the budget, is raised as
  providers.OpenAIReplyError (a speakable message), never spoken as half a sentence.
An option a model doesn't take (effort or fallbacks on an older model) is dropped and the request is sent again,
and not sent to that model after that.
"""
from __future__ import annotations

import re
import sys
import threading

FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORT = "low"
NAME = "Claude"

_CLIENTS: dict = {}
_LOCK = threading.Lock()
_NO_OPTION: set = set()            # (model, option) a model has refused: not sent to it again


def client(key):
    """One client per API key, reused. The SDK retries once on its own (rate limits, overloads, network)."""
    import anthropic
    key = (key or "").strip()
    if not key:
        raise ValueError("no API key")
    with _LOCK:
        c = _CLIENTS.get(key)
        if c is None:
            c = _CLIENTS[key] = anthropic.Anthropic(api_key=key, timeout=20.0, max_retries=1)
        return c


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):                 # [{"type": "text", "text": ...}, ...]
        return "\n".join(str(p.get("text") or "") if isinstance(p, dict) else str(p) for p in content)
    return str(content or "")


def split_messages(messages):
    """(system, turns) for the Messages API. Consecutive turns from the same side are joined (the API wants them
    to alternate), the first turn is the user's, and the last is too: the reply is never pre-filled."""
    system, turns = [], []
    for m in messages or []:
        role = (m or {}).get("role")
        text = _text((m or {}).get("content")).strip()
        if not text:
            continue
        if role in ("system", "developer"):
            system.append(text)
            continue
        role = "assistant" if role == "assistant" else "user"
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n\n" + text
        else:
            turns.append({"role": role, "content": text})
    if not turns or turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "Go ahead."})
    if turns[-1]["role"] != "user":
        turns.append({"role": "user", "content": "Go on."})
    return "\n\n".join(system), turns


def budget(max_tokens):
    """Output budget: thinking counts towards it, so the reply's own length (max_tokens) gets plenty of room."""
    return min(16000, max(4096, int(max_tokens or 0) * 8))


def has_fallback(model):
    return not str(model).startswith("claude-haiku")


def request(model, messages, max_tokens):
    """The keyword arguments for client.beta.messages.create / .stream."""
    system, turns = split_messages(messages)
    kw = {"model": model, "max_tokens": budget(max_tokens), "messages": turns}
    if system:
        kw["system"] = system
    if (model, "effort") not in _NO_OPTION:
        kw["output_config"] = {"effort": EFFORT}
    if has_fallback(model) and (model, "fallbacks") not in _NO_OPTION:
        kw["betas"] = [FALLBACK_BETA]
        kw["fallbacks"] = "default"
    return kw


def _drop_refused(e, kw):
    """A bad request about an optional setting: drop it (for this model from now on). False: it wasn't one."""
    msg = str(e).lower()
    model = kw["model"]
    if "output_config" in kw and re.search(r"\beffort\b|output_config", msg):
        kw.pop("output_config")
        _NO_OPTION.add((model, "effort"))
        return True
    if "fallbacks" in kw and re.search(r"fallback|anthropic-beta|\bbeta\b", msg):
        kw.pop("fallbacks")
        kw.pop("betas", None)
        _NO_OPTION.add((model, "fallbacks"))
        return True
    return False


def _reply_text(msg):
    return "".join(getattr(b, "text", "") or "" for b in (getattr(msg, "content", None) or [])
                   if getattr(b, "type", "") == "text").strip()


def _check(msg, text):
    """The reply's text, or OpenAIReplyError for one that can't be spoken."""
    from .providers import OpenAIReplyError
    stop = getattr(msg, "stop_reason", None)
    if stop == "refusal":
        raise OpenAIReplyError(f"{NAME} declined to answer that one.")
    if stop == "max_tokens":
        raise OpenAIReplyError(f"{NAME} ran out of room for an answer. Try a shorter question or another model.")
    if not text:
        raise OpenAIReplyError(f"{NAME} sent an empty answer. Try again.")
    return text


def _meter(msg, messages, text):
    try:                                                  # for the cost estimate in Settings > AI
        from .usage import METER, estimate_tokens
        u = getattr(msg, "usage", None)
        METER.chat("anthropic", getattr(u, "input_tokens", None) or
                   sum(estimate_tokens(_text(m.get("content"))) for m in messages),
                   getattr(u, "output_tokens", None) or estimate_tokens(text))
    except Exception:
        pass


def _send(fn, kw):
    import anthropic
    while True:
        try:
            return fn(**kw)
        except anthropic.BadRequestError as e:
            if not _drop_refused(e, kw):
                raise


def chat(key, model, messages, max_tokens=300, timeout=20.0, retries=1):
    """The reply's text (raises OpenAIReplyError when there's nothing speakable, SDK errors as they come)."""
    c = client(key).with_options(timeout=timeout, max_retries=retries)
    kw = request(model, messages, max_tokens)
    msg = _send(c.beta.messages.create, kw)
    text = _reply_text(msg)
    _meter(msg, messages, text)
    return _check(msg, text)


def stream(key, model, messages, on_text, max_tokens=600, timeout=20.0, retries=1, wait=None):
    """Like chat(), with on_text(piece) called as the reply arrives; the whole reply is returned at the end. wait:
    how long it may go on without a word (it can think for minutes)."""
    import anthropic
    from .providers import Paced
    c = client(key).with_options(timeout=timeout, max_retries=retries)
    kw = request(model, messages, max_tokens)
    msg = None

    def pieces():
        with c.beta.messages.stream(**kw) as s:
            for piece in s.text_stream:
                yield piece, None
            yield "", s.get_final_message()
    while True:
        try:
            paced = Paced(NAME, pieces, wait or timeout, 2 * timeout)
            for piece, msg in paced:
                if piece:
                    paced.flowing()
                    on_text(piece)
            break
        except anthropic.BadRequestError as e:          # raised when the stream opens, before any text
            if not _drop_refused(e, kw):
                raise
    text = _reply_text(msg)
    _meter(msg, messages, text)
    return _check(msg, text)


def list_models(key, timeout=10.0):
    """[(model id, created as a timestamp)] for the models this key can use."""
    out = []
    for m in client(key).with_options(timeout=timeout).models.list():
        created = getattr(m, "created_at", None)
        try:
            created = created.timestamp() if hasattr(created, "timestamp") else float(created or 0)
        except Exception:
            created = 0
        out.append((getattr(m, "id", "") or "", created))
    return out


def transient(e):
    """Network, timeout, rate limit, overload or a server-side failure: worth trying another provider."""
    if "anthropic" not in sys.modules:                 # never used, so not its error (and it takes a second to load)
        return False
    try:
        import anthropic
    except Exception:
        return False
    if isinstance(e, (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError)):
        return True
    return isinstance(e, anthropic.APIStatusError) and (getattr(e, "status_code", 0) or 0) >= 500


def problem(e):
    """A short spoken explanation of a failure from the anthropic SDK, or None if it isn't one of its errors."""
    if "anthropic" not in sys.modules:
        return None
    try:
        import anthropic
    except Exception:
        return None
    if not isinstance(e, anthropic.APIError):
        return None
    msg = str(e).lower()
    status = getattr(e, "status_code", None)
    kind = getattr(e, "type", None) or ""
    credit = "credit balance" in msg or "billing" in msg or kind == "billing_error" or status == 402
    if isinstance(e, anthropic.AuthenticationError):
        return f"{NAME} didn't accept the API key. Check it in SimCast's Settings."
    if isinstance(e, anthropic.PermissionDeniedError):
        return f"{NAME} refused access for this key. Check the key and model in Settings."
    if isinstance(e, anthropic.NotFoundError):
        return f"{NAME} couldn't find that model. Check it in SimCast's Settings."
    if credit:
        return "The Anthropic account is out of credit. Top it up, then try again."
    if isinstance(e, anthropic.RateLimitError):
        return f"{NAME} is rate limiting us. Give it a few seconds."
    if status == 529 or kind == "overloaded_error":
        return f"{NAME} is overloaded right now. Give it a moment."
    if isinstance(e, anthropic.APIConnectionError):     # timeouts too
        return f"Can't reach {NAME} right now. Check the internet connection."
    if isinstance(e, anthropic.BadRequestError):
        return f"{NAME} rejected the request. Check the model in Settings."
    return f"The radio link to {NAME} dropped. Try again in a moment."
