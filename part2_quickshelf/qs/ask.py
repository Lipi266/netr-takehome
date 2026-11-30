"""The ask-box: a question in plain English -> an answer built only from tool results.

The model sees the data only through qs/tools.py (the same metrics as the page). This loop is the
same for every provider (qs/providers.py adapts the message format): it records every tool call and
result (the "how I got this" trace, written by our code, not by the model), refuses an answer that
wasn't based on at least one tool call, and stops after MAX_TURNS steps.

Provider and model come from the environment; see qs/providers.py.
"""
import time
from . import config, providers, tools

MAX_TURNS = 8

SYSTEM = f"""You answer a brand manager's questions about how their brand shows up in search on QuickShelf, a \
quick-commerce app. The client brand is {config.BRAND}; "we", "us" and "our" mean {config.BRAND}.

How to answer:
1. Every number you state must come from a tool result in this conversation. Never estimate, never use outside \
knowledge, never do your own arithmetic on shares beyond what a tool returned. Call describe_data first if you \
don't yet know what is tracked or which dates the data covers.
2. Dates come from the data, not from today's date. Map "yesterday", "this week", "last week" using the periods \
describe_data returns. Always state the exact date range you used, e.g. "8-14 Nov 2026".
3. Always give organic share and sponsored share as two separate numbers. Never add them together, not even to \
compare or rank brands, stores or keywords: compare organic with organic and sponsored with sponsored. Don't make \
"overall" or "larger share" claims that are only true once the two are added.
4. If a tool says something was not measured, or coverage is below 100%, say so. Never present an unmeasured value \
as 0%. A search with no results at all has no share: say that, not 0%.
5. If the question names a city, store, keyword, brand or date that isn't tracked, say plainly that it isn't \
tracked, name what is, and do not guess or substitute something else.
6. If the question assumes something the data contradicts (for example "why did we go up" when we went down), \
say what the data actually shows.
7. For "why" questions, look at stock first, then competitors, then our own ads, using find_drops or \
explain_change. Then say which cause is biggest by its numbers: only call something the main cause if its number is \
the largest. Don't speculate about causes the tools didn't show.
8. If a tool result includes notes (for example that a store is the same physical store as another), tell the \
user. Use run_sql only when no other tool can answer the question.
9. Answer in 2-5 short sentences of plain text: no headings, no tables, no markdown or bold. Shares to one \
decimal place."""


def available():
    """(ok, reason). The page shows the reason when the ask-box can't run."""
    return providers.make().available()


def describe():
    p = providers.make()
    return f"{p.name} · {p.model or '(no model set)'}"


def ask(db, question):
    """Returns {"answer", "trace": [{tool, input, output, error, ms}], "model", "provider", "turns", "usage", "error"?}."""
    p = providers.make()
    ok, why = p.available()
    base = {"provider": p.name, "model": p.model, "trace": [], "usage": {"input": 0, "output": 0}}
    if not ok:
        return {**base, "answer": None, "error": why}
    trace, usage, reprompted = base["trace"], base["usage"], False

    def done(turn, answer=None, error=None, model=None):
        return {**base, "answer": answer, "error": error, "turns": turn, "model": model or p.model}

    try:
        conv = p.start(SYSTEM, question.strip()[:2000])
    except Exception as e:                       # e.g. an SDK too old or broken to build a client
        return {**done(0, error=f"Couldn't start the {p.name} client ({type(e).__name__}). Check the SDK install and "
                                f"settings."), "fatal": True}
    for turn in range(1, MAX_TURNS + 1):
        try:
            t = p.step(conv)
        except providers.ProviderError as e:
            return {**done(turn, error=str(e)), "fatal": e.fatal}
        except Exception as e:
            # Anything the adapters didn't anticipate (an SDK version that rejects a field, an odd response
            # shape): the ask-box shows a plain message instead of the server returning a crash page.
            return {**done(turn, error=f"The {p.name} API call failed unexpectedly ({type(e).__name__}: "
                                       f"{providers._masked(str(e))[:160]}). The rest of the page is unaffected."),
                    "fatal": True}
        usage["input"] += t.usage[0]
        usage["output"] += t.usage[1]
        if t.stop == "refusal":
            return done(turn, error="The model declined to answer this question.", model=t.model)
        if t.stop == "max_tokens":
            return done(turn, error="The answer ran past the length limit; try a narrower question.", model=t.model)
        p.add_assistant(conv, t)
        if t.stop == "pause":
            continue
        if not t.calls:
            if not trace and not reprompted:
                # Tool use can't be forced on every model; an answer with no data behind it isn't accepted.
                reprompted = True
                p.add_user_text(conv, "Answer only from the tools: call them first, then answer from their results.")
                continue
            if not trace:
                return done(turn, error="The model answered without looking at the data, so the answer was discarded.",
                            model=t.model)
            return done(turn, answer=t.text, model=t.model)
        results = []
        for c in t.calls:                    # several calls in one turn: run them all, answer them together
            t0 = time.monotonic()
            if c.args is None:
                out, err = {"error": "the arguments were not valid JSON; call the tool again with valid arguments"}, True
            else:
                out, err = tools.call(db, c.name, c.args)
            trace.append({"tool": c.name, "input": c.args if c.args is not None else {}, "output": out, "error": err,
                          "ms": int((time.monotonic() - t0) * 1000)})
            results.append((c, tools.dumps(out), err))
        p.add_tool_results(conv, results)
    return done(MAX_TURNS, error=f"No answer after {MAX_TURNS} steps.")
