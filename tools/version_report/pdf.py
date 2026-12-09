"""Builds the version & UI report's PDF from reports/cache (tools/version_report/run.py fills it).

    python pdf.py <out.pdf> <chrome.exe>

HTML first (reports/report.html), then printed to PDF by headless Chrome. The PDF is written next to
<out> and then moved over it, so there is only ever one report.
"""
import datetime, html, json, os, re, subprocess, sys
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as R                                    # noqa: E402  (paths, git, the tag list)

REPO = R.REPO
CACHE = R.CACHE
IMG = R.REPORTS / "img"
IMG.mkdir(parents=True, exist_ok=True)
OUT = Path(sys.argv[1])
CHROME = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else R.chrome_path()

TAGS = [t for t in R.tags() if (CACHE / t / "meta.json").is_file()]
if not TAGS:
    sys.exit("No release in reports/cache yet: run tools/version_report/run.py")
META = {t: json.loads((CACHE / t / "meta.json").read_text(encoding="utf-8")) for t in TAGS}
GROUP = {t: META[t].get("group", t) for t in TAGS}
DATES = {t: META[t]["date"] for t in TAGS}
SIZES = {t: META[t].get("sizes", {}) for t in TAGS}
MET = {t: META[t]["metrics"] for t in TAGS}
SHOTS = CACHE                                      # SHOTS / <group> / "shots" / <file>

# ---- changelog entries ----
CL, HEADS = {}, {}
cur = None
for l in (REPO / "CHANGELOG.md").read_text(encoding="utf-8").splitlines():
    m = re.match(r"## \[?(\d+\.\d+\.\d+)", l)
    if m:
        cur = "v" + m[1]; CL[cur] = []; HEADS[cur] = []; continue
    if cur and l.startswith("### "):
        HEADS[cur].append(l[4:].strip()); continue
    if cur and l.startswith("* "):
        s = re.sub(r"\s*\(\[[0-9a-f]{7}\]\([^)]*\)\)", "", l[2:]).strip()
        s = re.sub(r"\*\*([^*]+):\*\*", r"\1:", s)
        if s not in CL[cur]:
            CL[cur].append(s)

INFO = {}
for t in set(GROUP.values()):
    p = SHOTS / t / "shots" / "info.json"
    INFO[t] = json.loads(p.read_text()) if p.exists() else {}

# ---- what changed in each release, as it shows on screen ----
# notes.json: written by hand from the commits, the diffs and the screenshots. A release that is not
# in it gets notes made from its changelog and commits ("Changes", below the changelog).
HAND = json.loads((HERE / "notes.json").read_text(encoding="utf-8"))


def auto_kind(t):
    h = " ".join(HEADS.get(t, [])).lower()
    return "major" if "breaking" in h else "feature" if "feature" in h else "fix" if "fix" in h else "docs"


NOTES = {}
for t in TAGS:
    if t in HAND:
        n = HAND[t]
        NOTES[t] = (n["kind"], n["summary"], n["web"], n["deck"], [])
        continue
    cs = META[t].get("commits", [])
    subj = [re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", c["subject"]) for c in cs]
    summary = "; ".join(x[:1].upper() + x[1:] for x in subj[:2]) or "Release " + t
    NOTES[t] = (auto_kind(t), summary, [], [], [b for c in cs for b in c.get("bullets", [])])

# ---- images: JPEG copies at report size ----
def jpg(src, name, width, q=80):
    src = Path(src)
    if not src.exists():
        return None
    dst = IMG / name
    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
        im = Image.open(src).convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        im.save(dst, "JPEG", quality=q, optimize=True)
    return dst.as_uri()

def kb(b):
    return f"{b / 1024:,.0f}"

def esc(s):
    return html.escape(s)

# ---- charts (single series: no legend; thin bars, rounded data ends, labels only where it matters) ----
GREEN, INK, MUTED, GRID = "#2f9e44", "#1d1f23", "#6b7078", "#e6e8eb"

def bar_chart(values, labels, unit_fmt, title, note, mark=()):
    W, H, L, R, T, B = 720, 230, 52, 8, 18, 46
    vmax = max(values)
    step = 10 ** (len(str(int(vmax))) - 1)
    top = ((int(vmax) // step) + 1) * step
    while top / step > 6:
        step *= 2
    n = len(values)
    bw = (W - L - R) / n
    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="{esc(title)}">']
    y = 0
    while y <= top:
        py = T + (H - T - B) * (1 - y / top)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{py:.1f}" y2="{py:.1f}" stroke="{GRID}" stroke-width="1"/>')
        out.append(f'<text x="{L - 6}" y="{py + 3.5:.1f}" text-anchor="end" font-size="10" fill="{MUTED}">{y:,.0f}</text>')
        y += step
    for i, v in enumerate(values):
        x = L + i * bw + 2
        h = (H - T - B) * v / top
        w = bw - 4
        y0 = H - B
        r = min(4, w / 2, h)
        out.append(f'<path d="M{x:.1f},{y0} V{y0 - h + r:.1f} Q{x:.1f},{y0 - h:.1f} {x + r:.1f},{y0 - h:.1f} H{x + w - r:.1f} '
                   f'Q{x + w:.1f},{y0 - h:.1f} {x + w:.1f},{y0 - h + r:.1f} V{y0} Z" fill="{GREEN}"/>')
        if i in mark:
            out.append(f'<text x="{x + w / 2:.1f}" y="{y0 - h - 4:.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="{INK}">{unit_fmt(v)}</text>')
        out.append(f'<text transform="translate({x + w / 2 + 3:.1f},{y0 + 8}) rotate(-60)" text-anchor="end" font-size="9" fill="{MUTED}">{labels[i][1:]}</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{H - B}" y2="{H - B}" stroke="#b8bcc2" stroke-width="1"/>')
    out.append("</svg>")
    return f'<figure class="chart"><figcaption><b>{esc(title)}</b><span>{esc(note)}</span></figcaption>{"".join(out)}</figure>'

def jumps(vals, k=4):
    d = sorted(range(1, len(vals)), key=lambda i: vals[i] - vals[i - 1], reverse=True)[:k]
    return {0, len(vals) - 1, *d}

# ---- the document ----
built = [t for t in TAGS if SIZES.get(t, {}).get("flash")]
first, last = TAGS[0], TAGS[-1]
css_font = (REPO / "server" / "deck" / "static" / "deck" / "fonts" / "roboto.css").as_uri()
today = datetime.date.today().strftime("%d %B %Y").lstrip("0")
d0 = datetime.datetime.fromisoformat(DATES[first]).strftime("%d %b"); d1 = datetime.datetime.fromisoformat(DATES[last]).strftime("%d %b %Y")

P = []
P.append(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>NDeck - versions and UI comparison</title>
<link rel="stylesheet" href="{css_font}"><style>
@page {{ size: A4; margin: 14mm 13mm 16mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Roboto, "Segoe UI", sans-serif; color: {INK}; font-size: 10.2pt; line-height: 1.45; margin: 0; }}
h1 {{ font-size: 30pt; margin: 0 0 6px; letter-spacing: -.5px; }}
h2 {{ font-size: 16pt; margin: 0 0 8px; padding-bottom: 5px; border-bottom: 2px solid {GREEN}; }}
h3 {{ font-size: 11.5pt; margin: 14px 0 6px; }}
p {{ margin: 0 0 8px; }}
.page {{ break-before: page; }}
.muted {{ color: {MUTED}; }}
.cover {{ height: 255mm; display: flex; flex-direction: column; justify-content: space-between; }}
.brand {{ display: flex; align-items: center; gap: 12px; font-weight: 800; font-size: 15pt; letter-spacing: 3px; }}
.logo {{ width: 42px; height: 42px; border-radius: 9px; background: #39d353; color: #0b0b0c; display: grid; place-items: center; font-size: 26pt; font-weight: 900; letter-spacing: 0; }}
.cover img {{ width: 100%; border-radius: 8px; border: 1px solid #d0d4d9; }}
.tiles {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 14px 0; }}
.tile {{ border: 1px solid #dfe2e6; border-radius: 8px; padding: 10px 12px; }}
.tile b {{ display: block; font-size: 19pt; line-height: 1.1; }}
.tile span {{ color: {MUTED}; font-size: 8.8pt; }}
table {{ border-collapse: collapse; width: 100%; font-size: 8.4pt; }}
th, td {{ padding: 3.4px 5px; border-bottom: 1px solid #e6e8eb; text-align: right; white-space: nowrap; }}
th {{ font-weight: 600; color: {MUTED}; border-bottom: 1.5px solid #b8bcc2; vertical-align: bottom; white-space: normal; }}
th:first-child, td:first-child, th:nth-child(2), td:nth-child(2), th:nth-child(3), td:nth-child(3) {{ text-align: left; }}
tr.grp td {{ background: #f6f7f8; }}
.kind {{ display: inline-block; padding: 0 6px; border-radius: 9px; font-size: 7.8pt; font-weight: 600; }}
.k-major {{ background: #fde2e2; color: #9b1c1c; }} .k-feature {{ background: #dcf5e1; color: #1b6e2c; }}
.k-fix {{ background: #e3ecfb; color: #1e4fa3; }} .k-docs {{ background: #eceef0; color: #4b5058; }}
.chart {{ margin: 8px 0 14px; }} .chart figcaption {{ display: flex; flex-direction: column; margin-bottom: 4px; }}
.chart figcaption span {{ color: {MUTED}; font-size: 8.8pt; }}
.ver-head {{ display: flex; align-items: baseline; gap: 10px; }}
.ver-head h2 {{ flex: 1; }}
.shot {{ width: 100%; border-radius: 6px; border: 1px solid #c9cdd2; display: block; }}
.row {{ display: grid; gap: 10px; margin-top: 8px; }}
.cols2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
.cols2 ul, .notes ul {{ margin: 2px 0 6px; padding-left: 16px; }} li {{ margin-bottom: 2px; }}
.cap {{ font-size: 8pt; color: {MUTED}; margin-top: 2px; }}
.thumbs {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 8px; }}
.thumbs figure, .gallery figure {{ margin: 0; break-inside: avoid; }}
.gallery {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px 10px; }}
.gallery b {{ font-size: 9pt; }}
.mini {{ border: 1px solid #dfe2e6; border-radius: 8px; padding: 8px 12px; margin: 8px 0; break-inside: avoid; }}
.mini h3 {{ margin: 0 0 3px; display: flex; gap: 8px; align-items: center; }}
.mono {{ font-family: Consolas, monospace; font-size: 8.6pt; background: #f4f5f6; padding: 6px 8px; border-radius: 6px; white-space: pre; }}
.phone img {{ max-height: 105mm; object-fit: cover; object-position: top; }}
.phone {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; align-items: start; }}
</style></head><body>""")

cover_img = jpg(SHOTS / GROUP[last] / "shots" / "keys.png", f"cover_{last}.jpg", 1440, 82)
old_img = jpg(SHOTS / GROUP[first] / "shots" / "keys.png", f"cover_{first}.jpg", 1440, 82)
fw0, fw1 = SIZES.get(first, {}), SIZES.get(last, {})
P.append(f"""<section class="cover">
<div><div class="brand"><div class="logo">N</div>NDECK</div>
<h1 style="margin-top:36px">Versions and UI comparison</h1>
<p class="muted" style="font-size:12pt">{len(TAGS)} releases, {first} to {last} ({d0} to {d1}). Every release compiled, and every web panel version run and photographed.</p></div>
<div class="cols2"><figure style="margin:0"><img src="{old_img}"><div class="cap">{first}: the Keys tab</div></figure>
<figure style="margin:0"><img src="{cover_img}"><div class="cap">{last}: the Keys tab</div></figure></div>
<div class="tiles">
<div class="tile"><b>{len(TAGS)}</b><span>releases in {(datetime.datetime.fromisoformat(DATES[last]) - datetime.datetime.fromisoformat(DATES[first])).days + 1} days</span></div>
<div class="tile"><b>{kb(fw1.get('flash', 0))} KB</b><span>firmware at {last} (was {kb(fw0.get('flash', 0))} KB)</span></div>
<div class="tile"><b>{MET[last]['tests']}</b><span>manager tests (was {MET[first]['tests']})</span></div>
<div class="tile"><b>{len(INFO.get(GROUP[last], {}).get('tabs', []))}</b><span>panel tabs (was {len(INFO.get(GROUP[first], {}).get('tabs', []))})</span></div></div>
<p class="muted">Report generated {today}. Local document: not part of the web panel or the deck.</p>
</section>""")

# method
P.append(f"""<section class="page"><h2>How this report was made</h2>
<p>Each tag in the repository was extracted to its own folder (<i>git archive</i>, the working copy and branches were not touched). For every release:</p>
<ul>
<li><b>Firmware compiled</b> with PlatformIO (<i>env cyd</i>, ESP32), with a placeholder <i>.env</i> so no real WiFi password or API key went into these builds. The sizes are the compiler's own figures: <b>Flash</b> is the program image, <b>RAM</b> the static data (globals) known at build time; heap used at run time is not included.</li>
<li><b>Web panel run</b> on its own empty database and port, seeded the same way every time (a device named NDeck, three pages from that release's templates: Coding Win, Valorant, Tibia, and a profile "My deck"), then photographed in headless Chrome: the Keys tab at 1440 x 900, every tab, the sign-in page and the phone views at 390 x 844. The device is unreachable on purpose, so every panel shows "deck offline".</li>
<li><b>The deck's screen</b> is shown through the panel's live preview, which draws the same keys, colours and themes the firmware draws. One gap: the firmware redrew its top bar in 3.6.1 and 3.6.2, but the panel's preview kept drawing the old bar (gear, page name, dots) until 3.7.2, so the previews of 3.6.0 to 3.6.2 show an older bar than those decks had. The bar's layout per release, quoted from the firmware source, is on the next pages.</li>
</ul>
<p>Releases with the same manager code as the previous one share its screenshots; that is said on their page.</p>
<h3>Release kinds</h3>
<p><span class="kind k-major">major</span> a breaking change (4.0, 5.0) &nbsp; <span class="kind k-feature">feature</span> new behaviour &nbsp; <span class="kind k-fix">fix</span> correction &nbsp; <span class="kind k-docs">docs</span> documentation or CI only</p>
</section>""")

# comparison table
rows = []
prev_g = None
for t in TAGS:
    s, m, inf = SIZES.get(t, {}), MET[t], INFO.get(GROUP[t], {})
    kind = NOTES[t][0]
    fl = f"{kb(s['flash'])}" if s.get("flash") else ("failed" if s.get("rc") else "-")
    ram = f"{s['ram'] / 1024:,.1f}" if s.get("ram") else "-"
    ntabs = len(inf.get("tabs", [])) or "-"
    rows.append(f"<tr class='{'grp' if GROUP[t] == t else ''}'><td><b>{t}</b></td><td>{DATES[t][:10]}</td><td><span class='kind k-{kind}'>{kind}</span></td>"
                f"<td>{fl}</td><td>{ram}</td><td>{m['fw']:,}</td><td>{m['panel']:,}</td><td>{m['remote'] or '-'}</td><td>{m['py']:,}</td><td>{m['tests']}</td>"
                f"<td>{ntabs}</td><td>{'yes' if inf.get('login') else 'no'}</td><td>{'yes' if m['remote'] else 'no'}</td><td>{m['langs']}</td><td>{inf.get('templates', '-')}</td></tr>")
P.append(f"""<section class="page"><h2>Every release side by side</h2>
<p class="muted">Shaded rows are the releases whose manager code changed (each has its own screenshots). Flash and RAM come from compiling that release.</p>
<table><thead><tr><th>Version</th><th>Date</th><th>Kind</th><th>Flash (KB)</th><th>Static RAM (KB)</th><th>Firmware lines</th><th>Panel lines</th><th>Remote lines</th><th>Manager Python lines</th><th>Tests</th><th>Panel tabs</th><th>Sign-in</th><th>Phone remote</th><th>Languages</th><th>Templates</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="cap" style="margin-top:6px">Panel tabs: tabs visible to an admin on the PC (the Vault tab stays hidden until used, so it is not counted). Lines: <i>src/main.cpp</i>, <i>index.html</i>, <i>remote.html</i>, and the <i>server/deck/*.py</i> files.</p>
</section>""")

# charts
fl_vals = [SIZES[t]["flash"] / 1024 for t in built]
ram_vals = [SIZES[t]["ram"] / 1024 for t in built]
tests = [MET[t]["tests"] for t in TAGS]
P.append('<section class="page"><h2>Growth</h2>')
if built:
    P.append(bar_chart(fl_vals, built, lambda v: f"{v:,.0f}", "Firmware size (KB of flash), compiled per release",
                       "The program image. 3.4.0 replaced the Bluedroid Bluetooth stack with NimBLE (about 500 KB smaller); from 3.5.0 each of the two app slots holds 1,536 KB, so the image must stay under that.", {0, 4, len(fl_vals) - 1}))
    P.append(bar_chart(ram_vals, built, lambda v: f"{v:,.1f}", "Static RAM (KB), compiled per release",
                       "Globals and buffers known at build time, out of 320 KB.", jumps(ram_vals, 3)))
P.append(bar_chart(tests, TAGS, lambda v: f"{v:,.0f}", "Manager tests per release", "Django test cases in server/deck/tests*.py.", jumps(tests)))
P.append("</section>")

# deck bar layouts
BARS = [("v3.3.0 (as the panel previews it)", "[gear]          Page name          [. o .]"),
        ("v3.6.1", "[<] [logo][D/P/B][M]   Page name   [moon][gear][wifi][bt] [>]"),
        ("v3.6.2", "[<] [logo][D/P/B][M]  Page name  [moon][gear][wifi][bt] [. o . .] [>]"),
        ("v3.7.2", "[<] [logo][D/P/B][M]            [moon][gear][wifi][bt] [. o . .] [>]"),
        ("v4.0.0", "[<] [logo][D/P/B][M]         [P][moon][gear][wifi][bt] [. o . .] [>]"),
        ("v5.0.0", "[<] [logo][D/P/B][M]   [P][lock][moon][gear][wifi][bt] [. o . .] [>]"),
        ("v5.5.0", "[<] [logo][D/P/B][M] [note][P][lock][moon][gear][wifi][bt] [. o . .] [>]")]
P.append("""<section class="page"><h2>The deck's top bar, release by release</h2>
<p>The 28-pixel bar at the top of the 320 x 240 screen is the part of the deck's UI that changed most. Layouts as the firmware source describes them:</p>""")
for t, l in BARS:
    P.append(f"<h3>{t}</h3><div class='mono'>{esc(l)}</div>")
P.append("""<ul style="margin-top:12px">
<li><b>D / P / B</b> (3.6.0): which apps use the deck. Blue web panel, green phone, amber both.</li>
<li><b>M</b>: a macro is playing. A pulsing red letter until 5.5.0; from 5.6.0 a solid red neon tile that pulses, with a white M.</li>
<li><b>P</b> (4.0.0): Optimize is on, pink neon. <b>lock</b> (5.0.0): a Vault is open, green neon. <b>note</b> (5.5.0): music is playing on the PC, purple neon (only when it fits).</li>
<li><b>moon, gear, wifi, bt</b> (3.6.1): clock screen now, settings, WiFi (signal fan from 3.7.1), Bluetooth. Filled tiles from 3.6.2, green when connected, red when not.</li>
<li>Page name: in the bar until 3.7.2, then replaced by the page dots on the right.</li></ul>
<h3>Full-screen views added to the deck</h3>
<table style="font-size:9pt"><thead><tr><th>Release</th><th>Screen</th></tr></thead><tbody>
<tr><td>3.3.0</td><td style="text-align:left">Clock and weather, music player, Matrix saver, Claude Code view, Settings list, Network, About</td></tr>
<tr><td>3.4.0</td><td style="text-align:left">Lock screen (nobody signed in to the manager), wallpapers behind keys and clock</td></tr>
<tr><td>3.5.0</td><td style="text-align:left">Firmware update over WiFi: progress screen</td></tr>
<tr><td>5.0.0</td><td style="text-align:left">Vault code screen</td></tr>
<tr><td>5.1.0</td><td style="text-align:left">Vault keypad (lock-screen look: shield, box, code card)</td></tr>
<tr><td>5.3.0</td><td style="text-align:left">Generated password with countdown and fade</td></tr>
</tbody></table></section>""")

# deck preview gallery
firsts = [t for t in TAGS if GROUP[t] == t]
P.append('<section class="page"><h2>The deck, as the panel previews it</h2><p class="muted">The Keys tab\'s preview of the deck, one per manager release, with the same three pages in each. The preview drew the tiled top bar from 3.7.2 on (the firmware had it from 3.6.1), and the bar letters as the firmware\'s bitmaps from 5.2.0.</p><div class="gallery">')
for t in firsts:
    u = jpg(SHOTS / t / "shots" / "deck.png", f"deck_{t}.jpg", 700, 85)
    if u:
        P.append(f'<figure><img class="shot" src="{u}"><b>{t}</b></figure>')
P.append("</div></section>")

# sign-in and phone gallery
P.append('<section class="page"><h2>Sign-in page and phone, release by release</h2><div class="gallery">')
for t in firsts:
    u = jpg(SHOTS / t / "shots" / "login.png", f"login_{t}.jpg", 700, 78)
    if u:
        P.append(f'<figure><img class="shot" src="{u}"><b>{t}</b> <span class="cap">sign-in</span></figure>')
P.append('</div><h3>Phone remote (/m/)</h3><div class="gallery" style="grid-template-columns: repeat(6, 1fr)">')
for t in firsts:
    u = jpg(SHOTS / t / "shots" / "phone_remote.png", f"remote_{t}.jpg", 390, 78)
    if u:
        P.append(f'<figure><img class="shot" src="{u}"><b>{t}</b></figure>')
P.append("</div></section>")

# one section per release
for t in TAGS:
    kind, summary, web, deck, changes = NOTES[t]
    g = GROUP[t]
    s = SIZES.get(t, {})
    size = (f"Flash {kb(s['flash'])} KB ({100 * s['flash'] / s['flash_max']:.1f}% of {kb(s['flash_max'])} KB) · static RAM {s['ram'] / 1024:,.1f} KB"
            if s.get("flash") else "Firmware did not compile" if s.get("rc") else "")
    cl = "".join(f"<li>{esc(c)}</li>" for c in CL.get(t, [])) or "<li class='muted'>(no entry)</li>"
    if changes:
        cl += "</ul><b>Changes (from the commits)</b><ul>" + "".join(f"<li>{esc(c)}</li>" for c in changes)
    webl = "".join(f"<li>{esc(w)}</li>" for w in web) or "<li class='muted'>No visible change.</li>"
    deckl = "".join(f"<li>{esc(d)}</li>" for d in deck) or "<li class='muted'>No visible change.</li>"
    head = (f'<div class="ver-head"><h2>{t} <span class="kind k-{kind}" style="vertical-align:middle">{kind}</span>'
            f'<span class="muted" style="float:right;font-size:10pt;font-weight:400;margin-top:8px">{DATES[t][:10]}</span></h2></div><p><b>{esc(summary)}</b><br><span class="muted">{size}</span></p>')
    if g != t:
        P.append(f'<div class="mini">{head.replace("<h2>", "<h3 style=\'font-size:13pt\'>").replace("</h2>", "</h3>")}'
                 f'<p class="muted">Web panel identical to {g} (same manager code).</p>'
                 f'<div class="cols2"><div><b>Changelog</b><ul>{cl}</ul></div><div><b>On the deck</b><ul>{deckl}</ul></div></div></div>')
        continue
    inf = INFO.get(t, {})
    keys = jpg(SHOTS / t / "shots" / "keys.png", f"keys_{t}.jpg", 1440, 80)
    P.append(f'<section class="page">{head}')
    P.append(f'<div class="cols2"><div><b>Changelog</b><ul>{cl}</ul><b>Web panel</b><ul>{webl}</ul></div><div><b>On the deck</b><ul>{deckl}</ul>'
             f'<p class="cap">Font: {esc(inf.get("font", "?").split(",")[0])} · tabs: {esc(", ".join(inf.get("tabs", [])))}</p></div></div>')
    if keys:
        P.append(f'<img class="shot" src="{keys}"><div class="cap">Keys tab, 1440 x 900</div>')
    P.append("</section>")
    # tabs and phone
    tabs = inf.get("tabs", [])
    figs = []
    for n, name in enumerate(tabs):
        if name.startswith("Keys"):
            continue
        u = jpg(SHOTS / t / "shots" / f"tab_{n:02d}.png", f"tab_{t}_{n:02d}.jpg", 760, 72)
        if u:
            figs.append(f'<figure><img class="shot" src="{u}"><div class="cap">{esc(name)}</div></figure>')
    ph = []
    for f, cap in (("login.png", "Sign-in"), ("phone_remote.png", "Phone remote /m/"), ("phone_panel.png", "Panel on a phone")):
        w = 760 if f == "login.png" else 390
        u = jpg(SHOTS / t / "shots" / f, f"{f[:-4]}_{t}_s.jpg", w, 74)
        if u:
            ph.append(f'<figure style="margin:0"><img class="shot" src="{u}"><div class="cap">{cap}</div></figure>')
    P.append(f'<section class="page"><h3 style="margin-top:0">{t}: the other tabs</h3><div class="thumbs">{"".join(figs)}</div>')
    if ph:
        P.append(f'<div style="break-inside:avoid"><h3>{t}: sign-in and phone</h3><div class="phone">{"".join(ph)}</div></div>')
    P.append("</section>")

P.append("</body></html>")
src = R.REPORTS / "report.html"
src.write_text("\n".join(P), encoding="utf-8")

from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME)
    pg = b.new_page()
    pg.goto(src.as_uri())
    pg.wait_for_timeout(1500)
    tmp = OUT.with_name(OUT.stem + ".tmp.pdf")
    pg.pdf(path=str(tmp), format="A4", print_background=True, display_header_footer=True,
           header_template="<span></span>",
           footer_template='<div style="font-size:7.5pt;color:#8a8f96;width:100%;padding:0 13mm;display:flex;justify-content:space-between">'
                           '<span>NDeck: versions and UI comparison</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
           margin={"top": "14mm", "bottom": "16mm", "left": "13mm", "right": "13mm"})
    b.close()
os.replace(tmp, OUT)
print("wrote", OUT, f"{OUT.stat().st_size / 1e6:.1f} MB")
