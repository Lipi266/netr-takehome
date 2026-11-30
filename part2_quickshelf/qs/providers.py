"""Two small adapters around the ask-box's tool loop. Each translates one model API's message format;
the rules (tools only, trace, no-tool answers thrown away, step cap) live once, in qs/ask.py.

  QS_PROVIDER=anthropic (default)  ANTHROPIC_API_KEY; QS_MODEL (default claude-opus-5-5)
  QS_PROVIDER=openai               any OpenAI-compatible chat-completions API (Venice, OpenAI, OpenRouter,
                                   a local server...): QS_BASE_URL, QS_API_KEY, QS_MODEL; QS_EFFORT optional
If QS_PROVIDER isn't set, QS_BASE_URL being set means openai, otherwise anthropic.

A Turn is what the loop needs from one model response:
  stop   tool_use | end | refusal | max_tokens | pause
  text   visible answer text (if any)
  calls  [Call(id, name, args)], args=None when the model sent arguments that aren't valid JSON
"""
import json, os, re, time, urllib.error, urllib.request
from collections import namedtuple
from . import tools

Turn = namedtuple("Turn", "stop text calls usage model")
Call = namedtuple("Call", "id name args")


class ProviderError(Exception):
    """A failure talking to the model API, already worded for the person asking. fatal=True means the
    setup is wrong (key, model, URL): retrying other questions won't help."""

    def __init__(self, msg, fatal=False):
        super().__init__(msg)
        self.fatal = fatal


def _masked(text):
    """The API's error text, safe to paste: anything long enough to be a key is hidden."""
    return re.sub(r"[A-Za-z0-9_\-\.]{20,}", "***", " ".join(text.split()))[:240]


def provider_name():
    p = os.environ.get("QS_PROVIDER", "").strip().lower()
    return p or ("openai" if os.environ.get("QS_BASE_URL") else "anthropic")


def make():
    return OpenAICompatible() if provider_name() == "openai" else Anthropic()


# ---------------------------------------------------------------- Anthropic (Messages API, SDK)
class Anthropic:
    """Deliberately the basics only (model, max_tokens, system, tools, messages): this path has only been
    tested against a fake model, so nothing that could break on a reviewer's key or SDK version is sent
    (no beta fallbacks, no thinking/effort settings, no strict schemas; tool arguments are checked in
    qs/tools.call instead)."""
    name = "anthropic"

    def __init__(self):
        self.model = os.environ.get("QS_MODEL", "claude-opus-5-5")

    def available(self):
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False, "The ask-box needs the Anthropic SDK: run  pip install anthropic  and restart the server."
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            return False, ("The ask-box needs an API key: set ANTHROPIC_API_KEY, or use any OpenAI-compatible API with "
                           "QS_PROVIDER=openai, QS_BASE_URL, QS_API_KEY and QS_MODEL. Restart the server after. "
                           "Everything else on the page works without it.")
        return True, None

    def start(self, system, question):
        import anthropic
        self.client = anthropic.Anthropic()
        self.system = system
        return [{"role": "user", "content": question}]

    def _create(self, messages):
        return self.client.messages.create(
            model=self.model, max_tokens=16000, system=self.system, messages=messages,
            tools=[{"name": n, "description": d, "input_schema": s} for n, d, s in tools.SPECS])

    def step(self, messages):
        import anthropic
        try:
            r = self._create(messages)
        except anthropic.AuthenticationError:
            raise ProviderError("The API key was rejected. Check ANTHROPIC_API_KEY.", fatal=True)
        except anthropic.PermissionDeniedError:
            raise ProviderError(f"This API key can't use {self.model}. Set QS_MODEL to a model it can use.", fatal=True)
        except anthropic.NotFoundError:
            raise ProviderError(f"Model {self.model} wasn't found. Check QS_MODEL.", fatal=True)
        except anthropic.RateLimitError:
            raise ProviderError("Rate limited by the API; try again in a minute.")
        except anthropic.BadRequestError as e:
            raise ProviderError(f"The API rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise ProviderError(f"The API returned an error ({e.status_code}); try again shortly.")
        except anthropic.APIConnectionError:
            raise ProviderError("Couldn't reach the Anthropic API (network).", fatal=True)
        self._last = r.content
        stop = {"tool_use": "tool_use", "refusal": "refusal", "max_tokens": "max_tokens",
                "pause_turn": "pause"}.get(r.stop_reason, "end")
        calls = [Call(b.id, b.name, b.input) for b in r.content if b.type == "tool_use"]
        text = "".join(b.text for b in r.content if b.type == "text").strip()
        return Turn("tool_use" if calls and stop == "end" else stop, text, calls,
                    (r.usage.input_tokens, r.usage.output_tokens), r.model)

    def add_assistant(self, messages, turn):
        messages.append({"role": "assistant", "content": self._last})   # as returned: keeps thinking blocks

    def add_tool_results(self, messages, results):
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": content, **({"is_error": True} if err else {})}
            for c, content, err in results]})                          # all results in ONE message

    def add_user_text(self, messages, text):
        messages.append({"role": "user", "content": text})


# ---------------------------------------------------------------- OpenAI-compatible (chat completions, stdlib)
class OpenAICompatible:
    name = "openai"

    def __init__(self):
        self.base = os.environ.get("QS_BASE_URL", "").rstrip("/")
        self.key = os.environ.get("QS_API_KEY", "")
        self.model = os.environ.get("QS_MODEL", "")
        self.effort = os.environ.get("QS_EFFORT")          # sent only if set: not every model supports it
        self.strict = os.environ.get("QS_STRICT", "1") != "0"

    def available(self):
        missing = [v for v, x in (("QS_BASE_URL", self.base), ("QS_API_KEY", self.key), ("QS_MODEL", self.model)) if not x]
        if missing:
            return False, (f"QS_PROVIDER=openai needs {', '.join(missing)} (e.g. QS_BASE_URL=https://api.venice.ai/api/v1). "
                           "Restart the server after setting them. Everything else on the page works without it.")
        return True, None

    def start(self, system, question):
        return [{"role": "system", "content": system}, {"role": "user", "content": question}]

    def _post(self, body):
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                detail = _masked(e.read().decode("utf-8", "replace"))
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                msg = {401: f"The API key was rejected by {self.base}. Check QS_API_KEY.",
                       402: "The account has no credit left for this request.",
                       403: f"This key can't use {self.model}. Check QS_MODEL.",
                       404: f"Model {self.model} or the endpoint wasn't found. Check QS_MODEL and QS_BASE_URL.",
                       429: "Rate limited by the API; try again in a minute."}.get(e.code, "The API returned an error.")
                raise ProviderError(f"{msg} (HTTP {e.code}: {detail})", fatal=e.code in (401, 402, 403, 404))
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt < 2:
                    time.sleep(2)
                    continue
                raise ProviderError(f"Couldn't reach {self.base} ({getattr(e, 'reason', e)}).", fatal=True)
            except ValueError:
                raise ProviderError("The API's response wasn't JSON.")

    def step(self, messages):
        body = {"model": self.model, "messages": messages, "max_tokens": 16000,
                "tools": [{"type": "function", "function": {"name": n, "description": d, "parameters": s,
                                                            **({"strict": True} if self.strict else {})}}
                          for n, d, s in tools.SPECS]}
        if self.effort:
            body["reasoning_effort"] = self.effort
        if "venice.ai" in self.base:
            # Venice adds its own system prompt unless told not to (only our rules should apply), and
            # reasoning models (e.g. GLM) could otherwise leave <think> blocks in the answer text.
            body["venice_parameters"] = {"include_venice_system_prompt": False, "strip_thinking_response": True}
        r = self._post(body)
        try:
            ch = r["choices"][0]
            msg, finish = ch["message"], ch.get("finish_reason")
        except (KeyError, IndexError, TypeError):
            raise ProviderError(f"Unexpected response from the API: {json.dumps(r)[:200]}")
        calls = []
        for tc in msg.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                args = None                                  # the loop answers with an error the model can fix
            calls.append(Call(tc["id"], tc["function"]["name"], args))
        self._last = {"role": "assistant", "content": msg.get("content"),
                      **({"tool_calls": msg["tool_calls"]} if msg.get("tool_calls") else {})}
        stop = "tool_use" if calls else {"length": "max_tokens", "content_filter": "refusal"}.get(finish, "end")
        u = r.get("usage") or {}
        return Turn(stop, (msg.get("content") or "").strip(), calls,
                    (u.get("prompt_tokens", 0), u.get("completion_tokens", 0)), r.get("model", self.model))

    def add_assistant(self, messages, turn):
        messages.append(self._last)

    def add_tool_results(self, messages, results):
        for c, content, err in results:                      # one role=tool message per call, as the format requires
            messages.append({"role": "tool", "tool_call_id": c.id, "content": content})

    def add_user_text(self, messages, text):
        messages.append({"role": "user", "content": text})
