"""The morning page: plain HTML + CSS + inline SVG, rendered from qs/morning.build(). Dark theme, works offline
(no frameworks, no CDN, no web fonts); the only script is the brand picker's submit-on-change, with a button
fallback. One column on phones. Every value from the platform is HTML-escaped.
This file only lays numbers out: every number comes from morning.build() and the formatters below. Detail that
the default view leaves out (every data check, low-visibility stockouts) sits in fold-outs, so nothing the page
used to show is gone."""
import html, json, math, re
from datetime import date, datetime
from urllib.parse import urlencode
from .morning import nice, pct, signed, short_title

h = lambda x: html.escape(str(x), quote=True)
STATUS = {"attention": "Needs attention", "watch": "Watch", "ok": "On track", "not_measured": "Not measured"}

# Colours: white = organic (ours), yellow = sponsored (rented), blue = gained, red-orange = lost.
CSS = """
:root{color-scheme:dark;--bg:#0b0c0e;--card:#15171b;--soft:#1c1f24;--ink:#f1f2f4;--ink2:#d4d7dc;--muted:#9ba1ab;
--faint:#868d98;--line:#262a30;--grid:#23262c;--track:#2c3037;--org:#f1f2f4;--spo:#f6c744;--up:#7faeff;--down:#ff7b57;
--down-rgb:255,123,87;--up-rgb:127,174,255;--warn:#f6c744;--on-warn:#0b0c0e}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
-webkit-font-smoothing:antialiased;-webkit-text-size-adjust:100%}
a{color:var(--up)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.muted{color:var(--muted)}
.delta{font-weight:650;font-variant-numeric:tabular-nums;white-space:nowrap}.down{color:var(--down)}.up{color:var(--up)}
.flat{color:var(--faint);font-weight:500}

/* top bar: a hairline, no colour strip */
.bar{border-bottom:1px solid var(--line);background:var(--card)}
.bar-in{max-width:1320px;margin:0 auto;padding:12px 28px;display:flex;flex-wrap:wrap;align-items:center;gap:10px 20px}
.id{display:flex;align-items:baseline;gap:10px;margin-right:auto;min-width:0;flex-wrap:wrap}
.word{font-size:20px;font-weight:800;letter-spacing:-.02em}.idsub{font-size:13px;color:var(--muted)}
.ctrls{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.step{display:flex;align-items:center;height:38px;border:1px solid var(--line);border-radius:10px;overflow:hidden}
.step a,.step .off{display:grid;place-items:center;width:38px;height:38px;color:var(--ink);text-decoration:none;font-size:17px}
.step a:hover{background:var(--soft)}.step .off{color:var(--faint)}
.step .cur{padding:0 12px;line-height:38px;font-size:13.5px;font-weight:600;border-left:1px solid var(--line);
border-right:1px solid var(--line);white-space:nowrap}
.pick{display:flex;align-items:center;gap:8px;height:38px;padding:0 6px 0 12px;border:1px solid var(--line);border-radius:10px;
font-size:13.5px;color:var(--muted)}
.pick select{border:0;background:transparent;color:var(--ink);font:inherit;font-weight:600;height:34px}
.pick select option{background:var(--card)}
.pick button{font:inherit;font-size:12px;border:1px solid var(--line);border-radius:6px;background:var(--soft);color:var(--ink)}
.mstat{display:inline-flex;align-items:center;gap:6px;height:38px;padding:0 12px;border-radius:10px;background:var(--soft);
font-size:13px;font-weight:600;color:var(--ink2);text-decoration:none;white-space:nowrap}
.mstat .ic{display:inline-flex;color:var(--up)}.mstat.part .ic{color:var(--warn)}.mstat.none .ic{color:var(--faint)}

/* page */
main{max-width:1320px;margin:0 auto;padding:16px 28px 32px;display:flex;flex-direction:column;gap:16px}
main.plain{max-width:880px}
.row{display:flex;flex-wrap:wrap;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px;min-width:0}
.ch{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:4px 12px;margin-bottom:14px}
h2{margin:0;font-size:16px;font-weight:650;letter-spacing:-.01em}
.hint{font-size:12.5px;color:var(--muted)}
.label{font-size:11.5px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.sw{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:7px;vertical-align:1px}

/* the insight */
.hero{display:flex;flex-wrap:wrap;gap:20px 32px;align-items:flex-end}
.hero .what{flex:999 1 520px;min-width:0}
.pill{display:inline-block;padding:4px 10px;border-radius:999px;font-size:11.5px;font-weight:700;letter-spacing:.06em;
text-transform:uppercase;background:var(--soft);color:var(--ink2)}
.pill.attention{background:var(--warn);color:var(--on-warn)}.pill.watch{color:var(--warn)}.pill.ok{color:var(--up)}
.hl{margin:12px 0 0;font-size:30px;line-height:1.2;font-weight:700;letter-spacing:-.02em;max-width:32ch}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.chip{display:inline-flex;align-items:center;gap:8px;padding:7px 12px;border-radius:10px;background:var(--soft);
font-size:13.5px;color:var(--ink2)}
.chip .ic{display:inline-flex}.chip.stock .ic{color:var(--down)}.chip.ads .ic{color:var(--spo)}
.facts{display:flex;gap:28px;flex:1 1 300px;white-space:nowrap}
.fact .v{font-size:22px;font-weight:700;margin-top:4px}.fact .s{font-size:12.5px;color:var(--muted)}

/* KPI strip: four equal cells joined by hairlines */
.kpis{display:flex;flex-wrap:wrap;gap:1px;background:var(--line);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.kpi{flex:1 1 230px;background:var(--card);padding:18px 22px;display:flex;flex-direction:column;gap:6px;min-width:0}
.kpi .big{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.kpi .v{font-size:44px;font-weight:700;letter-spacing:-.03em;line-height:1.05;font-variant-numeric:tabular-nums}
.kpi .v.nm{font-size:18px;font-weight:600;color:var(--muted)}
.kpi .note{font-size:12.5px;color:var(--muted);margin-top:auto}
.kpi .delta{font-size:14px;font-weight:700}
.spark{display:block;width:100%;height:36px;overflow:visible}
.split{display:flex;height:8px;border-radius:4px;background:var(--track);overflow:hidden;margin:14px 0 10px}
.split i{display:block}
.cityr{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:2px 12px;align-items:baseline;padding:8px 0;
border-top:1px solid var(--line);font-variant-numeric:tabular-nums}
.cityr:first-of-type{border-top:0}
.cityr b{font-size:14px}.cityr .o{font-size:14px;font-weight:600;text-align:right}.cityr .s{font-size:12.5px;color:var(--spo);text-align:right}
.cityr .k{font-size:12.5px;color:var(--muted)}.cityr .delta{font-size:12px;text-align:right}
.cityr .nm{grid-column:1/-1;font-size:12.5px;color:var(--muted)}

/* charts */
.trend{flex:1 1 560px}.lost{flex:1 1 420px}
.chart{display:block;width:100%;height:auto;overflow:visible}
.chart .tk{font-size:11px;fill:var(--faint)}.chart .tk.on{fill:var(--ink);font-weight:700}.chart .el{font-size:12px}
.trend .label{margin-bottom:6px}.chart+.label{margin-top:18px}

/* where we lost ground */
.drop{padding:16px 0;border-top:1px solid var(--line)}.drop:first-of-type{border-top:0;padding-top:2px}
.dh{display:flex;align-items:baseline;gap:4px 10px;flex-wrap:wrap}
.dh .i{font-size:13px;font-weight:800;color:var(--faint)}.dh .k{font-size:17px;font-weight:700}.dh .c{font-size:13px;color:var(--muted)}
.dh .delta{margin-left:auto;font-size:18px;font-weight:800}
.db{position:relative;height:34px;margin:6px 0 2px}
.db .t{position:absolute;left:0;right:0;top:21px;height:4px;border-radius:2px;background:var(--track)}
.db .gap{position:absolute;top:21px;height:4px;border-radius:2px;background:rgba(var(--down-rgb),.55)}
.db .gap.up{background:rgba(var(--up-rgb),.55)}
.db .b{position:absolute;top:17px;width:12px;height:12px;margin-left:-6px;border-radius:50%;border:2px solid var(--muted);background:var(--card)}
.db .a{position:absolute;top:16px;width:14px;height:14px;margin-left:-7px;border-radius:50%;background:var(--down)}
.db .a.up{background:var(--up)}
.dsub{display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px 12px;font-size:12.5px;color:var(--muted);
font-variant-numeric:tabular-nums}
.dsub b{color:var(--ink);font-weight:650}
.why{display:grid;gap:6px;margin:12px 0 0;padding:0;list-style:none;font-size:13.5px;color:var(--ink2)}
.why li{display:flex;gap:8px;align-items:flex-start}.why .ic{padding-top:2px;display:inline-flex}
.why .stock .ic{color:var(--down)}.why .competitor .ic,.why .our_ads .ic{color:var(--spo)}
.stores{font-size:12px;color:var(--faint);margin-top:10px}
.watch{font-size:12.5px;color:var(--muted);margin:12px 0 0;padding-top:12px;border-top:1px solid var(--line)}

/* tables */
.tw{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{padding:10px 12px;font-size:11.5px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);
text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:12px;font-size:14px;color:var(--ink2);border-bottom:1px solid var(--line);white-space:nowrap}
th.r,td.r{text-align:right}
td.strong{font-weight:650;color:var(--ink)}
.badge{display:inline-block;min-width:24px;padding:2px 7px;border-radius:6px;text-align:center;font-weight:700;
background:rgba(var(--down-rgb),.16);color:var(--down)}
.more{margin-top:12px;font-size:12.5px;color:var(--muted)}
.more summary{cursor:pointer}.more[open] summary{margin-bottom:8px}
.more td{font-size:13px;padding:8px 12px}.more td.wrap{white-space:normal;min-width:200px}
.more p{margin:8px 0 0}

/* keywords x city */
.heat{flex:999 1 640px}
.heat td{padding:10px 10px}.heat th{padding:10px 10px}
.heat td.kw{font-weight:600;color:var(--ink)}.heat td.vol{font-size:12.5px;color:var(--muted);text-align:right}
.heat td.o b{font-size:14.5px;font-weight:650;color:var(--ink)}.heat td.o .delta{font-size:12px}
.heat td.s{font-size:12.5px;color:var(--muted)}.heat td.s .delta{font-size:11.5px;font-weight:500}
.heat td.na{font-size:13px;color:var(--faint)}
.heat th:first-child,.heat td.kw{position:sticky;left:0;z-index:1;background:var(--card)}
.legend{display:inline-flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}

/* side: ask + data quality */
.side{flex:1 1 320px;display:flex;flex-direction:column;gap:16px;min-width:0}
.askf{display:flex;gap:8px}
.askf input{flex:1;min-width:0;height:44px;padding:0 14px;border-radius:10px;border:1px solid var(--line);background:var(--soft);
color:var(--ink);font:inherit}
.askf button{height:44px;padding:0 18px;border:0;border-radius:10px;background:var(--ink);color:var(--bg);font:inherit;font-weight:650;cursor:pointer}
.askf input:disabled,.askf button:disabled{opacity:.45;cursor:not-allowed}
.setup{margin:12px 0 0;padding:10px 12px;border-radius:10px;background:var(--soft);color:var(--muted);font-size:13px}
details.setup summary{cursor:pointer}details.setup p{margin:8px 0 0}
.wpill{font-size:12px;font-weight:700;padding:3px 9px;border-radius:999px;background:rgba(var(--down-rgb),.14);color:var(--down)}
.wpill.zero{background:var(--soft);color:var(--up)}
.cov{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-top:1px solid var(--line);font-size:14px}
.cov:first-of-type{border-top:0}.cov span:last-child{font-weight:600;font-variant-numeric:tabular-nums;text-align:right}
.cov .ok{color:var(--up)}.cov .bad{color:var(--down)}
.notes{margin:10px 0 0;padding-left:18px;font-size:12.5px;color:var(--muted);display:grid;gap:4px}
.checks{list-style:none;margin:0;padding:0;max-height:320px;overflow:auto}
.checks li{display:flex;gap:8px;padding:6px 0;border-top:1px solid var(--line);font-size:12px;line-height:1.4}
.checks li:first-child{border-top:0}
.lvl{flex:0 0 38px;font-size:10.5px;font-weight:700;text-transform:uppercase;padding-top:1px}
.lvl.fail{color:var(--down)}.lvl.warn{color:var(--warn)}.lvl.pass{color:var(--up)}.lvl.info{color:var(--faint)}
main>footer{font-size:12px;color:var(--faint);padding:4px 2px}

/* answer page */
.answer{font-size:16px;white-space:pre-wrap;margin:0}.err{color:var(--down)}
.trace{list-style:none;padding:0;margin:6px 0 0;font-size:13px}.trace li{padding:8px 0;border-top:1px solid var(--line)}
.trace code{font-size:12px;word-break:break-word}.trace .ok{color:var(--up)}.trace .bad{color:var(--down)}
.trace .sub{font-size:12.5px;color:var(--muted)}
pre.raw{font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:240px;overflow:auto;background:var(--bg);padding:8px;border-radius:8px}

/* top row: the headline and the ask-box side by side */
.toprow .hero{flex:999 1 560px;align-content:flex-start}
.askcard{flex:1 1 380px;display:flex;flex-direction:column}
.askcard .askf input{height:48px;font-size:15px}.askcard .askf button{height:48px;padding:0 20px}
.askcard .askf input:focus{outline:2px solid var(--spo);outline-offset:-1px}
.sugg{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:14px}
.sugg .label{margin-right:2px}
.sq{font:inherit;font-size:12.5px;padding:6px 11px;border-radius:999px;border:1px solid var(--line);background:transparent;
color:var(--ink2);cursor:pointer;text-align:left}
.sq:hover{border-color:var(--spo);color:var(--ink)}.sq:disabled{opacity:.45;cursor:not-allowed}
.anspanel .x{font:inherit;font-size:22px;line-height:1;background:none;border:0;color:var(--muted);cursor:pointer;padding:0 4px}
.anspanel .x:hover{color:var(--ink)}.anspanel .hint{margin-right:auto}
.anspanel .answer{font-size:17px;line-height:1.55;max-width:85ch}
.working{color:var(--muted);margin:0}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--spo);margin-right:3px;animation:blink 1.2s infinite}
.dot:nth-child(2){animation-delay:.2s}.dot:nth-child(3){animation-delay:.4s;margin-right:8px}
@keyframes blink{0%,80%,100%{opacity:.2}40%{opacity:1}}
.askbtn{margin-top:12px;font:inherit;font-size:12.5px;font-weight:600;padding:6px 11px;border-radius:8px;border:1px solid var(--line);
background:var(--soft);color:var(--ink);cursor:pointer}
.askbtn:hover{border-color:var(--spo)}

/* segmented controls, sortable headers */
.filters{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:-4px 0 12px}
.filters .hint{margin-left:auto}
.seg{font:inherit;font-size:12.5px;font-weight:600;padding:5px 11px;border-radius:8px;border:1px solid var(--line);
background:transparent;color:var(--muted);cursor:pointer}
.seg:hover{color:var(--ink)}.seg.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
button.sort{font:inherit;font-size:inherit;font-weight:inherit;letter-spacing:inherit;text-transform:inherit;color:inherit;
background:none;border:0;padding:0;cursor:pointer}
button.sort:hover{color:var(--ink)}button.sort[data-dir=asc]::after{content:" ▲"}button.sort[data-dir=desc]::after{content:" ▼"}
.heat td.o{cursor:pointer}.heat td.o:hover{outline:1px solid var(--muted);outline-offset:-1px}

/* competitors */
.compcard{flex:1 1 460px}.oos{flex:1.5 1 600px}
.comp td{padding:9px 6px}.comp th{padding:10px 6px}.oos td{padding:12px 10px}.oos th{padding:10px 10px}.oos td:nth-child(-n+2){white-space:normal;min-width:120px}
.comp td.br a{color:var(--ink2);text-decoration:none;font-weight:600}.comp td.br a:hover{color:var(--up)}
.comp tr.me td{background:var(--soft)}
.you{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;padding:1px 6px;border-radius:5px;
background:var(--ink);color:var(--bg);margin-left:4px;vertical-align:1px}
.comp td.ob{width:28%;min-width:70px}
.obar{height:6px;border-radius:3px;background:var(--track);overflow:hidden}.obar i{display:block;height:100%;background:var(--faint)}
.comp tr.me .obar i{background:var(--org)}
.comp .sp{color:var(--spo)}.comp .delta{font-size:12px;display:inline-block;min-width:66px;text-align:right}.comp td.r{white-space:nowrap}

/* chart hover read-out */
.chartwrap{position:relative}
.chart{touch-action:pan-y}.chart .cur{stroke:var(--muted);stroke-width:1;visibility:hidden}
.tip{position:absolute;top:4px;pointer-events:none;background:var(--soft);border:1px solid var(--line);border-radius:8px;
padding:6px 10px;font-size:12px;color:var(--ink2);white-space:pre;box-shadow:0 6px 18px rgba(0,0,0,.45);font-variant-numeric:tabular-nums}
.tip b{display:block;color:var(--ink);margin-bottom:2px}

@media (max-width:640px){
.bar-in{padding:12px 14px}.ctrls{width:100%}.pick{flex:1}.pick select{flex:1;min-width:0}
main{padding:12px 14px 28px;gap:12px}.row{gap:12px}.card{padding:16px}
.hl{font-size:24px}.facts{flex-basis:100%}
.kpi{flex-basis:100%}.kpi .v{font-size:38px}
.lost{order:-1}  /* on a phone the drops and their causes come before the charts */
.chart .tk{font-size:17px}.chart .el{font-size:16px}.chart .odd{display:none}
.stack thead{display:none}.stack tr{display:block;padding:10px 0;border-bottom:1px solid var(--line)}
.stack td{display:flex;justify-content:space-between;gap:12px;border:0;padding:3px 0;white-space:normal;text-align:right}
.stack td[data-label]::before{content:attr(data-label);color:var(--muted);font-size:12px;text-align:left}
.stack td:first-child{display:block;text-align:left;font-size:15px}
.comp td.ob,.comp th.ob{display:none}.comp td{padding:9px 4px}.comp .delta{display:block;min-width:0}.comp th{white-space:normal;padding:10px 4px}
}
"""

ICON_BOX = ('<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 8l-9-5-9 5 9 5 9-5z"/>'
            '<path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/></svg>')
ICON_AD = ('<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
           'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11v2a1 1 0 0 0 1 1h3l5 4V6L7 10H4a1 1 0 0 0-1 1z"/>'
           '<path d="M16 9a3 3 0 0 1 0 6"/><path d="M19 6a7 7 0 0 1 0 12"/></svg>')
ICON_CHECK = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>')
ICON_WARN = ('<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" '
             'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 8v5"/><path d="M12 17h.01"/>'
             '<circle cx="12" cy="12" r="9"/></svg>')
CAUSE_ICON = {"stock": ICON_BOX, "competitor": ICON_AD, "our_ads": ICON_AD}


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
    pad = max((hi - lo) * 0.2, 0.004)
    lo, hi = lo - pad, hi + pad
    n = len(vals)
    segs, cur, last = [], [], None
    for i, v in enumerate(vals):
        if v is None:
            if cur:
                segs.append(cur)
            cur = []
            continue
        last = (i / (n - 1) * 200, 36 - (v - lo) / (hi - lo) * 36)
        cur.append(f"{last[0]:.1f},{last[1]:.1f}")
    if cur:
        segs.append(cur)
    lines = "".join(f'<polyline points="{" ".join(s)}" fill="none" stroke="{color}" stroke-width="2" '
                    f'vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>' for s in segs)
    dot = f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="3" fill="{color}"/>' if vals[-1] is not None else ""
    return f'<svg class="spark" viewBox="0 -3 200 42" preserveAspectRatio="none" aria-hidden="true">{lines}{dot}</svg>'


def axis_day(d, first):
    dt = date.fromisoformat(d)
    return f"{dt.day} {dt.strftime('%b')}" if first or dt.day == 1 else str(dt.day)


def line_chart(lines, key, markers, title, color, height=230):
    """One measure (organic OR sponsored) on its own scale, fitted to its range with labelled gridlines.
    lines = [(label, points)]: the first bold, the rest thin and dashed. A gap means the day wasn't measured, never 0."""
    W, L, R, T, B = 640, 44, 104, 14, 26
    days = [d for d, _ in lines[0][1]]
    n = len(days)
    vals = [s[key] for _, pts in lines for _, s in pts if s["measured"]]
    if n < 2 or not vals:
        return '<p class="hint">Not enough measured days to draw a trend.</p>'
    lo_v, hi_v = min(vals), max(vals)
    pad = max((hi_v - lo_v) * 0.15, 0.005)
    for step in (0.0025, 0.005, 0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.25):
        bot = max(0, math.floor((lo_v - pad) / step + 1e-9))
        top_k = math.ceil((hi_v + pad) / step - 1e-9)
        if top_k - bot <= 5:
            break
    base, top = bot * step, top_k * step
    dec = 0 if abs(step * 100 - round(step * 100)) < 1e-9 else 1
    x = lambda i: L + i * (W - L - R) / (n - 1)
    y = lambda v: T + (1 - (v - base) / (top - base)) * (height - T - B)
    out = [f'<svg class="chart" viewBox="0 0 {W} {height}" role="img" aria-label="{h(title)}"><title>{h(title)}</title>']
    for k in range(bot, top_k + 1):
        g = k * step
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(g):.1f}" y2="{y(g):.1f}" stroke="var(--grid)"/>'
                   f'<text class="tk" x="{L - 8}" y="{y(g) + 4:.1f}" text-anchor="end">{g * 100:.{dec}f}%</text>')
    marks = [d for d in markers if d in days]
    every = max(1, math.ceil(n / 15))
    for i, d in enumerate(days):
        if i % every == 0 or i == n - 1:
            cls = "tk" + (" on" if d in marks else "") + (" odd" if (i // every) % 2 and i != n - 1 and d not in marks else "")
            out.append(f'<text class="{cls}" x="{x(i):.1f}" y="{height - 6}" text-anchor="middle">{axis_day(d, i == 0)}</text>')
    for d in marks:
        i = days.index(d)
        out.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{T - 6}" y2="{height - B}" stroke="var(--ink)" '
                   f'stroke-opacity=".7" stroke-dasharray="2 3"/>')
    ends = []
    for j, (label, pts) in enumerate(lines):
        by_day = dict(pts)
        segs, cur, last = [], [], None
        for i, d in enumerate(days):
            s = by_day.get(d)
            if not s or not s["measured"]:
                if cur:
                    segs.append(cur)
                cur = []
                continue
            cur.append((x(i), y(s[key])))
            last = (y(s[key]), s[key]) if i == n - 1 else None
        if cur:
            segs.append(cur)
        width, dash, op = ("2.6", "", "1") if j == 0 else ("1.4", "4 4" if j == 1 else "1 3", ".65")
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        for seg in segs:
            pts_txt = " ".join(f"{a:.1f},{b:.1f}" for a, b in seg)
            out.append(f'<polyline points="{pts_txt}" fill="none" stroke="{color}" stroke-width="{width}" '
                       f'stroke-linejoin="round" stroke-linecap="round" opacity="{op}"{dash_attr}/>')
        if last:
            ends.append([last[0], label, last[1], j])
    if ends and ends[0][3] == 0:
        out.append(f'<circle cx="{x(n - 1):.1f}" cy="{ends[0][0]:.1f}" r="4" fill="{color}"/>')
    # line labels at the right edge, nudged apart so they never overlap
    ends.sort()
    for k in range(1, len(ends)):
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + 15)
    for k in range(len(ends) - 1, -1, -1):
        cap = height - B + 4 if k == len(ends) - 1 else ends[k + 1][0] - 15
        ends[k][0] = min(ends[k][0], cap)
    for yy, label, v, j in ends:
        style = f'fill="{color}" font-weight="700"' if j == 0 else 'fill="var(--muted)"'
        out.append(f'<text class="el" x="{W - R + 10}" y="{yy + 4:.1f}" {style}>{h(label)} {v * 100:.1f}%</text>')
    out.append(f'<line class="cur" x1="0" x2="0" y1="{T - 6}" y2="{height - B}"/></svg>')
    # the same numbers, for the hover read-out (the page's script; without it the chart is still complete)
    data = {"w": W, "x": [round(x(i), 1) for i in range(n)], "dates": [nice(d) for d in days],
            "series": [{"label": label, "vals": [round(dict(pts)[d][key], 5) if d in dict(pts) and dict(pts)[d]["measured"] else None
                                                 for d in days]} for label, pts in lines]}
    return f'<div class="chartwrap" data-chart="{h(json.dumps(data))}">{"".join(out)}<div class="tip" hidden></div></div>'


def dumbbell(before, after):
    """Organic share before -> after a drop, on a track from 0. Numbers are in the line under it."""
    top = max(0.4, max(before, after) * 1.15)
    bx, ax = before / top * 100, after / top * 100
    lo, hi = min(bx, ax), max(bx, ax)
    up = " up" if after > before else ""
    return (f'<div class="db" aria-hidden="true"><div class="t"></div><div class="gap{up}" style="left:{lo:.1f}%;width:{hi - lo:.1f}%"></div>'
            f'<div class="b" style="left:{bx:.1f}%"></div><div class="a{up}" style="left:{ax:.1f}%"></div></div>')


def share_cell(c, key):
    s = c["now"]
    if not s["measured"]:
        return "n/a" if s.get("no_results") else "not measured"
    return pct(s[key])


def link(brand, day, label):
    return f'<a href="/?{urlencode({"brand": brand, "day": day})}">{h(label)}</a>'


def head(title):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark">'
            f'<title>{h(title)}</title><style>{CSS}</style></head><body>')


def plural(n, word):
    return f'{n} {word}{"s" if n != 1 else ""}'


def join(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def hero_title(b):
    """The headline in one short line, from the same fields as morning.headline(); its full sentences are
    split across the chips, the facts and the KPI strip."""
    o = b["overall"]
    if not o["now"]["measured"]:
        return b["headline"][0]
    now, ch = o["now"], o.get("change")
    fell = bool(ch) and ch["organic"] <= -0.005
    if not ch:
        t = f"Organic share {pct(now['organic'])}"
    elif abs(ch["organic"]) < 0.005:
        t = f"Organic share steady at {pct(now['organic'])}"
    else:
        t = f"Organic share {'fell' if fell else 'up'} {abs(ch['organic']) * 100:.1f} pts"
    drops = b["drops"][:2]
    sk = b["stock"]
    if drops and fell:
        # the drops are where the fall came from
        by_city = {}
        for d in drops:
            by_city.setdefault(d["city"], []).append(d["keyword"])
        return t + " — " + " and ".join(f"{join(k)} in {c}" for c, k in by_city.items()) + "."
    if drops:
        # overall steady or up, but a keyword still dropped: say both, so the rise doesn't read as the drop's cause
        return (t + " overall, but " + " and ".join(
            f'{d["keyword"]} in {d["city"]} dropped {abs(d["explain"]["ours"]["organic"]) * 100:.1f} pts' for d in drops) + ".")
    but = "and" if fell else "but"   # a fall plus a stockout point the same way
    if sk["confirmed"]:
        n = len(sk["confirmed"])
        return t + f", {but} {plural(n, 'product')} {'are' if n > 1 else 'is'} out of stock where {'they usually sit' if n > 1 else 'it usually sits'} on the first screen."
    if b["watch"]:
        return t + f", with {plural(len(b['watch']), 'new dip')} to watch."
    if sk["confirmed_low"]:
        n = len(sk["confirmed_low"])
        return t + f", {but} {plural(n, 'product')} rarely on the first screen {'are' if n > 1 else 'is'} out of stock."
    return t + "."


def hero_chips(b):
    """One chip per distinct cause across the top drops, stock first (the headline's order)."""
    chips, seen = [], set()
    for d in b["drops"][:2]:
        for c in d["causes"]:
            key = (c["kind"], c.get("title") or c.get("brand"))
            if key in seen:
                continue
            seen.add(key)
            if c["kind"] == "stock":
                text = f'{c["title"]} out of stock at {plural(len(c["stores"]), "store")}'
            elif c["kind"] == "competitor":
                text = f'{c["brand"]} {"bought the ad slots" if c["bought"] else "out-ranked us"}'
            else:
                text = "We lost our own ad slots"
            chips.append((0 if c["kind"] == "stock" else 1, c["kind"], text))
    if not b["drops"]:
        # flagged for stock alone: name the most visible confirmed stockouts (the table below has them all)
        for r in b["stock"]["confirmed"][:2]:
            chips.append((0, "stock", f'{short_title(r["title"], b["brand"])} out of stock at {r["store_name"]}'))
    chips.sort(key=lambda t: t[0])
    return "".join(f'<span class="chip {"stock" if k == "stock" else "ads"}"><span class="ic">{CAUSE_ICON[k]}</span>{h(t)}</span>'
                   for _, k, t in chips)


def suggestions(b):
    """Questions worth asking today, from what the page shows. Clicking one asks it."""
    brand, out = b["brand"], []
    if b["drops"]:
        d = b["drops"][0]
        out.append(f"Why did {brand} drop on {d['keyword']} in {d['city']}?")
    if b["keywords"]:
        out.append(f"How did {brand} do on {b['keywords'][0]['keyword']} this week?")
    rivals = [r for r in (b.get("competitors") or {}).get("All cities", [])
              if r["brand"] != brand and r.get("change") and r["change"]["organic"] >= 0.005]
    if rivals:
        out.append(f"Where is {max(rivals, key=lambda r: r['change']['organic'])['brand']} gaining on {brand}?")
    if b["stock"]["confirmed"]:
        out.append(f"Which {brand} products are out of stock right now?")
    return out[:4]


def ask_card(b):
    """The ask-box on the dashboard. With the page's script it answers in place (/ask.json); without it the form
    opens the /ask page. With no key it says so and what to set."""
    off = b.get("ask_unavailable")
    dis = " disabled" if off else ""
    sugg = "".join(f'<button type="button" class="sq" data-ask="{h(q)}"{dis}>{h(q)}</button>' for q in suggestions(b))
    return (f'<section class="card askcard" id="ask"><div class="ch"><h2>Ask about this data</h2>'
            f'<span class="hint">answers show their working</span></div>'
            f'<form class="askf" method="get" action="/ask" id="askform"><input id="q" name="q" maxlength="300" required{dis} '
            f'placeholder="How did we do on protein bar this week?" aria-label="Question" autocomplete="off">'
            f'<button{dis}>Ask</button></form>'
            + (f'<details class="setup"><summary><b>Ask-box is off:</b> the server was started without an API key.</summary>'
               f'<p>{h(off)}</p></details>' if off else "")
            + (f'<div class="sugg"><span class="label">Try</span>{sugg}</div>' if sugg else "") + '</section>')


ANSWER_PANEL = ('<section class="card anspanel" id="answer" hidden aria-live="polite"><div class="ch"><h2>Answer</h2>'
                '<span class="hint" id="ans-q"></span><button type="button" class="x" id="ans-close" aria-label="Close answer">×</button>'
                '</div><div id="ans-body"></div><details class="more" id="ans-trace-wrap" hidden><summary id="ans-trace-sum"></summary>'
                '<ul class="trace" id="ans-trace"></ul><p class="hint">These calls are recorded by the server, not described by '
                'the model. Every number in the answer should appear in one of them.</p></details></section>')


def competitors_card(b):
    """Every brand on the first screen, organic (owned) biggest first, sponsored beside it, never added. One tab per scope."""
    scopes = b.get("competitors") or {}
    if not scopes:
        return ""
    tabs, panels = [], []
    for i, (scope, rows) in enumerate(scopes.items()):
        tabs.append(f'<button type="button" class="seg{" on" if i == 0 else ""}" data-tab="{i}" role="tab" '
                    f'aria-selected="{"true" if i == 0 else "false"}">{h(scope)}</button>')
        top = max([r["now"]["organic"] for r in rows] + [0.0001])
        trs = "".join(
            f'<tr class="{"me" if r["brand"] == b["brand"] else ""}"><td class="br">'
            + (f'<b>{h(r["brand"])}</b> <span class="you">you</span>' if r["brand"] == b["brand"] else link(r["brand"], b["day"], r["brand"]))
            + f'</td><td class="ob"><div class="obar"><i style="width:{r["now"]["organic"] / top * 100:.1f}%"></i></div></td>'
              f'<td class="r"><b>{pct(r["now"]["organic"])}</b> {delta((r.get("change") or {}).get("organic"))}</td>'
              f'<td class="r"><span class="sp">{pct(r["now"]["sponsored"])}</span> {delta((r.get("change") or {}).get("sponsored"))}</td></tr>'
            for r in rows)
        panels.append(f'<div class="tabp" data-panel="{i}"{"" if i == 0 else " hidden"}><div class="tw"><table class="comp">'
                      f'<thead><tr><th>Brand</th><th class="ob"></th><th class="r">Organic · vs 7 days</th><th class="r">Sponsored</th>'
                      f'</tr></thead><tbody>{trs}</tbody></table></div></div>')
    return (f'<section class="card compcard"><div class="ch"><h2>Competitors</h2><span class="hint">first-screen share yesterday · '
            f'click a brand for its view</span></div><div class="filters" role="tablist">{"".join(tabs)}</div>{"".join(panels)}</section>')


# Progressive enhancement only: every number is in the HTML already. No libraries, nothing fetched but /ask.json.
JS = r"""
(function(){
var f=document.getElementById('askform'),q=document.getElementById('q'),panel=document.getElementById('answer');
function rich(el,t){el.textContent='';t.split(/(\*\*[^*]+\*\*)/).forEach(function(p){if(/^\*\*[^*]+\*\*$/.test(p)){var b=document.createElement('b');b.textContent=p.slice(2,-2);el.appendChild(b);}else el.appendChild(document.createTextNode(p));});}
function ask(text){
  if(!text||!f)return; q.value=text;
  var body=document.getElementById('ans-body'),tw=document.getElementById('ans-trace-wrap'),tl=document.getElementById('ans-trace'),btn=f.querySelector('button');
  panel.hidden=false; document.getElementById('ans-q').textContent='“'+text+'”'; tw.hidden=true; tw.open=false; tl.textContent='';
  body.innerHTML='<p class="working"><span class="dot"></span><span class="dot"></span><span class="dot"></span> Working it out from the data (10–30 s)</p>';
  panel.scrollIntoView({behavior:'smooth',block:'nearest'}); btn.disabled=true;
  fetch('/ask.json?q='+encodeURIComponent(text)).then(function(r){return r.json();}).then(function(d){
    body.textContent=''; var p=document.createElement('p');
    if(d.answer){p.className='answer';rich(p,d.answer);}else{p.className=d.unavailable?'setup':'answer err';p.textContent=d.unavailable||d.error||'No answer.';}
    body.appendChild(p);
    if(d.trace&&d.trace.length){tw.hidden=false;document.getElementById('ans-trace-sum').textContent='How I got this · '+d.trace.length+' tool call'+(d.trace.length>1?'s':'');
      d.trace.forEach(function(t){var li=document.createElement('li'),s=document.createElement('span'),c=document.createElement('code'),g=document.createElement('div');
        s.className=t.ok?'ok':'bad';s.textContent=t.ok?'✓ ':'✗ ';c.textContent=t.tool+'('+Object.keys(t.input).map(function(k){return k+'='+t.input[k];}).join(', ')+')';
        g.className='sub';g.textContent=t.digest;li.appendChild(s);li.appendChild(c);li.appendChild(g);tl.appendChild(li);});}
  }).catch(function(){body.textContent='';var p=document.createElement('p');p.className='answer err';p.textContent='Could not reach the server.';body.appendChild(p);})
  .then(function(){btn.disabled=!!q.disabled;});
}
if(f)f.addEventListener('submit',function(e){e.preventDefault();ask(q.value.trim());});
document.addEventListener('click',function(e){
  var t=e.target.closest('[data-ask]');
  if(t){e.preventDefault(); if(!q||q.disabled){document.getElementById('ask').scrollIntoView({behavior:'smooth',block:'center'});return;} ask(t.getAttribute('data-ask'));return;}
  t=e.target.closest('[data-tab]');
  if(t){var c=t.closest('section');c.querySelectorAll('[data-tab]').forEach(function(x){x.classList.toggle('on',x===t);x.setAttribute('aria-selected',x===t);});
    c.querySelectorAll('[data-panel]').forEach(function(p){p.hidden=p.getAttribute('data-panel')!==t.getAttribute('data-tab');});return;}
  t=e.target.closest('[data-filter]');
  if(t){var s=t.closest('section'),v=t.getAttribute('data-filter');s.querySelectorAll('[data-filter]').forEach(function(x){x.classList.toggle('on',x===t);});
    s.querySelectorAll('tbody tr').forEach(function(r){r.hidden=!!v&&(' '+r.getAttribute('data-dir')+' ').indexOf(' '+v+' ')<0;});return;}
  t=e.target.closest('button.sort');
  if(t){var tb=t.closest('table'),col=+t.getAttribute('data-col'),asc=t.getAttribute('data-dir')!=='asc';
    tb.querySelectorAll('button.sort').forEach(function(x){x.removeAttribute('data-dir');});t.setAttribute('data-dir',asc?'asc':'desc');
    var rows=[].slice.call(tb.tBodies[0].rows);
    rows.sort(function(a,b){var x=a.cells[col].getAttribute('data-s'),y=b.cells[col].getAttribute('data-s');
      if(x===''||x===null)return 1; if(y===''||y===null)return -1;
      var nx=parseFloat(x),ny=parseFloat(y),r=(isNaN(nx)||isNaN(ny))?x.localeCompare(y):nx-ny; return asc?r:-r;});
    rows.forEach(function(r){tb.tBodies[0].appendChild(r);});}
  var x=e.target.closest('#ans-close'); if(x)panel.hidden=true;
});
document.querySelectorAll('.chartwrap').forEach(function(w){
  var d=JSON.parse(w.getAttribute('data-chart')),svg=w.querySelector('svg'),cur=svg.querySelector('.cur'),tip=w.querySelector('.tip');
  function show(ev){var r=svg.getBoundingClientRect(),vx=(ev.clientX-r.left)/r.width*d.w,i=0;
    d.x.forEach(function(x,k){if(Math.abs(x-vx)<Math.abs(d.x[i]-vx))i=k;});
    cur.setAttribute('x1',d.x[i]);cur.setAttribute('x2',d.x[i]);cur.style.visibility='visible';
    tip.textContent='';var h=document.createElement('b');h.textContent=d.dates[i];tip.appendChild(h);
    d.series.forEach(function(s){var row=document.createElement('div'),v=s.vals[i];row.textContent=s.label+'  '+(v===null?'not measured':(v*100).toFixed(1)+'%');tip.appendChild(row);});
    tip.hidden=false;var px=d.x[i]/d.w*r.width,tw=tip.offsetWidth;tip.style.left=Math.max(0,Math.min(px+12,r.width-tw))+'px';}
  svg.addEventListener('pointermove',show);svg.addEventListener('pointerdown',show);
  svg.addEventListener('pointerleave',function(){tip.hidden=true;cur.style.visibility='hidden';});
});
})();
"""


def render(b):
    brand = b["brand"]
    o = b["overall"]
    pts_all = b["trend"]["All cities"]
    st = b["status"]
    me = b["measured"]

    # ---- top bar: brand, day stepper, brand picker, measured status ----
    crawled = ""
    if b["crawled_at"]:
        crawled = " · crawled " + datetime.fromisoformat(b["crawled_at"]).astimezone().strftime("%d %b %H:%M")
    def step_link(day, arrow, word):
        return (f'<a href="/?{urlencode({"brand": brand, "day": day})}" title="{h(nice(day))}">{arrow}'
                f'<span class="sr">{word} day: {h(nice(day))}</span></a>')
    nav = ((step_link(b["prev_day"], "‹", "Previous") if b["prev_day"] else '<span class="off" aria-hidden="true">‹</span>')
           + f'<span class="cur">{h(b["day_nice"])}</span>'
           + (step_link(b["next_day"], "›", "Next") if b["next_day"]
              else '<span class="off" title="latest day">›<span class="sr">latest</span></span>'))
    opts = "".join(f'<option{" selected" if x == brand else ""}>{h(x)}</option>' for x in b["brands"])
    picker = (f'<form class="pick" method="get" action="/"><input type="hidden" name="day" value="{h(b["day"])}">'
              f'<label for="brand">Brand</label><select id="brand" name="brand" onchange="this.form.submit()">{opts}</select>'
              f'<noscript><button>Go</button></noscript></form>')
    trusted = [c for c in me["cities"] if c["trusted"]]
    if me["cities"] and len(trusted) == len(me["cities"]):
        mstat = f'<a class="mstat" href="#quality"><span class="ic">{ICON_CHECK}</span>Data complete</a>'
    elif trusted:
        mstat = f'<a class="mstat part" href="#quality"><span class="ic">{ICON_WARN}</span>Partly measured</a>'
    else:
        mstat = f'<a class="mstat none" href="#quality"><span class="ic">{ICON_WARN}</span>Not measured</a>'
    p = [head(f"{brand} · morning brief"),
         f'<header class="bar"><div class="bar-in"><div class="id"><span class="word">{h(brand)}</span>'
         f'<span class="idsub">QuickShelf · morning brief{h(crawled)}</span></div>'
         f'<div class="ctrls"><nav class="step" aria-label="Day">{nav}</nav>{picker}{mstat}</div></div></header>',
         '<main>']

    # ---- the insight: what happened, why, since when ----
    drops = b["drops"]
    facts = ""
    if drops:
        since = min(d["explain"]["since"] or b["day"] for d in drops[:2])
        n_days = max(len(d["explain"]["after_days"]) for d in drops[:2])
        facts = (f'<div class="facts"><div class="fact"><div class="label">Since</div><div class="v">{h(nice(since))}</div>'
                 f'<div class="s">{plural(n_days, "day")} running</div></div>'
                 f'<div class="fact"><div class="label">Demand affected</div><div class="v">{b["demand_share"] * 100:.0f}%</div>'
                 f'<div class="s">of tracked searches</div></div></div>')
    chips = hero_chips(b)
    hero = (f'<section class="card hero"><div class="what"><span class="pill {st}">{STATUS[st]}</span>'
            f'<h1 class="hl">{h(hero_title(b))}</h1>' + (f'<div class="chips">{chips}</div>' if chips else "")
            + f'</div>{facts}</section>')
    # the ask-box sits next to the headline; its answer opens right under this row
    p.append(f'<div class="row toprow">{hero}{ask_card(b)}</div>{ANSWER_PANEL}')

    # ---- KPI strip: organic and sponsored always apart ----
    now, ch = o["now"], o.get("change") or {}
    def kpi(label, color, key, note):
        sw = f'<span class="sw" style="background:{color}"></span>'
        if not now["measured"]:
            return f'<div class="kpi"><div class="label">{sw}{label}</div><div class="big"><span class="v nm">not measured</span></div></div>'
        return (f'<div class="kpi"><div class="label">{sw}{label}</div><div class="big"><span class="v">{pct(now[key])}</span>'
                f'{delta(ch.get(key))}</div>{spark(pts_all, key, color)}<div class="note">{note}</div></div>')
    tiles = [kpi("Organic", "var(--org)", "organic", f"share of top-{b['first_screen']} slots · vs previous 7 days"),
             kpi("Sponsored", "var(--spo)", "sponsored", "paid slots · never added to organic")]
    if now["measured"]:
        gap = now["total"] - now["buyable"]
        tot = now["total"] or 1
        tiles.append(f'<div class="kpi"><div class="label">Buyable</div><div class="big"><span class="v">{pct(now["buyable"])}</span></div>'
                     f'<div class="split" aria-hidden="true"><i style="width:{now["buyable"] / tot * 100:.1f}%;background:var(--ink)"></i>'
                     f'<i style="width:{gap / tot * 100:.1f}%;background:var(--down)"></i></div>'
                     f'<div class="note"><b class="down">{gap * 100:.1f} pts</b> listed but out of stock</div></div>')
    else:
        tiles.append('<div class="kpi"><div class="label">Buyable</div><div class="big"><span class="v nm">not measured</span></div></div>')
    cities = []
    for c, cmp_ in b["by_city"].items():
        s, d = cmp_["now"], cmp_.get("change") or {}
        if s["measured"]:
            cities.append(f'<div class="cityr"><b>{h(c)}</b><span class="o">{pct(s["organic"])}</span>{delta(d.get("organic"))}'
                          f'<span class="k">sponsored</span><span class="s">{pct(s["sponsored"])}</span>{delta(d.get("sponsored"))}</div>')
        else:
            cities.append(f'<div class="cityr"><b>{h(c)}</b><span class="nm">not measured: {h(s["reason"])}</span></div>')
    tiles.append(f'<div class="kpi"><div class="label">By city · organic</div><div>{"".join(cities)}</div></div>')
    p.append(f'<section class="kpis" aria-label="Key numbers">{"".join(tiles)}</section>')

    # ---- trend: organic and sponsored each on its own chart and scale ----
    marks = sorted({d["explain"]["since"] for d in drops if d["explain"]["since"]})
    lines = [("All cities", pts_all)] + [(c, b["trend"][c]) for c in b["cities"]]
    mark_txt = f'dotted line · drop started {join([nice(d) for d in marks])}' if marks else "a gap = day not measured"
    trend = (f'<section class="card trend"><div class="ch"><h2>Last {len(pts_all)} days</h2><span class="hint">{h(mark_txt)}</span></div>'
             f'<div class="label"><span class="sw" style="background:var(--org)"></span>Organic share</div>'
             f'{line_chart(lines, "organic", marks, f"{brand} organic share by day", "var(--org)")}'
             f'<div class="label"><span class="sw" style="background:var(--spo)"></span>Sponsored share · own scale</div>'
             f'{line_chart(lines[:1], "sponsored", marks, f"{brand} sponsored share by day", "var(--spo)", 140)}</section>')

    # ---- where we lost ground ----
    rows = []
    for i, d in enumerate(drops, 1):
        e = d["explain"]
        a, z = e["before"], e["after"]
        n_days = len(e["after_days"])
        why = "".join(f'<li class="{h(c["kind"])}"><span class="ic">{CAUSE_ICON[c["kind"]]}</span><span>{h(c["text"])}</span></li>'
                      for c in d["causes"]) or "<li><span>No single cause stands out.</span></li>"
        why_q = h(f"Why did {brand} drop on {d['keyword']} in {d['city']}?")
        worst = [s for s in d["stores"] if s["organic_change"] is not None][:3]
        worst_txt = " · ".join(f'{h(s["name"])} {signed(s["organic_change"]).replace(" pts", "")} / '
                               f'{signed(s["sponsored_change"])}' for s in worst)
        rows.append(
            f'<div class="drop"><div class="dh"><span class="i">{i:02d}</span><span class="k">{h(d["keyword"])}</span>'
            f'<span class="c">{h(d["city"])} · since {h(nice(e["since"] or b["day"]))} · {plural(n_days, "day")}</span>'
            f'{delta(e["ours"]["organic"])}</div>'
            f'{dumbbell(a["organic"], z["organic"])}'
            f'<div class="dsub"><span>organic {pct(a["organic"])} → <b>{pct(z["organic"])}</b></span>'
            f'<span>sponsored {pct(a["sponsored"])} → {pct(z["sponsored"])} {delta(e["ours"]["sponsored"])}</span></div>'
            f'<ul class="why">{why}</ul>'
            + (f'<div class="stores">Worst stores, organic / sponsored: {worst_txt}</div>' if worst else "")
            + f'<button type="button" class="askbtn" data-ask="{why_q}">Ask why ›</button>'
            + '</div>')
    watch = ", ".join(f'{h(w["keyword"])} in {h(w["city"])} (organic {signed(w["compare"]["change"]["organic"])}, '
                      f'sponsored {signed(w["compare"]["change"]["sponsored"])})' for w in b["watch"]) or "none"
    lost = (f'<section class="card lost"><div class="ch"><h2>Where we lost ground</h2>'
            f'<span class="hint">{plural(len(drops), "confirmed drop")}</span></div>'
            + ("".join(rows) or '<p class="muted">No keyword dropped beyond its normal day-to-day range.</p>')
            + f'<p class="watch">Watch · started today, not yet confirmed: {watch}</p></section>')
    p.append(f'<div class="row">{trend}{lost}</div>')

    # ---- out of stock: confirmed only, most visible first; the rest folded ----
    sk = b["stock"]
    srows = "".join(
        f'<tr><td class="strong">{h(short_title(r["title"], brand))}</td><td data-label="Store"><span>{h(r["store_name"])}'
        f'<span class="muted"> · {h(r["city"])}</span></span></td><td data-label="Since">{h(nice(r["since"]))}</td>'
        f'<td data-label="Days" title="{h(r["evidence"])}"><span class="badge">{r["days_running"]}d</span></td>'
        f'<td data-label="Usual spot">#{h(r["usual_best_position"])}</td>'
        f'<td class="strong" data-label="First-screen demand">{r["usual_first_screen_demand"] / 1000:.0f}k searches/mo</td></tr>'
        for r in sk["confirmed"][:5])
    table = (f'<div class="tw"><table class="stack"><thead><tr><th>Product</th><th>Store</th><th>Since</th>'
             f'<th>Days</th><th>Usual spot</th><th>First-screen demand</th></tr></thead><tbody>{srows}</tbody></table></div>'
             if srows else '<p class="muted">No confirmed stockouts of products that usually sit on the first screen.</p>')
    more = []
    if len(sk["confirmed"]) > 5:
        more.append(f'{len(sk["confirmed"]) - 5} more confirmed')
    if sk["confirmed_low"]:
        more.append(f'{len(sk["confirmed_low"])} rarely on the first screen')
    if sk["seen"]:
        more.append(f'{len(sk["seen"])} seen once (usually stock noise)')
    rest = sk["confirmed"][5:] + sk["confirmed_low"] + sk["seen"]
    detail = "".join(f'<tr><td>{h(short_title(r["title"], brand))}</td><td>{h(r["store_name"])}</td><td>{h(nice(r["since"]))}</td>'
                     f'<td class="r">{r["days_running"]}</td><td class="wrap">{h(r["evidence"])}</td></tr>' for r in rest)
    fold = (f'<details class="more"><summary>+ {" · ".join(more)}</summary><div class="tw"><table><thead><tr><th>Product</th>'
            f'<th>Store</th><th>Since</th><th class="r">Days</th><th>Evidence</th></tr></thead><tbody>{detail}</tbody></table></div>'
            f'<p>"Seen once" means one search showed it out of stock. Most products appear in only one search, and one-off '
            f'out-of-stock flags are common, so these are listed, not alerted.</p></details>' if more else "")
    oos = (f'<section class="card oos"><div class="ch"><h2>Out of stock</h2><span class="hint">confirmed · most visible first</span>'
           f'</div>{table}{fold}</section>')
    p.append(f'<div class="row">{competitors_card(b)}{oos}</div>')

    # ---- keywords x city: organic tinted by its change, sponsored beside it ----
    kw = {}
    for k in b["keywords"]:
        kw.setdefault(k["keyword"], {"volume": set()})
        kw[k["keyword"]]["volume"].add(k["volume"])
        kw[k["keyword"]][k["city"]] = k
    def cell(k, key, name, city):
        if k is None or not k["now"]["measured"]:
            return f'<td class="na" data-s="">{share_cell(k, key) if k else "not measured"}</td>'
        d = (k.get("change") or {}).get(key)
        sort = f' data-s="{d if d is not None else ""}"'
        if key == "sponsored":
            return f'<td class="s"{sort}>{pct(k["now"][key])} {delta(d)}</td>'
        a = min(abs(d) / 0.10, 1) * 0.30 if d is not None and abs(d) >= 0.005 else 0
        bg = f' style="background:rgba(var(--{"down" if d < 0 else "up"}-rgb),{a:.2f})"' if a else ""
        q = h(f"How did {brand} do on {name} in {city} this week?")
        return f'<td class="o"{bg}{sort} data-ask="{q}" title="Ask about {h(name)} in {h(city)}"><b>{pct(k["now"][key])}</b> {delta(d)}</td>'
    def direction(v):
        ds = [(v[c].get("change") or {}).get("organic") for c in cs if v.get(c) and v[c]["now"]["measured"]]
        return " ".join(x for x, hit in (("down", any(d is not None and d <= -0.005 for d in ds)),
                                         ("up", any(d is not None and d >= 0.005 for d in ds))) if hit)
    cs = b["cities"]
    body = "".join(
        f'<tr data-dir="{direction(v)}"><td class="kw" data-s="{h(name)}">{h(name)}</td>'
        f'<td class="vol" data-s="{max(v["volume"])}">{" / ".join(f"{x / 1000:.1f}k" for x in sorted(v["volume"]))}</td>'
        + "".join(cell(v.get(c), "organic", name, c) for c in cs) + "".join(cell(v.get(c), "sponsored", name, c) for c in cs) + "</tr>"
        for name, v in kw.items())
    th = lambda i, label, cls="": f'<th class="{cls}"><button type="button" class="sort" data-col="{i}">{label}</button></th>'
    heat = (f'<section class="card heat"><div class="ch"><h2>Keywords × city</h2><span class="legend">'
            f'<span><i style="background:rgba(var(--down-rgb),.3)"></i>lost share</span>'
            f'<span><i style="background:rgba(var(--up-rgb),.3)"></i>gained</span><span>vs previous 7 days</span></span></div>'
            f'<div class="filters" role="group" aria-label="Show keywords"><button type="button" class="seg on" data-filter="">All</button>'
            f'<button type="button" class="seg" data-filter="down">Lost share</button><button type="button" class="seg" data-filter="up">Gained</button>'
            f'<span class="hint">click a header to sort · click a cell to ask about it</span></div>'
            f'<div class="tw"><table class="kwt"><thead><tr>{th(0, "Keyword")}{th(1, "Searches/mo", "r")}'
            + "".join(th(2 + i, f"{h(c)} · organic") for i, c in enumerate(cs))
            + "".join(th(2 + len(cs) + i, f"{h(c)} · sponsored") for i, c in enumerate(cs))
            + f'</tr></thead><tbody>{body}</tbody></table></div></section>')

    # ---- ask + data quality ----
    n_warn = sum(c["level"] in ("warn", "fail") for c in b["checks"])
    cov = "".join(f'<div class="cov"><span>{h(c["city"])}</span><span>{c["measured"]}/{c["of"]} first screens '
                  + ('<span class="ok">✓</span>' if c["trusted"] else '<span class="bad">✗ too few, numbers hidden</span>')
                  + '</span></div>' for c in me["cities"])
    checks = "".join(f'<li><span class="lvl {h(c["level"])}">{h(c["level"])}</span><span>{h(c["summary"])}</span></li>'
                     for c in b["checks"])
    dq = (f'<section class="card" id="quality"><div class="ch"><h2>Data quality</h2>'
          f'<span class="wpill{"" if n_warn else " zero"}">{plural(n_warn, "warning")}</span></div>{cov}'
          + (f'<ul class="notes">{"".join(f"<li>{h(n)}</li>" for n in me["notes"])}</ul>' if me["notes"] else "")
          + f'<details class="more"><summary>All data checks</summary><ul class="checks">{checks}</ul></details></section>')
    p.append(f'<div class="row">{heat}<div class="side">{dq}</div></div>')

    p.append(f'<footer>First screen = positions 1–{b["first_screen"]}. Shares are weighted by each keyword\'s monthly searches; '
             f'each physical store counts once. Organic and sponsored are never added together on this page. '
             f'A number is shown only when at least 90% of the first screens behind it were measured.</footer>'
             f'</main><script>{JS}</script></body></html>')
    return "".join(p)


def ask_form(unavailable=None, q=""):
    dis = " disabled" if unavailable else ""
    return (f'<section class="card ask"><div class="ch"><h2>Ask about this data</h2></div>'
            f'<form class="askf" method="get" action="/ask"><input name="q" value="{h(q)}" maxlength="300" required{dis} '
            f'placeholder="How did we do on protein bar this week?" aria-label="Question"><button{dis}>Ask</button></form>'
            + (f'<p class="setup">{h(unavailable)}</p>' if unavailable else
               '<p class="hint" style="margin:10px 0 0">Answers use the same numbers as this page and show how they '
               'were worked out. Takes 10-30 seconds.</p>') + '</section>')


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


def simple_bar(title, back=True):
    nav = ('<nav class="step" aria-label="Back"><a href="/" style="width:auto;padding:0 12px;font-size:13.5px">‹ Morning brief</a></nav>'
           if back else "")
    return f'<header class="bar"><div class="bar-in"><div class="id"><span class="word">{h(title)}</span></div>{nav}</div></header>'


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
    elif (result or {}).get("error"):
        body = f'<p class="answer err">{h(result["error"])}</p>'
    elif unavailable:
        body = ""   # no key set: the form above already shows the grey setup note; no error, no empty answer
    else:
        body = '<p class="answer err">No answer.</p>'
    meta = ""
    if result and result.get("usage"):
        u = result["usage"]
        meta = (f'{h(result.get("provider"))} · {h(result.get("model"))} · {result.get("turns", "?")} step(s) · '
                f'{u["input"]:,} in / {u["output"]:,} out tokens')
    return (head("Ask · morning brief") + simple_bar("Ask about this data") + '<main class="plain">'
            + ask_form(unavailable, question)
            + (f'<section class="card"><div class="ch"><h2>Answer</h2></div>{body}</section>' if body else "")
            + (f'<section class="card"><div class="ch"><h2>How I got this · {len(trace)} tool call{"s" if len(trace) != 1 else ""}</h2></div>'
               f'<ul class="trace">{items}</ul><p class="hint">Every number in the answer should appear in a result above. '
               f'These calls are recorded by the server, not described by the model. {meta}</p></section>' if trace or meta else "")
            + '</main></body></html>')


def error_page(title, message):
    return (head(title) + simple_bar("Morning brief", back=False) + '<main class="plain"><section class="card">'
            f'<span class="pill">{h(title)}</span><h1 class="hl" style="font-size:22px">{h(message)}</h1></section></main></body></html>')
