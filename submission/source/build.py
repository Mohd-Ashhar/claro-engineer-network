"""Builds the two PDFs of the submission with Chrome. Usage: python3 submission/source/build.py

RESULTS holds the figures of the hand check, as (correct, judged) for each category. While one is None,
the AI report says that the hand check is still open.
"""
import base64, html, pathlib, re, shutil, subprocess, tempfile, time
from concurrent.futures import ThreadPoolExecutor

RESULTS = {"Business records": None, "Duplicates": None, "Verification results": None, "Trust scores": None, "Campaigns": None}
CASES = {"Business records": 10, "Duplicates": 5, "Verification results": 5, "Trust scores": 5, "Campaigns": 5}
HERE = pathlib.Path(__file__).parent; OUT = HERE.parent
NAVY, RED, SUN, INK, GREY, RULE, MIST = "#12305c", "#d01717", "#ffc72c", "#1f1e1d", "#64615c", "#dbd9d4", "#eef2f8"
font = lambda n: "data:font/woff2;base64," + base64.b64encode((HERE / "fonts" / n).read_bytes()).decode()
CSS = f"""
@font-face{{font-family:HG;src:url({font('hanken-grotesk-latin-wght-normal.woff2')});font-weight:100 900}}
@font-face{{font-family:HG;src:url({font('hanken-grotesk-latin-ext-wght-normal.woff2')});font-weight:100 900;unicode-range:U+20A0-20AB,U+20AD-20C0}}
@page{{size:A4;margin:0}}*{{box-sizing:border-box;margin:0;padding:0}}
body{{font:9.2pt/1.43 HG,Helvetica,Arial,sans-serif;color:{INK};-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.page{{position:relative;width:210mm;height:296.9mm;padding:43pt 45pt 46pt;overflow:hidden;break-after:page}}.page:last-child{{break-after:auto}}
h1{{font-size:27pt;line-height:1.14;font-weight:650;letter-spacing:-.01em;text-wrap:balance}}h2{{font-size:19pt;line-height:1.2;font-weight:650;color:{NAVY};letter-spacing:-.005em}}
h3{{font-size:12pt;line-height:1.3;font-weight:650;color:{NAVY}}}h4{{font-size:9.6pt;font-weight:650}}
.sub{{color:{GREY};font-size:10.2pt;margin-top:2pt}}b{{font-weight:650}}small,.small{{font-size:8.2pt;line-height:1.4;color:{GREY}}}
a{{color:inherit;text-decoration:none;border-bottom:.7pt solid currentColor}}
.foot{{position:absolute;left:45pt;right:45pt;bottom:22pt;display:flex;justify-content:space-between;font-size:8pt;color:{GREY}}}
.hero{{background:{NAVY};color:#fff;margin:-43pt -45pt 0;padding:36pt 45pt 30pt;display:grid;grid-template-columns:1fr 176pt;gap:26pt;align-items:center}}
.mark{{display:flex;align-items:center;gap:8pt;font-size:11pt;font-weight:600}}.mark svg{{width:21pt;height:21pt}}
.eyebrow{{font-size:9.4pt;font-weight:600;color:{SUN};margin:20pt 0 5pt}}.hero p{{color:#dde6f3;font-size:10.8pt;line-height:1.5;margin-top:9pt}}.hero small{{color:#b9c8de;display:block;margin-top:8pt}}
.nums{{display:grid;grid-template-columns:repeat(4,1fr);gap:16pt;margin:18pt 0 0;padding-bottom:14pt;border-bottom:.7pt solid {RULE}}}.nums b{{display:block;font-size:20pt;line-height:1.15;color:{RED};letter-spacing:-.01em}}.nums span{{font-size:8.8pt;line-height:1.38;display:block;margin-top:2pt}}
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;vertical-align:top;padding:4.6pt 12pt 4.6pt 0;border-bottom:.7pt solid {RULE}}}th{{font-size:8.2pt;font-weight:600;color:{GREY};padding:2pt 12pt 3pt 0}}td:last-child,th:last-child{{padding-right:0}}tr:last-child td{{border-bottom:0}}td:first-child{{font-weight:650}}.nw td:first-child,.nw1 td:first-child,.nw td:last-child,mark,.keep{{white-space:nowrap}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:8pt 24pt}}.three{{display:grid;grid-template-columns:repeat(3,1fr);gap:8pt 18pt}}
.pill{{display:inline-block;min-width:47pt;text-align:center;border-radius:9pt;font-size:8pt;font-weight:650;line-height:1;padding:3.6pt 7pt 3.8pt}}.ai{{background:{SUN};color:#3f2f00}}.code{{background:#e4e9f0;color:{NAVY}}}.person{{background:{RED};color:#fff}}
.steps{{position:relative}}.steps:before{{content:"";position:absolute;left:23pt;top:8pt;bottom:30pt;width:1.6pt;background:#d5dce7}}.step{{position:relative;display:grid;grid-template-columns:47pt 1fr;gap:11pt;margin-bottom:6.4pt}}.step p{{font-size:9pt;line-height:1.4}}
.quote{{font-size:14pt;line-height:1.5;font-weight:650;color:{INK};margin:2pt 0 3pt}}.quote span{{background:#ffe59a;padding:1pt 4pt;box-decoration-break:clone;-webkit-box-decoration-break:clone;border-radius:2pt}}
.bar{{display:grid;grid-template-columns:78pt 1fr 40pt;gap:8pt;align-items:center;font-size:8.8pt;margin-bottom:3.6pt}}.track{{height:7pt;background:#dfe5ee;border-radius:1.5pt}}.fill{{height:7pt;background:{SUN};border-radius:1.5pt}}.bar span:last-child{{text-align:right;color:{GREY}}}
ul{{list-style:none}}li{{position:relative;padding-left:14pt;margin-bottom:4pt}}li:before{{content:"";position:absolute;left:0;top:3.6pt;width:6pt;height:6pt;background:{SUN};border:.8pt solid #d9a200;border-radius:1pt}}
.chat{{background:#e9efe6;border-radius:7pt;padding:10pt}}.bubble{{background:#fff;border-radius:6pt;padding:8pt 10pt;font-size:8.5pt;line-height:1.42;border:.6pt solid #dfe3da}}.bubble p{{margin-bottom:4.6pt}}.bubble p:last-child{{margin:0}}.chip{{background:{MIST};color:{NAVY};border-radius:3pt;padding:0 4pt;font-weight:600}}
mark{{background:#ffe59a;padding:0 4pt;border-radius:2pt}}
.cells{{display:flex;gap:3pt}}.cells i{{width:11pt;height:11pt;border-radius:1.6pt;border:1pt solid #a9b7cc}}.cells .ok{{background:{NAVY};border-color:{NAVY}}}.cells .miss{{border:1.6pt solid {RED}}}
"""
MARK = f'<svg viewBox="0 0 24 24"><rect x="1" y="1" width="22" height="22" rx="4" fill="#fff"/>' + "".join(f'<rect x="{4 + c * 5.6}" y="{4 + r * 5.6}" width="4.8" height="4.8" rx=".8" fill="{SUN if (c, r) in ((2, 0), (1, 0), (2, 1)) else NAVY}"/>' for r in range(3) for c in range(3)) + "</svg>"

def panel():
    """The 40 checked firms as a solar panel. The best proven ones lie nearest to the sun."""
    cells = sorted(((c, r) for r in range(5) for c in range(8)), key=lambda p: ((7 - p[0]) ** 2 + (p[1] * 1.25) ** 2, p[1]))
    kind = dict(zip(cells, ["full"] * 7 + ["half"] * 9 + ["ask"] + ["none"] * 23)); s = 20; g = 3; out = []
    for (c, r), k in kind.items():
        x, y = 6 + c * (s + g), 6 + r * (s + g)
        out.append(f'<rect x="{x}" y="{y}" width="{s}" height="{s}" rx="1.5" fill="{SUN if k == "full" else "#214a85"}"{f" stroke=\"{SUN}\" stroke-width=\"1.6\"" if k == "ask" else ""}/>')
        if k == "half": out.append(f'<path d="M{x} {y + 1.5}Q{x} {y} {x + 1.5} {y}H{x + s - 1.5}Q{x + s} {y} {x + s} {y + 1.5}V{y + s}Z" fill="{SUN}"/>')
        out.append(f'<path d="M{x + s / 3:.1f} {y}v{s}M{x + 2 * s / 3:.1f} {y}v{s}" stroke="{NAVY}" stroke-opacity=".28" stroke-width=".7"/>')
    w, h = 8 * (s + g) + 9, 5 * (s + g) + 9
    rays = "".join(f'<path d="M0 -21V-26.5" transform="translate(222 26) rotate({a})" stroke="{SUN}" stroke-width="2.4" stroke-linecap="round"/>' for a in range(0, 360, 45))
    return f'''<svg viewBox="0 0 252 206" width="100%" role="img" aria-label="A solar panel with 40 cells: 7 full, 9 half, 1 outlined, 23 dark"><circle cx="222" cy="26" r="15" fill="{SUN}"/>{rays}
<g transform="translate(34 50) skewX(-9)"><rect width="{w}" height="{h}" rx="5" fill="#0b2145" stroke="#c9d6e8" stroke-width="2"/>{"".join(out)}</g><path d="M96 175V198M150 175V198M80 199H166" stroke="#c9d6e8" stroke-width="3" stroke-linecap="round" fill="none"/></svg>'''

def diagram():
    o = []; t = lambda x, y, s, z=9, b=0, c=INK, a="middle": o.append(f'<text x="{x}" y="{y}" font-size="{z}" text-anchor="{a}" fill="{c}" font-weight="{650 if b else 400}">{html.escape(s)}</text>')
    def box(x, y, w, h, title, *lines, fill="#fff", edge="#b9c2cf", ink=INK, soft=GREY):
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="{edge}"/>'); top = y + h / 2 - len(lines) * 5.4 + 3.3
        t(x + w / 2, top, title, 9.4, 1, ink)
        for i, l in enumerate(lines): t(x + w / 2, top + 11 * (i + 1), l, 8.1, 0, soft)
    def line(*p, both=0): o.append(f'<polyline points="{" ".join(f"{a},{b}" for a, b in p)}" fill="none" stroke="#6b7687" stroke-width="1" marker-end="url(#a)"{" marker-start=\"url(#b)\"" if both else ""}/>')
    o.append(f'<rect x="118" y="0" width="262" height="150" rx="6" fill="{MIST}"/>'); t(128, 15, "AWS server (EC2)", 9, 1, NAVY, "start")
    for y, a, b in ((24, "Operations manager", "signs in"), (63, "Reviewer", "signs in"), (102, "Engineer", "join page, no sign-in")): box(0, y, 100, 32, a, b)
    box(130, 24, 54, 110, "Caddy", "HTTPS"); box(204, 24, 76, 46, "Web app", "Next.js"); box(204, 88, 76, 46, "API", "FastAPI, checks", "permissions"); box(300, 24, 70, 110, "Worker", "LangGraph,", "runs the", "three agents", fill=NAVY, edge=NAVY, ink="#fff", soft="#cbd7e8")
    box(405, 24, 100, 32, "Claude Haiku 5.5", "reads and writes", fill=SUN, edge="#e0a800", ink="#3f2f00", soft="#5c4700"); box(405, 63, 100, 32, "Tavily", "web search"); box(405, 102, 100, 32, "Public sources", "official lists, websites")
    box(204, 162, 166, 32, "PostgreSQL (Supabase)", "data, proof, queue, offer limits")
    line((100, 79), (128, 79)); line((184, 47), (202, 47)); line((184, 111), (202, 111)); line((370, 79), (390, 79), (390, 40), (403, 40)); line((370, 79), (403, 79)); line((390, 79), (390, 118), (403, 118)); line((242, 134), (242, 160), both=1); line((335, 134), (335, 160), both=1)
    return f'<svg viewBox="-1 -1 507 196" width="100%" font-family="HG" role="img" aria-label="Architecture"><defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5.5" markerHeight="5.5" orient="auto"><path d="M0 0L8 4L0 8z" fill="#6b7687"/></marker><marker id="b" viewBox="0 0 8 8" refX="1" refY="4" markerWidth="5.5" markerHeight="5.5" orient="auto"><path d="M8 0L0 4L8 8z" fill="#6b7687"/></marker></defs>{"".join(o)}</svg>'

table = lambda head, rows, cls="": f"<table class=\"{cls}\">" + ("<tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>" if head else "") + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"
item = lambda t, s: f"<div><h4>{t}</h4><p>{s}</p></div>"
step = lambda k, t, s: f'<div class="step"><div><span class="pill {k}">{dict(ai="AI", code="Code", person="Person")[k]}</span></div><div><h4>{t}</h4><p>{s}</p></div></div>'
bar = lambda n, p, m: f'<div class="bar"><span>{n}</span><div class="track" style="width:{m * 4}%"><div class="fill" style="width:{100 * p / m:.0f}%"></div></div><span>{p} of {m}</span></div>'
foot = lambda l, n, m: f'<div class="foot"><span>{l}</span><span>{n} of {m}</span></div>'

NOTE = f"""
<section class="page"><div class="hero"><div><div class="mark">{MARK}Claro Engineer Network</div><div class="eyebrow">Product and design note</div>
<h1>Solar partners with proof, ready to approve</h1><p>An operations manager types one goal. The app finds real businesses, checks them against public sources and writes the campaign. A person approves it.</p></div>
<div>{panel()}<small>Each cell is one of the 40 firms checked. Full yellow is verified, half yellow is partially verified, and the outline is for review.</small></div></div>
<div class="nums"><div><b>114</b><span>records found for the goal, about 97 different businesses</span></div><div><b>40</b><span>firms checked in depth against public sources</span></div><div><b>16</b><span>firms in the campaigns: 7 verified and 9 partially verified</span></div><div><b>$0.10</b><span>model and search cost for each verified lead</span></div></div>
<p style="margin:9pt 0 13pt">The goal was "Find 20 reliable solar installers near Warangal and get them to join us". The app did not fill the list up to 20 with weak names, because a short list that is right is worth more to Claro than a long one that is not.</p>
<h3 style="margin-bottom:3pt">Users</h3>{table(("User", "Problem today", "What the app gives them"), (("Operations manager", "Searches by hand and cannot say later why a firm was trusted", "One goal in plain words, a search plan to confirm, and a list with proof"), ("Reviewer", "Answers for the money and the promises made in Claro's name", "Message, offer, cost and reason on one screen, to edit, reject or approve"), ("Engineer or small firm", "Must decide quickly if an invitation is serious", "A short message in English or Telugu, a way to stop it, and a form for the phone")))}
<p class="small" style="margin:1pt 0 12pt">These needs come from the brief and my own reasoning. I have not interviewed users, so this would be my first step in a pilot.</p>
<h3>What I cut and why</h3><p style="margin:1pt 0 6pt">One complete path came first, from the goal to a tester who joins. Depth came second.</p>
<div class="two">{item("All areas except Warangal and Hanamkonda", "Place names and changed district borders need care. If the place is wrong, every later step is wrong.")}{item("Reading Justdial and IndiaMART", "They refuse automated reading. Only the search engine's summary is kept, and it proves nothing alone.")}{item("Sending messages", "The brief does not need it. A person copies the approved text, so nothing goes out by mistake.")}{item("GST check", "The search needs a CAPTCHA, and the number contains the owner's PAN. So the GST status stays unknown.")}{item("Phone numbers and emails of firms", "Often personal data, and no proof. The price is that Claro looks up the contact through the source link.")}{item("Paying rewards, automatic follow-ups", "Claro has to confirm a registration first. Both help only after a real campaign.")}</div>
<p class="small" style="margin-top:10pt"><b>Known limits.</b> The ₹1,000 limit counts for each campaign. The app collects no phone number or ID, so it cannot see if one person joins two campaigns. The points of the trust score are my starting values and are not yet tuned with real results.</p>
<div class="foot"><span><b>Try it</b> <a href="https://claro.invokary.com">claro.invokary.com</a> &nbsp;&nbsp; <b>Code</b> <a href="https://github.com/Mohd-Ashhar/claro-engineer-network">github.com/Mohd-Ashhar/claro-engineer-network</a></span><span>Mohd Ashhar, 30 December 2026 &nbsp; 1 of 3</span></div></section>

<section class="page"><h2>Architecture</h2><p class="sub">One application with a separate worker, on one small server in Mumbai.</p><div style="margin:12pt 0 10pt">{diagram()}</div>
<div class="three">{item("A separate worker", "A restart of the API does not stop a research run. A new worker continues after the last finished step.")}{item("The database is the queue", "An approval and the event that follows from it are saved together or not at all.")}{item("Offer limits in the database", "₹1,000 for each engineer and ₹50,000 in total hold even for two approvals at the same moment.")}</div>
<h2 style="margin-top:15pt">AI design</h2><p class="sub">The AI reads and writes, code decides by fixed rules, and a person has the last word.</p>
<div style="display:grid;grid-template-columns:1.06fr 1fr;gap:26pt;margin-top:10pt"><div><p class="quote"><span>Our team surveys and installs right across Warangal district</span></p><p class="small" style="margin-bottom:9pt">From the website of Sri Ishaan Solar, one of the 7 verified firms</p>
<div class="steps">{step("ai", "Scout finds the sentence", "It points at the passage on the firm's website.")}{step("code", "Checks the quote", "It must be on the page word for word.")}{step("ai", "Analyst looks for more proof", "It gets at most four tool calls for each firm.")}{step("code", "Gives points and a status", "The firm is on the official supplier list of 2026. It gets 81 points and is verified.")}{step("ai", "Campaign writer writes the offer", "It knows the group, but no firm names.")}{step("person", "Approves, edits or rejects", "The app sends nothing. The AI cannot approve.")}</div></div>
<div><h3 style="margin-bottom:5pt">81 of 100 points for trust</h3>{bar("Identity", 20, 20)}{bar("Solar work", 20, 25)}{bar("Location", 10, 15)}{bar("Age of source", 15, 15)}{bar("Second source", 10, 15)}{bar("Recent activity", 6, 10)}<p style="margin:5pt 0 11pt">"Verified" needs 75 points, proof of installation work, and an official or own source. A second score says how well the firm suits the goal. The two are never combined.</p>
<h3 style="margin-bottom:2pt">Why three agents</h3><p style="margin-bottom:11pt">Each job needs other tools and other limits. With one agent for everything, text from a web page could reach the messages, and one long conversation would be harder to test and repeat.</p>
</div></div>
<div style="border-top:.7pt solid {RULE};margin-top:5pt;padding-top:8pt"><h3 style="margin-bottom:4pt">What keeps it safe and cheap</h3><ul class="two" style="gap:0 24pt"><li>Text on a web page is data. It cannot give orders or add points.</li><li>19 page requests failed in this run. They were logged and the run went on.</li><li>A run takes about 6 minutes and costs $0.12 to $0.18 for Claude Haiku 5.5. It stops at $1.00.</li><li>785 automated tests cover limits, scoring, approvals and crashes.</li></ul></div>{foot("Claro Engineer Network", 2, 3)}</section>

<section class="page"><h2>Campaigns that fit each group</h2><p class="sub">No two groups get the same main offer, and the AI has to say why it suits them.</p>
<div style="display:grid;grid-template-columns:1fr 1.16fr;gap:22pt;margin:9pt 0 13pt;align-items:start"><div class="chat"><div class="bubble"><p>Hello, this is Claro Energy.</p><p>You install solar systems in Warangal and Hanamkonda, and a starter kit can be used on your next installation.</p><p>What you get:<br>- <b>Starter kit for each engineer</b>, handed over once your registration is confirmed<br>- Personal help with the registration and your first steps in the network</p><p>Each engineer can receive each offer once. You need to work in Warangal or Hanamkonda district.</p><p>Register here: <span class="chip">registration link</span></p><p>Joining the network does not guarantee projects, income or employment.</p><p>If you do not want these messages, reply STOP.</p></div></div>
<div>{table(("Group", "Main offer", "Why it could work"), (("10 firms that install", "Starter kit, ₹500", "They can use it on the next job"), ("2 firms that build whole plants", "₹400 for each engineer they recommend", "They probably know several engineers"), ("4 firms without proof of installation", "Training place, ₹500", "It closes the gap that the check found")))}<p class="small" style="margin:4pt 0 9pt">Left: the approved message to the first group. It also exists in Telugu.</p><ul><li>Code checks amounts, promises, false urgency, the opt-out and the language before a person sees a campaign.</li><li>Results such as opened, joined or ignored go back to the AI, which suggests what to change. Without recorded results, code refuses a suggestion.</li></ul></div></div>
<h2>Success metrics</h2><div style="margin:3pt 0 13pt">{table(("Question", "Metric", "Target for a pilot", "So far"), (("Does it find enough partners?", "Verified and partially verified firms in a run", "20", "16"), ("Is it right?", "Outputs that a person calls correct", "90% for businesses, 85% for scores", "See AI report"), ("Is it worth the cost?", "Model and search cost for each verified lead", "Under $0.25", "$0.10"), ("Do people join?", "Sign-ups for each 100 shared invitations", "Set after the first campaign", "2 test sign-ups"), ("Is it safe?", "Contact details stored, campaigns opened without approval, budget exceeded", "Always 0", "0")), "nw")}<p class="small">In the end one figure matters most: partners who join and complete a first job. The app cannot measure it yet, because job scheduling is outside this version.</p></div>
<h2>How it grows to 1,00,000 profiles</h2><p style="margin:3pt 0 5pt">This is a plan. If every goal checked everything again, one worker would need about 10 days, with $300 to $450 for the model and $1,300 to $1,500 for searches. So <b>a goal first searches the businesses we already know, and research only fills gaps and renews old proof.</b></p>
{table((), (("More states", "Each state brings its own official list, such as MSEDCL for Maharashtra, and its own language."), ("About 5,000", "Small jobs instead of whole runs, several workers, one shared speed limit for each website. Duplicates are searched only among similar names, addresses and numbers."), ("About 25,000", "Proof gets an expiry date: 6 months for a website, 3 months for activity. Contradictions go to a stronger model."), ("1,00,000", "The number of workers follows the queue. People see the most valuable unclear cases first, plus a random sample.")), "nw1")}
{foot("Claro Engineer Network", 3, 3)}</section>"""

done = all(RESULTS.values()); right, judged = (sum(v[i] for v in RESULTS.values()) for i in (0, 1)) if done else (0, 0)
def case_row(n):
    r = RESULTS[n]; cells = "".join(f'<i class="{"" if not r else "ok" if k < r[0] else "miss" if k < r[1] else ""}"></i>' for k in range(CASES[n]))
    return f'<tr><td>{n}</td><td><div class="cells">{cells}</div></td><td style="text-align:right">{f"{r[0]} of {r[1]}" if r else "<mark>to fill in</mark>"}</td></tr>'
FINISHED = f"""<div style="display:grid;grid-template-columns:1.1fr 1fr;gap:26pt;margin-top:15pt"><div><h3 style="margin-bottom:3pt">Accuracy from my hand check</h3><table class="nw">{"".join(case_row(n) for n in CASES)}<tr><td>All 30 cases</td><td></td><td style="text-align:right"><b>{right} of {judged}</b></td></tr></table></div>
<div style="padding-top:19pt"><p style="margin-bottom:6pt">The app drew the cases at random, and I judged each one against its sources. A filled cell is correct and a red outline is a mistake. For trust scores and duplicates I gave my own answer before I saw the answer of the app.</p><p class="small"><b>A separate check by a script</b> opened the 30 web pages behind the firms that were verified, partially verified or for review. 29 opened and one refused. 82 of the 95 quotes were still in the text, and the other 13 are page titles or headings. So the quotes are real. This does not prove the conclusions, so it is not part of the accuracy.</p></div></div>"""
OPEN = f"""<div style="display:grid;grid-template-columns:1fr 1fr;gap:26pt;margin-top:15pt"><div><h3 style="margin-bottom:3pt">Accuracy: what is measured so far</h3>{table(("Check", "Result"), (("Registration numbers found in official lists", "48 of 48"), ("Quotes found again on live web pages", "82 of 95"), ("Data rules that every run must pass", "15 of 15"), ("30 outputs that I judge by hand", "At our review")), "nw")}</div>
<div style="padding-top:19pt"><p style="margin-bottom:6pt"><b>The hand check is still open.</b> The app drew 30 outputs at random: 10 business records, and 5 each of duplicates, verification results, trust scores and campaigns. I will judge each one against its sources and bring the result to our review. Until then I give no accuracy figure.</p><p class="small">Scripts made the first three checks. 29 of 30 web pages opened, and the other 13 quotes are page titles or headings. This shows that the data is real. It does not prove the conclusions.</p></div></div>"""
ACCURACY = FINISHED if done else OPEN
REPORT = f"""
<section class="page"><div class="hero" style="padding:28pt 45pt 22pt;grid-template-columns:1fr"><div><div class="mark">{MARK}Claro Engineer Network</div><h1 style="margin-top:13pt;font-size:24pt">AI report</h1><p style="margin-top:3pt;font-size:9.8pt">Run of 30 December 2026 for the goal "Find 20 reliable solar installers near Warangal and get them to join us". Model: Claude Haiku 5.5.</p></div></div>
{ACCURACY}
<div style="border-top:.7pt solid {RULE};margin-top:9pt;padding-top:12pt"><h3>Worst mistake{"" if done else " so far"}: one firm appears twice, with opposite results</h3>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:12pt;margin:7pt 0 9pt"><div style="background:{MIST};border-radius:5pt;padding:8pt 11pt;display:flex;justify-content:space-between;align-items:center"><div><h4>Sri Balaji Solar Energies</h4><span class="small">Verified</span></div><b style="font-size:18pt;color:{NAVY}">80</b></div><div style="background:{MIST};border-radius:5pt;padding:8pt 11pt;display:flex;justify-content:space-between;align-items:center"><div><h4>SRI BALAJI SOLAR ENERGIES (SBSE)</h4><span class="small">Insufficient evidence</span></div><b style="font-size:18pt;color:{RED}">39</b></div></div>
<div class="three">{item("Why it happened", "Both have the same door number and PIN code. But the app merges only names that match by 92%, and <span class='keep'>\"(SBSE)\"</span> lowered the match to 82%. The address was ignored, and no person was asked.")}{item("Why it matters", "Someone who opens the wrong record gets a poor picture of a good firm, and the number of different businesses is one too high.")}{item("The fix", "Records with the same address and a similar name (70% or more) should go to a person. This is one more rule and a test. It is not in the live version yet.")}</div></div>
<div style="border-top:.7pt solid {RULE};margin-top:13pt;padding-top:12pt;display:grid;grid-template-columns:1.25fr 1fr;gap:26pt"><div><h3 style="margin-bottom:2pt">Cost per verified lead</h3>{table(("", "29 December", "30 December"), (("Verified leads", "5", "7"), ("Model", "$0.12", "$0.18"), ("Searches at list price", "$0.60", "$0.52"), ("Cost per verified lead", "$0.14", f"<b style='font-size:15pt;line-height:1;color:{RED}'>$0.10</b>")))}</div>
<div style="padding-top:20pt"><p style="margin-bottom:6pt">The second run also read the official supplier list of 2026, which names 50 firms in the area. The list of 2025 names 23.</p><p><b>Total AI cost of the project: about $1.20</b> for all model calls of the app, including development and tests. All searches stayed within the free monthly allowance. Coding tools are not included.</p></div></div>
<div style="border-top:.7pt solid {RULE};margin-top:9pt;padding-top:12pt"><h3>One decision I kept away from the AI: whether a business is verified</h3>
<div class="two" style="margin-top:5pt"><p>The AI finds passages and points at them. Code checks that each passage is on the page, gives fixed points and sets the status. A model sounds sure even when there is little proof, and it can answer differently the next day. A wrong "verified" would cost Claro money and trust.</p><p>One Warangal firm shows the effect. Its website looks convincing, but nothing independent supports it. It got 54 points, one below the limit, and the app says "insufficient evidence". That means little proof was found. It does not mean that the firm is bad.</p></div></div>
<div class="foot"><span>Mohd Ashhar, 30 December 2026</span><span>1 of 1</span></div></section>"""

FLAGS = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-component-update", "--disable-extensions", "--disable-sync", "--use-mock-keychain", "--password-store=basic"]

def curly(body):
    parts = re.split(r"(<[^>]+>)", body)
    return "".join(x if x.startswith("<") else re.sub(r'"([^"]*)"', r"“\1”", x).replace("'", "’") for x in parts)
CHECK = """<script>document.fonts.ready.then(()=>{document.title=[...document.querySelectorAll('.page')].map(p=>{const pt=p.getBoundingClientRect(),k=[...p.querySelectorAll('*')].filter(e=>!e.closest('.foot'));
return Math.round((pt.bottom-Math.max(...k.map(e=>e.getBoundingClientRect().bottom)))*.75-36)}).join(' ')})</script>"""

def chrome(folder, ready, *args):
    """Runs Chrome until `ready` returns something. Chrome sometimes does not close by itself after its work."""
    with open(folder / "out.txt", "w") as out:
        run = subprocess.Popen(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", *FLAGS, f"--user-data-dir={folder / 'profile'}", *args], stdout=out, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if (result := ready()): return result
                time.sleep(0.2)
            raise SystemExit("Chrome did not finish within 40 seconds.")
        finally:
            run.terminate(); run.wait(10)

def make(title, body, name):
    page = f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title><style>{CSS}</style>{curly(body)}</html>'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        a, b = pathlib.Path(d) / "a", pathlib.Path(d) / "b"; a.mkdir(); b.mkdir(); pdf = a / "x.pdf"
        (a / "page.html").write_text(page); (b / "page.html").write_text(page + CHECK)
        with ThreadPoolExecutor() as pool:
            printed = pool.submit(chrome, a, lambda: pdf.exists() and pdf.read_bytes().rstrip().endswith(b"%%EOF"), "--no-pdf-header-footer", f"--print-to-pdf={pdf}", (a / "page.html").as_uri())
            space = pool.submit(chrome, b, lambda: "</html>" in (t := (b / "out.txt").read_text()) and re.search(r"<title>(.*?)</title>", t)[1], "--virtual-time-budget=2000", "--dump-dom", (b / "page.html").as_uri())
            printed.result(); free = space.result()
        shutil.copyfile(pdf, OUT / name)
    print(name, "| free space above the footer in points, for each page:", free)

jobs = (("Claro Engineer Network: product and design note", NOTE, "Product and Design Note.pdf"), ("Claro Engineer Network: AI report", REPORT, "AI Report.pdf"))
with ThreadPoolExecutor() as pool: list(pool.map(lambda j: make(*j), jobs))
