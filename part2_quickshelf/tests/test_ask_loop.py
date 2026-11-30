#!/usr/bin/env python3
"""The ask loop with a scripted fake model, for BOTH providers: no API key, no network.

    python3 tests/test_ask_loop.py

The same scenarios run through the Anthropic adapter and the OpenAI-compatible adapter (Venice URL):
tool calls run against the real database and land in the trace; several calls in one turn are all
answered; an answer given without any tool call is rejected; a 'not tracked' tool error reaches the
model as an error; refusals and runaway loops stop cleanly; the answer page renders. OpenAI-only:
arguments that aren't valid JSON come back to the model as an error, and the Venice switch that
turns off Venice's own system prompt is sent.
"""
import copy, json, os, sys
from types import SimpleNamespace as NS
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from qs import ask, providers
from qs.db import DB
from qs.page import render_answer

DBX = DB(os.path.join(HERE, "data", "quickshelf.db"))
SHARE_ARGS = {"start_day": "2026-11-08", "end_day": "2026-11-14", "brand": None, "city": None, "store": None,
              "keyword": "protein bar"}
MUMBAI = {"start_day": "2026-11-14", "end_day": "2026-11-14", "brand": None, "city": "Mumbai", "store": None, "keyword": None}


class AnthropicFake:
    env = {"QS_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "test-not-used"}
    usage = NS(input_tokens=100, output_tokens=20)

    def tools(self, *calls):
        return NS(stop_reason="tool_use", usage=self.usage, model="fake",
                  content=[NS(type="tool_use", id=f"t{i}", name=n, input=a) for i, (n, a) in enumerate(calls)])

    def text(self, s):
        return NS(stop_reason="end_turn", usage=self.usage, model="fake", content=[NS(type="text", text=s)])

    def refusal(self):
        return NS(stop_reason="refusal", usage=self.usage, model="fake", content=[])

    def install(self, script, sent):
        def fake(self_, messages):
            sent.append(copy.copy(messages))
            return script.pop(0)
        providers.Anthropic._create = fake

    def results_message(self, sent_msgs):          # last request's last message = the tool results
        return [sent_msgs[-1][-1]]

    def is_error_result(self, msg):
        return msg["content"][0].get("is_error") is True


class OpenAIFake:
    env = {"QS_PROVIDER": "openai", "QS_BASE_URL": "https://api.venice.ai/api/v1", "QS_API_KEY": "test-not-used",
           "QS_MODEL": "claude-opus-5-5"}

    def _r(self, msg, finish):
        return {"model": "fake", "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                "choices": [{"message": msg, "finish_reason": finish}]}

    def tools(self, *calls, raw=None):
        return self._r({"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": raw if raw is not None else json.dumps(a)}}
            for i, (n, a) in enumerate(calls)]}, "tool_calls")

    def text(self, s):
        return self._r({"role": "assistant", "content": s}, "stop")

    def refusal(self):
        return self._r({"role": "assistant", "content": ""}, "content_filter")

    def install(self, script, sent):
        def fake(self_, body):
            sent.append(copy.deepcopy(body))
            return script.pop(0)
        providers.OpenAICompatible._post = fake

    def results_message(self, sent_bodies):        # role=tool messages after the last assistant message
        msgs = sent_bodies[-1]["messages"]
        last_assistant = max(i for i, m in enumerate(msgs) if m["role"] == "assistant")
        return msgs[last_assistant + 1:]

    def is_error_result(self, msg):
        return "not_tracked" in msg["content"]


def run(fake, script, question):
    for k in ("QS_PROVIDER", "QS_BASE_URL", "QS_API_KEY", "QS_MODEL", "ANTHROPIC_API_KEY"):
        os.environ.pop(k, None)
    os.environ.update(fake.env)
    sent = []
    fake.install(script, sent)
    return ask.ask(DBX, question), sent


ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(f"    {'ok  ' if cond else 'FAIL'} {name}")


for fake in (AnthropicFake(), OpenAIFake()):
    print(f"== {type(fake).__name__.replace('Fake', '')}")
    res, sent = run(fake, [fake.tools(("describe_data", {}), ("get_share", SHARE_ARGS)),
                           fake.text("For 8-14 Nov 2026 our organic share on protein bar was 26.8%, sponsored 0.6%.")],
                    "How did we do on protein bar this week?")
    check("answer returned", (res.get("answer") or "").startswith("For 8-14 Nov"))
    check("both tool calls traced, in order", [t["tool"] for t in res["trace"]] == ["describe_data", "get_share"])
    check("get_share result has the real numbers", res["trace"][1]["output"].get("organic_pct") == 26.8)
    back = fake.results_message(sent)
    if isinstance(fake, AnthropicFake):
        check("both results sent back in ONE message", len(back) == 1 and len(back[0]["content"]) == 2)
    else:
        check("both results sent back as role=tool messages", [m["role"] for m in back] == ["tool", "tool"]
              and {m["tool_call_id"] for m in back} == {"c0", "c1"})
    html = render_answer("How did we do on protein bar this week?", res)
    check("answer page renders the trace", "How I got this · 2 tool calls" in html and "organic 26.8%" in html)

    res, sent = run(fake, [fake.text("About 30%."), fake.text("Still about 30%.")], "How are we doing?")
    check("answer without tools: nudged once, then discarded",
          res["answer"] is None and "without looking at the data" in res["error"] and "call them first" in json.dumps(sent[-1], default=str))

    res, sent = run(fake, [fake.tools(("get_share", MUMBAI)), fake.text("Mumbai isn't tracked; we track Bengaluru and Pune.")],
                    "How did we do in Mumbai?")
    check("a city we don't track comes back to the model as an error", fake.is_error_result(fake.results_message(sent)[0]))
    check("trace marks it as an error", res["trace"][0]["error"] is True)

    res, _ = run(fake, [fake.refusal()], "x")
    check("refusal -> clear error, no answer", res["answer"] is None and "declined" in res["error"])

    class Boom:                                   # an unexpected failure inside the API call (e.g. SDK mismatch)
        def pop(self, i):
            raise TypeError("create() got an unexpected keyword argument 'something'")
    res, _ = run(fake, Boom(), "anything")
    check("unexpected API error -> plain message, no crash", res["answer"] is None and "failed unexpectedly" in res["error"]
          and res.get("fatal") is True)
    res, _ = run(fake, [fake.tools(("describe_data", {})) for _ in range(ask.MAX_TURNS)], "loop forever")
    check(f"stops after {ask.MAX_TURNS} steps", res["answer"] is None and "No answer after" in res["error"])

    if isinstance(fake, OpenAIFake):
        res, sent = run(fake, [fake.tools(("get_share", {}), raw="{not json"), fake.tools(("get_share", SHARE_ARGS)),
                               fake.text("8-14 Nov 2026: organic 26.8%, sponsored 0.6%.")], "protein bar this week?")
        bad = [m for m in sent[1]["messages"] if m["role"] == "tool"][0]
        check("invalid JSON arguments -> error result, model retries", "not valid JSON" in bad["content"]
              and res["answer"] and len(res["trace"]) == 2)
        check("Venice: own system prompt off, <think> blocks stripped", sent[0].get("venice_parameters") ==
              {"include_venice_system_prompt": False, "strip_thinking_response": True})
        check("tools sent in OpenAI format, strict on", sent[0]["tools"][0]["type"] == "function"
              and sent[0]["tools"][0]["function"]["strict"] is True)
        check("our system prompt is the first message", sent[0]["messages"][0]["role"] == "system"
              and "QuickShelf" in sent[0]["messages"][0]["content"])

        def rejected(self_, body):
            raise providers.ProviderError("The API key was rejected (HTTP 401)", fatal=True)
        providers.OpenAICompatible._post = rejected
        res = ask.ask(DBX, "anything")
        check("a rejected key is marked fatal, so the eval stops instead of failing 15 times",
              res.get("fatal") is True and res["answer"] is None and not res["trace"])

print("\nALL PASSED" if ok else "\nFAILED")
sys.exit(0 if ok else 1)
