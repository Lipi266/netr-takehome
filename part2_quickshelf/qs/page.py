"""The morning page: plain HTML + CSS + inline SVG, rendered from qs/morning.build(). No JavaScript
needed. Single column on phones. Every value from the platform is HTML-escaped."""
import html, re
from datetime import datetime
from urllib.parse import urlencode
from .morning import nice, pct, signed, short_title

h = lambda x: html.escape(str(x), quote=True)
STATUS = {"attention": "Needs attention", "watch": "Watch", "ok": "On track", "not_measured": "Not measured"}

CSS = """
:root{--bg:#f5f6f8;--card:#fff;--ink:#14181f;--muted:#5b6472;--line:#e2e5ea;--down:#b3261e;--up:#1a7f37;
--flat:#5b6472;--org:#2457c5;--spo:#cf6d17;--grid:#e9ecf0;
--attention:#b3261e;--attention-bg:#fdecea;--watch:#8a5a00;--watch-bg:#fff3dc;--ok:#1e6b34;--ok-bg:#e5f4ea;
--not_measured:#5b6472;--not_measured-bg:#eceef1}
@media (prefers-color-scheme:dark){:root{--bg:#0f1216;--card:#171b21;--ink:#e8ebef;--muted:#9aa3ae;--line:#2a3039;
--down:#ff8a80;--up:#6fd38a;--flat:#9aa3ae;--org:#7aa7ff;--spo:#ffa85c;--grid:#252b33;
--attention:#ffb4ab;--attention-bg:#3a1a18;--watch:#ffd27a;--watch-bg:#3a2c10;--ok:#8fe0a6;--ok-bg:#15301e;
--not_measured:#c3c9d1;--not_measured-bg:#262b32}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
-webkit-text-size-adjust:100%}
main{max-width:880px;margin:0 auto;padding:16px}
a{color:var(--org)}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:2px 12px;margin-bottom:10px}
.brand{font-weight:700;font-size:17px}.when{color:var(--muted);font-size:13px}
.days{font-size:13px;white-space:nowrap}.days a,.days span{margin-left:10px}
.hero{background:var(--card);border:1px solid var(--line);border-left:6px solid var(--s);border-radius:12px;padding:14px 16px}
.pill{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;padding:3px 10px;
border-radius:999px;color:var(--s);background:var(--sb)}
.headline{font-size:17px;margin:8px 0 0}.headline span{display:block;margin-top:4px}
.headline span:first-child{font-weight:600;margin-top:0}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;min-width:0}
.label{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.value{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;margin-top:2px}
.value.small{font-size:15px;font-weight:600}
.sub{font-size:13px;color:var(--muted)}
.delta{font-weight:600;font-variant-numeric:tabular-nums}.down{color:var(--down)}.up{color:var(--up)}.flat{color:var(--flat)}
.spark{display:block;width:100%;height:26px;margin-top:6px}
.city{font-size:13px;margin-top:6px}.city b{display:block;font-size:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:0 0 8px;font-weight:700}
.drop{padding:12px 0;border-top:1px solid var(--line)}.drop:first-of-type{border-top:0;padding-top:2px}
.dhead{font-size:16px}.dhead .n{display:inline-block;width:22px;height:22px;border-radius:50%;background:var(--attention-bg);
color:var(--attention);font-size:12px;font-weight:700;text-align:center;line-height:22px;margin-right:6px}
.since{color:var(--muted);font-size:13px;white-space:nowrap}
.nums{font-size:14px;margin-top:4px;font-variant-numeric:tabular-nums}
.why{list-style:none;margin:6px 0 0;padding:0;font-size:14px}.why li{margin:4px 0;display:flex;gap:8px}
.why b{flex:0 0 92px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);padding-top:2px}
.stores{font-size:13px;color:var(--muted);margin-top:4px}
.watch{font-size:13px;color:var(--muted);margin:10px 0 0;border-top:1px solid var(--line);padding-top:10px}
.oos{padding:8px 0;border-top:1px solid var(--line);font-size:14px}.oos:first-of-type{border-top:0;padding-top:0}
.oos .t{font-weight:600}.more{font-size:13px;color:var(--muted);margin-top:8px}
.measured{font-size:13px;color:var(--muted);border:1px dashed var(--line);border-radius:12px;padding:10px 14px;margin:12px 0}
.chip{display:inline-block;margin:0 10px 4px 0;color:var(--ink);font-weight:600}
.measured ul{margin:4px 0 0;padding-left:18px}
.chart{display:block;width:100%;height:auto}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}
.legend{font-size:13px;color:var(--muted)}.legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin:0 4px 0 10px}
details.card summary{cursor:pointer;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:700}
details[open] summary{margin-bottom:10px}
.tablewrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:nth-child(-n+2),td:nth-child(-n+2){text-align:left}th{color:var(--muted);font-weight:600}
.lvl{display:inline-block;min-width:40px;font-size:11px;font-weight:700;text-transform:uppercase}
.lvl.fail{color:var(--down)}.lvl.warn{color:var(--watch)}.lvl.pass{color:var(--up)}.lvl.info{color:var(--muted)}
.checks li{margin:6px 0;font-size:13px}.checks{padding-left:0;list-style:none}
footer{font-size:12px;color:var(--muted);margin:20px 0 8px}
.askf{display:flex;gap:8px;margin-top:4px}.askf input{flex:1;min-width:0;font:inherit;padding:9px 11px;border-radius:8px;
border:1px solid var(--line);background:var(--bg);color:var(--ink)}
.askf button{font:inherit;font-weight:600;padding:9px 16px;border-radius:8px;border:0;background:var(--org);color:#fff;cursor:pointer}
.askf input:disabled,.askf button:disabled{opacity:.55;cursor:not-allowed}
.answer{font-size:16px;white-space:pre-wrap}.err{color:var(--down)}
.trace{list-style:none;padding:0;margin:6px 0 0;font-size:13px}.trace li{padding:6px 0;border-top:1px solid var(--line)}
.trace code{font-size:12px;word-break:break-word}.trace .ok{color:var(--up)}.trace .bad{color:var(--down)}
pre.raw{font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:240px;overflow:auto;background:var(--bg);padding:8px;border-radius:8px}
@media (max-width:760px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:560px){main{padding:12px;display:flex;flex-direction:column}main>*{order:5}
.top{order:0}.hero{order:1}.lost{order:2}.tiles{order:3}
.tiles{grid-template-columns:1fr}.headline{font-size:16px}
.charts{grid-template-columns:1fr}.why li{display:block}.why b{display:block}.value{font-size:24px}}
/* on a phone the headline already carries the organic/sponsored numbers, so the drops and their
   causes come straight after it and the tiles follow */
"""


def delta(x, unit="pts"):
    if x is None:
        return ""
    if abs(x) < 0.005:
        return '<span class="delta flat">steady</span>'
    cls, arrow = ("down", "▼") if x < 0 else ("up", "▲")
    return f'<span class="delta {cls}">{arrow} {abs(x) * 100:.1f} {unit}</span>'


def spark(points, key, color):
    vals = [s[key] if s["measured"] else None for _, s in points]
    have = [v for v in vals if v is not None]
    if len(have) < 2:
        return ""
    # A sparkline shows shape, so it spans the series' own range (padded), not 0-100%.
    lo, hi = min(have), max(have)
    pad = max((hi - lo) * 0.25, 0.005)
    lo, hi = lo - pad, hi + pad
    n = len(vals)
    segs, cur = [], []
    for i, v in enumerate(vals):
        if v is None:
            if cur:
                segs.append(cur)
            cur = []
            continue
        cur.append(f"{i / (n - 1) * 100:.1f},{23 - (v - lo) / (hi - lo) * 20:.1f}")
    if cur:
        segs.append(cur)
    lines = "".join(f'<polyline points="{" ".join(s)}" fill="none" stroke="{color}" stroke-width="2" '
                    f'vector-effect="non-scaling-stroke" stroke-linejoin="round"/>' for s in segs)
    return f'<svg class="spark" viewBox="0 0 100 26" preserveAspectRatio="none" aria-hidden="true">{lines}</svg>'


def trend_svg(points, markers, title, height=190):
    """Organic and sponsored share by day. An unmeasured day is a gap in the line, never a 0."""
    W, H, L, R, T, B = 400, height, 34, 8, 10, 22
    n = len(points)
    vals = [s[k] for _, s in points if s["measured"] for k in ("organic", "sponsored")]
    if n < 2 or not vals:
        return '<p class="sub">Not enough measured days to draw a trend.</p>'
    top = max(0.1, -(-max(vals) * 10 // 1) / 10)
    x = lambda i: L + i * (W - L - R) / (n - 1)
    y = lambda v: T + (1 - v / top) * (H - T - B)
    out = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{h(title)}"><title>{h(title)}</title>']
    for g in (0, top / 2, top):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(g):.1f}" y2="{y(g):.1f}" stroke="var(--grid)"/>'
                   f'<text x="{L - 5}" y="{y(g) + 3.5:.1f}" text-anchor="end" font-size="10" fill="var(--muted)">{g * 100:.0f}%</text>')
    for i, (d, _) in enumerate(points):
        if i % 2 == 0 or i == n - 1:
            out.append(f'<text x="{x(i):.1f}" y="{H - 6}" text-anchor="middle" font-size="10" fill="var(--muted)">{int(d[-2:])}</text>')
    days = [d for d, _ in points]
    for d, label in markers:
        if d in days:
            i = days.index(d)
            out.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{T}" y2="{H - B}" stroke="var(--down)" stroke-dasharray="3 3"/>'
                       f'<text x="{x(i) + 3:.1f}" y="{T + 9}" font-size="10" fill="var(--down)">{h(label)}</text>')
    for key, color in (("organic", "var(--org)"), ("sponsored", "var(--spo)")):
        segs, cur = [], []
        for i, (_, s) in enumerate(points):
            if not s["measured"]:
                if cur:
                    segs.append(cur)
                cur = []
                continue
            cur.append((x(i), y(s[key])))
        if cur:
            segs.append(cur)
        for seg in segs:
            out.append(f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in seg)}" fill="none" stroke="{color}" '
                       f'stroke-width="2.2" stroke-linejoin="round"/>')
            out += [f'<circle cx="{a:.1f}" cy="{b:.1f}" r="2.2" fill="{color}"/>' for a, b in seg]
    out.append("</svg>")
    return "".join(out)


def share_cell(c, key):
    s = c["now"]
    if not s["measured"]:
        return "n/a" if s.get("no_results") else "not measured"
    return pct(s[key])


def link(brand, day, label):
    return f'<a href="/?{urlencode({"brand": brand, "day": day})}">{h(label)}</a>'


def render(b):
    brand = b["brand"]
    o = b["overall"]
    pts_all = b["trend"]["All cities"]
    st = b["status"]
    crawled = ""
    if b["crawled_at"]:
        crawled = " · crawled " + datetime.fromisoformat(b["crawled_at"]).astimezone().strftime("%d %b %H:%M")
    nav = ((link(brand, b["prev_day"], "← " + nice(b["prev_day"])) if b["prev_day"] else "")
           + (link(brand, b["next_day"], nice(b["next_day"]) + " →") if b["next_day"] else "<span>latest</span>"))

    p = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{h(brand)} · morning brief</title>
<style>{CSS}</style></head><body><main>
<header class="top"><div><div class="brand">{h(brand)} on QuickShelf</div>
<div class="when">Morning brief for {h(b['day_nice'])}{h(crawled)}</div></div><nav class="days">{nav}</nav></header>
<section class="hero" style="--s:var(--{st});--sb:var(--{st}-bg)"><span class="pill">{STATUS[st]}</span>
<p class="headline">{''.join(f'<span>{h(s)}</span>' for s in b['headline'])}</p></section>"""]

    # ---- tiles: organic and sponsored always apart ----
    now, ch = o["now"], o.get("change") or {}
    def tile(label, key, color, note):
        if not now["measured"]:
            return f'<div class="tile"><div class="label">{label}</div><div class="value small">not measured</div></div>'
        return (f'<div class="tile"><div class="label">{label}</div><div class="value">{pct(now[key])}</div>'
                f'<div class="sub">{delta(ch.get(key))} vs 7 days</div>{spark(pts_all, key, color)}'
                f'<div class="sub">{note}</div></div>')
    tiles = [tile("Organic · owned", "organic", "var(--org)", f"share of top-{b['first_screen']} slots, last 14 days"),
             tile("Sponsored · rented", "sponsored", "var(--spo)", "paid slots; stops when ads stop")]
    if now["measured"]:
        gap = now["total"] - now["buyable"]
        tiles.append(f'<div class="tile"><div class="label">Buyable</div><div class="value">{pct(now["buyable"])}</div>'
                     f'<div class="sub">of first-screen slots are ours and in stock. {gap * 100:.1f} pts listed but out of stock.</div></div>')
    cities = []
    for c, cmp_ in b["by_city"].items():
        s, d = cmp_["now"], cmp_.get("change") or {}
        cities.append(f'<div class="city"><b>{h(c)}</b>' + (
            f'organic {pct(s["organic"])} {delta(d.get("organic"))}<br>sponsored {pct(s["sponsored"])} {delta(d.get("sponsored"))}'
            if s["measured"] else f'not measured: {h(s["reason"])}') + '</div>')
    tiles.append(f'<div class="tile"><div class="label">By city</div>{"".join(cities)}</div>')
    p.append(f'<section class="tiles">{"".join(tiles)}</section>')

    # ---- where we lost ground, and why ----
    drops = []
    for i, d in enumerate(b["drops"], 1):
        e = d["explain"]
        a, z = e["before"], e["after"]
        n_days = len(e["after_days"])
        why = "".join(f'<li><b>{ {"stock": "Stock", "competitor": "Competitor", "our_ads": "Our ads"}[c["kind"]] }</b>'
                      f'<span>{h(c["text"])}</span></li>' for c in d["causes"])
        worst = [s for s in d["stores"] if s["organic_change"] is not None][:3]
        worst_txt = " · ".join(f'{h(s["name"])} organic {signed(s["organic_change"])}, sponsored {signed(s["sponsored_change"])}'
                               for s in worst)
        drops.append(
            f'<div class="drop"><div class="dhead"><span class="n">{i}</span><b>{h(d["keyword"])}</b> · {h(d["city"])} '
            f'<span class="since">since {h(nice(e["since"] or b["day"]))} · {n_days} day{"s" if n_days > 1 else ""}</span></div>'
            f'<div class="nums">Organic {pct(a["organic"])} → {pct(z["organic"])} {delta(e["ours"]["organic"])} · '
            f'Sponsored {pct(a["sponsored"])} → {pct(z["sponsored"])} {delta(e["ours"]["sponsored"])}</div>'
            f'<ul class="why">{why or "<li><span>No single cause stands out.</span></li>"}</ul>'
            + (f'<div class="stores">Worst stores (by organic): {worst_txt}</div>' if worst else "")
            + '</div>')
    watch = ", ".join(f'{h(w["keyword"])} in {h(w["city"])} (organic {signed(w["compare"]["change"]["organic"])}, '
                      f'sponsored {signed(w["compare"]["change"]["sponsored"])})' for w in b["watch"]) or "none"
    p.append(f'<section class="card lost"><h2>Where we lost ground</h2>'
             + ("".join(drops) or '<p>No keyword dropped beyond its normal day-to-day range.</p>')
             + f'<p class="watch">Watch · started today, not yet confirmed: {watch}</p></section>')

    # ---- stock: confirmed only, most visible first ----
    sk = b["stock"]
    rows = "".join(
        f'<div class="oos"><div class="t">{h(short_title(r["title"], brand))} · {h(r["store_name"])} ({h(r["city"])})</div>'
        f'<div class="sub">since {h(nice(r["since"]))} · {r["days_running"]} day{"s" if r["days_running"] > 1 else ""} · '
        f'usually #{h(r["usual_best_position"])}, on first screens worth {r["usual_first_screen_demand"] / 1000:.0f}k searches/month · '
        f'{h(r["evidence"])}</div></div>' for r in sk["confirmed"][:5])
    more = []
    if len(sk["confirmed"]) > 5:
        more.append(f'{len(sk["confirmed"]) - 5} more confirmed')
    if sk["confirmed_low"]:
        more.append(f'{len(sk["confirmed_low"])} rarely on the first screen')
    if sk["seen"]:
        more.append(f'{len(sk["seen"])} seen once (often stock noise)')
    p.append(f'<section class="card"><h2>Out of stock · confirmed, most visible first</h2>'
             + (rows or '<p>No confirmed stockouts of products that usually sit on the first screen.</p>')
             + (f'<div class="more">+ {" · ".join(more)}: in Stock detail below</div>' if more else "") + '</section>')

    # ---- what was and wasn't measured ----
    me = b["measured"]
    chips = "".join(f'<span class="chip">{h(c["city"])} {c["measured"]}/{c["of"]} first screens '
                    f'{"✓" if c["trusted"] else "✗ too few, numbers hidden"}</span>' for c in me["cities"])
    p.append(f'<section class="measured"><b>Measured</b> · {chips}'
             + (f'<ul>{"".join(f"<li>{h(n)}</li>" for n in me["notes"])}</ul>' if me["notes"] else "") + '</section>')
    p.append(ask_form(b.get("ask_unavailable")))

    # ---- 14-day trend ----
    markers = sorted({(d["explain"]["since"], f'drop from {int(d["explain"]["since"][-2:])}') for d in b["drops"] if d["explain"]["since"]})
    city_charts = "".join(f'<div><div class="sub"><b>{h(c)}</b></div>{trend_svg(b["trend"][c], [], f"{brand} share in {c}", 150)}</div>'
                          for c in b["cities"])
    p.append(f'<section class="card"><h2>Last {len(pts_all)} days · first-screen share, all cities</h2>'
             f'<div class="legend"><i style="background:var(--org)"></i>organic (owned)<i style="background:var(--spo)"></i>sponsored (rented)</div>'
             f'{trend_svg(pts_all, markers, f"{brand} organic and sponsored share, all cities")}'
             f'<div class="charts">{city_charts}</div><p class="sub">Day of month on the x-axis. A gap means that day wasn\'t measured.</p></section>')

    # ---- details ----
    trs = "".join(
        f'<tr><td>{h(k["keyword"])}</td><td>{h(k["city"])}</td><td>{k["volume"] / 1000:.1f}k</td>'
        f'<td>{share_cell(k, "organic")}</td><td>{delta((k.get("change") or {}).get("organic"))}</td>'
        f'<td>{share_cell(k, "sponsored")}</td><td>{delta((k.get("change") or {}).get("sponsored"))}</td></tr>' for k in b["keywords"])
    p.append(f'<details class="card"><summary>All keywords · organic and sponsored by city</summary><div class="tablewrap"><table>'
             f'<tr><th>Keyword</th><th>City</th><th>Searches/mo</th><th>Organic</th><th>vs 7d</th><th>Sponsored</th><th>vs 7d</th></tr>'
             f'{trs}</table></div></details>')
    def oos_rows(rs):
        return "".join(f'<tr><td>{h(short_title(r["title"], brand))}</td><td>{h(r["store_name"])}</td><td>{h(nice(r["since"]))}</td>'
                       f'<td>{r["days_running"]}</td><td>{h(r["evidence"])}</td></tr>' for r in rs)
    p.append(f'<details class="card"><summary>Stock detail · rarely on first screen, and seen once</summary><div class="tablewrap"><table>'
             f'<tr><th>Product</th><th>Store</th><th>Since</th><th>Days</th><th>Evidence</th></tr>'
             f'{oos_rows(sk["confirmed_low"] + sk["seen"])}</table></div>'
             f'<p class="sub">"Seen once" means one search showed it out of stock. Most products appear in only one search, '
             f'and one-off out-of-stock flags are common, so these are listed, not alerted.</p></details>')
    n_warn = sum(c["level"] in ("warn", "fail") for c in b["checks"])
    p.append(f'<details class="card"><summary>Data checks · {n_warn} warning{"s" if n_warn != 1 else ""}</summary><ul class="checks">'
             + "".join(f'<li><span class="lvl {h(c["level"])}">{h(c["level"])}</span> {h(c["summary"])}</li>' for c in b["checks"])
             + '</ul></details>')

    others = " · ".join(link(x, b["day"], x) for x in b["brands"] if x != brand)
    p.append(f'<footer>First screen = positions 1–{b["first_screen"]}. Shares are weighted by each keyword\'s monthly searches; '
             f'each physical store counts once. Organic and sponsored are never added together on this page. '
             f'A number is shown only when at least 90% of the first screens behind it were measured. '
             f'<br>View as: {others}</footer></main></body></html>')
    return "".join(p)


def ask_form(unavailable=None, q=""):
    dis = " disabled" if unavailable else ""
    return (f'<section class="card ask"><h2>Ask about this data</h2>'
            f'<form class="askf" method="get" action="/ask"><input name="q" value="{h(q)}" maxlength="300" required{dis} '
            f'placeholder="e.g. How did we do on protein bar this week?" aria-label="Question"><button{dis}>Ask</button></form>'
            + (f'<p class="sub err">{h(unavailable)}</p>' if unavailable else
               '<p class="sub">Answers come only from this data, through the same numbers as this page, and show how '
               'they were worked out. Takes 10-30 seconds.</p>') + '</section>')


def digest(out):
    """One line of the numbers a tool returned, for 'how I got this'."""
    if not isinstance(out, dict):
        return ""
    for k in ("not_tracked", "refused", "error"):
        if k in out:
            return out[k]
    parts = []
    def share(d, label=""):
        if d.get("measured") is False:
            return f"{label}not measured ({d.get('reason')})"
        if "organic_pct" in d:
            return (f"{label}organic {d['organic_pct']}%, sponsored {d['sponsored_pct']}%"
                    + (f", coverage {d['coverage_pct']}%" if d.get("coverage_pct") is not None else ""))
        return ""
    if "period" in out:
        parts += [share(out["period"], f"{out['period']['days'][0]}..{out['period']['days'][1]}: "),
                  share(out["compared_with"], f"vs {out['compared_with']['days'][0]}..{out['compared_with']['days'][1]}: ")]
    elif "organic_pct" in out or out.get("measured") is False:
        parts.append(share(out, f"{out['days'][0]}..{out['days'][1]}: " if out.get("days") else ""))
    if "brands" in out:
        parts.append(", ".join(f"{x['brand']} {x['organic_pct']}%/{x['sponsored_pct']}%" for x in out["brands"][:4])
                     + " (organic/sponsored)")
    if "drops" in out:
        parts.append("; ".join(f"{d['keyword']} in {d['city']} since {d.get('drop_started')} ({d['confidence']})"
                               for d in out["drops"]) or "no drops")
    if "confirmed" in out:
        parts.append(f"{len(out['confirmed'])} confirmed: " + "; ".join(f"{x['product']} at {x['store']}" for x in out["confirmed"][:3])
                     + f"; {out.get('seen_once_count', 0)} seen once")
    if "series" in out:
        parts.append(f"{len(out['series'])} days")
    if "client_brand" in out:
        parts.append(f"data covers {out['data_covers']['first_day']}..{out['data_covers']['last_day']}; "
                     f"this week = {out['periods']['this_week'][0]}..{out['periods']['this_week'][1]}")
    if "rows" in out:
        parts.append(f"{len(out['rows'])} rows")
    if "drop_started" in out and "drops" not in out:
        parts.append(f"drop started {out['drop_started']}; competitors gained: "
                     + ", ".join(f"{g['brand']} organic {g['organic_pts']:+}, ads {g['sponsored_pts']:+} pts"
                                 for g in out.get("competitors_gained", [])))
    if "first_screens_by_city_day" in out:
        parts.append(f"{sum(1 for x in out['first_screens_by_city_day'] if x['trusted'])}/{len(out['first_screens_by_city_day'])} "
                     f"city-days fully trusted; {sum(x['pages'] for x in out['unmeasured_pages'])} pages unmeasured")
    return " · ".join(x for x in parts if x)


def render_answer(question, result, unavailable=None):
    import json
    trace = result.get("trace", []) if result else []
    items = "".join(
        f'<li><span class="{"bad" if t["error"] else "ok"}">{"✗" if t["error"] else "✓"}</span> '
        f'<code>{h(t["tool"])}({h(", ".join(f"{k}={v}" for k, v in t["input"].items() if v is not None))})</code>'
        f'<div class="sub">{h(digest(t["output"]))}</div>'
        f'<details><summary class="sub">raw result</summary><pre class="raw">{h(json.dumps(t["output"], indent=1, default=str))}</pre></details></li>'
        for t in trace)
    if result and result.get("answer"):
        # escape first, then turn **bold** into <b> (models sometimes add it despite being asked not to)
        text = re.sub(r"[*][*](.+?)[*][*]", r"<b>\1</b>", h(result["answer"]))
        body = f'<p class="answer">{text}</p>'
    else:
        body = f'<p class="answer err">{h((result or {}).get("error") or unavailable or "No answer.")}</p>'
    meta = ""
    if result and result.get("usage"):
        u = result["usage"]
        meta = (f'{h(result.get("provider"))} · {h(result.get("model"))} · {result.get("turns", "?")} step(s) · '
                f'{u["input"]:,} in / {u["output"]:,} out tokens')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Ask · morning brief</title><style>{CSS}</style></head><body><main>'
            f'<header class="top"><div><div class="brand">Ask about this data</div></div><nav class="days"><a href="/">← Morning brief</a></nav></header>'
            + ask_form(unavailable, question)
            + f'<section class="card"><h2>Answer</h2>{body}</section>'
            + (f'<section class="card"><h2>How I got this · {len(trace)} tool call{"s" if len(trace) != 1 else ""}</h2>'
               f'<ul class="trace">{items}</ul><p class="sub">Every number in the answer should appear in a result above. '
               f'These calls are recorded by the server, not described by the model. {meta}</p></section>' if trace or meta else "")
            + '</main></body></html>')


def error_page(title, message):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{h(title)}</title><style>{CSS}</style></head><body><main><section class="hero" '
            f'style="--s:var(--not_measured);--sb:var(--not_measured-bg)"><span class="pill">{h(title)}</span>'
            f'<p class="headline"><span>{h(message)}</span></p></section></main></body></html>')
