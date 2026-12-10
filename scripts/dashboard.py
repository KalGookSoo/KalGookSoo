#!/usr/bin/env python3
"""Generate the profile dashboard SVGs from the GitHub GraphQL API.

Usage:
  GH_TOKEN=... GH_LOGIN=KalGookSoo python scripts/dashboard.py
  python scripts/dashboard.py --sample        # render with synthetic data (local preview)

Environment:
  GH_TOKEN      Token for the GraphQL API. The workflow's GITHUB_TOKEN works (public data plus
                private contribution counts); a classic PAT with repo + read:user adds
                private repository detail. Required unless --sample.
  GH_LOGIN      GitHub login to chart.
  TZ_OFFSET     Hours from UTC used for the commit-time punchcard (default 9, KST).
  MASK_PRIVATE  "true" (default) hides private repository names in the treemap.
  OUT_DIR       Output directory (default: dashboard).
"""
import datetime as dt
import json
import math
import os
import random
import sys
import urllib.request
from collections import Counter, defaultdict
from xml.sax.saxutils import escape

API = "https://api.github.com/graphql"

# ---------------------------------------------------------------- data ---


def gql(token, query, variables):
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(
        API,
        data=body,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "profile-dashboard"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                payload = json.load(r)
            if payload.get("errors"):
                if not payload.get("data"):
                    raise RuntimeError(payload["errors"])
                # partial data (e.g. a repository the token cannot read): keep what we got
                print(f"graphql warnings: {payload['errors']}", file=sys.stderr)
            return payload["data"]
        except Exception:
            if attempt == 3:
                raise
            import time
            time.sleep(2 ** attempt * 2)


Q_PROFILE = """
query($login:String!, $after:String) {
  user(login:$login) {
    id createdAt
    repositories(first:100, after:$after, isFork:false,
                 ownerAffiliations:[OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) {
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        languages(first:10, orderBy:{field:SIZE, direction:DESC}) {
          edges { size node { name } }
        }
      }
    }
  }
}"""

Q_PERIOD = """
query($login:String!, $from:DateTime!, $to:DateTime!) {
  user(login:$login) {
    contributionsCollection(from:$from, to:$to) {
      totalCommitContributions totalPullRequestContributions
      totalIssueContributions totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar { weeks { contributionDays { date contributionCount contributionLevel } } }
      commitContributionsByRepository(maxRepositories:100) {
        repository { nameWithOwner isPrivate primaryLanguage { name } }
        contributions { totalCount }
      }
    }
  }
}"""

Q_HISTORY = """
query($owner:String!, $name:String!, $author:ID!, $since:GitTimestamp!, $after:String) {
  repository(owner:$owner, name:$name) {
    defaultBranchRef { target { ... on Commit {
      history(first:100, after:$after, since:$since, author:{id:$author}) {
        pageInfo { hasNextPage endCursor }
        nodes { authoredDate }
      }
    } } }
  }
}"""


def quarters(start, end):
    """Yield (from, to) datetime pairs, one per calendar quarter, clipped to [start, end]."""
    y, q = start.year, (start.month - 1) // 3
    while True:
        qs = dt.datetime(y, q * 3 + 1, 1, tzinfo=dt.timezone.utc)
        ny, nq = (y, q + 1) if q < 3 else (y + 1, 0)
        qe = dt.datetime(ny, nq * 3 + 1, 1, tzinfo=dt.timezone.utc) - dt.timedelta(seconds=1)
        if qs > end:
            return
        yield max(qs, start), min(qe, end), f"{y}Q{q + 1}"
        y, q = ny, nq


def fetch(token, login, history_years=3):
    now = dt.datetime.now(dt.timezone.utc)
    langs, stars, repo_count, after, user_id, created = Counter(), 0, 0, None, None, None
    while True:
        try:
            u = gql(token, Q_PROFILE, {"login": login, "after": after})["user"]
        except RuntimeError:
            # some tokens may not filter by affiliation for another user; fall back to owned repos
            u = gql(token, Q_PROFILE.replace("COLLABORATOR, ORGANIZATION_MEMBER", "")
                    .replace("[OWNER, ]", "[OWNER]"), {"login": login, "after": after})["user"]
        user_id, created = u["id"], u["createdAt"]
        for n in filter(None, u["repositories"]["nodes"]):
            repo_count += 1
            stars += n["stargazerCount"]
            for e in n["languages"]["edges"]:
                langs[e["node"]["name"]] += e["size"]
        pi = u["repositories"]["pageInfo"]
        if not pi["hasNextPage"]:
            break
        after = pi["endCursor"]

    start = dt.datetime.fromisoformat(created.replace("Z", "+00:00"))
    totals = Counter()
    days, levels, periods, repos = {}, {}, [], {}
    for f, t, label in quarters(start, now):
        c = gql(token, Q_PERIOD, {"login": login, "from": f.isoformat(), "to": t.isoformat()})
        c = c["user"]["contributionsCollection"]
        totals["commits"] += c["totalCommitContributions"]
        totals["prs"] += c["totalPullRequestContributions"]
        totals["issues"] += c["totalIssueContributions"]
        totals["reviews"] += c["totalPullRequestReviewContributions"]
        totals["private"] += c["restrictedContributionsCount"]
        for w in c["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                if f.date().isoformat() <= d["date"] <= t.date().isoformat():
                    days[d["date"]] = d["contributionCount"]
                    levels[d["date"]] = d["contributionLevel"]
        by_lang = Counter()
        for r in c["commitContributionsByRepository"]:
            repo, n = r.get("repository"), r["contributions"]["totalCount"]
            if not repo:
                continue
            lang = (repo["primaryLanguage"] or {}).get("name") or "Other"
            by_lang[lang] += n
            info = repos.setdefault(repo["nameWithOwner"],
                                    {"private": repo["isPrivate"], "lang": lang, "commits": 0})
            info["commits"] += n
        periods.append({"label": label, "langs": dict(by_lang)})

    since = (now - dt.timedelta(days=365 * history_years)).isoformat()
    times = []
    for name in sorted(repos, key=lambda k: -repos[k]["commits"])[:40]:
        owner, rname = name.split("/", 1)
        cursor = None
        for _ in range(10):
            try:
                d = gql(token, Q_HISTORY, {"owner": owner, "name": rname, "author": user_id,
                                           "since": since, "after": cursor})
            except Exception as e:  # repo may be gone or inaccessible
                print(f"skip history {name}: {e}", file=sys.stderr)
                break
            ref = (d.get("repository") or {}).get("defaultBranchRef")
            if not ref:
                break
            h = ref["target"]["history"]
            times += [n["authoredDate"] for n in h["nodes"]]
            if not h["pageInfo"]["hasNextPage"]:
                break
            cursor = h["pageInfo"]["endCursor"]

    return {
        "login": login,
        "totals": dict(totals, contributions=sum(days.values()), repos=len(repos),
                       stars=stars, owned=repo_count),
        "days": sorted(days.items()),
        "levels": levels,
        "periods": periods,
        "repos": [{"name": k, **v} for k, v in repos.items()],
        "languages": dict(langs),
        "commit_times": times,
    }


def sample():
    """Synthetic data for previewing the layout without a token."""
    rnd = random.Random(7)
    today = dt.date.today()
    start = dt.date(today.year - 4, 3, 1)
    days, d = [], start
    while d <= today:
        base = 1.5 + 2.5 * math.sin((d - start).days / 160) ** 2 + (d.year - start.year) * 0.6
        weekend = d.weekday() >= 5
        n = max(0, int(rnd.gauss(base * (0.3 if weekend else 1), 2))) if rnd.random() > 0.25 else 0
        days.append((d.isoformat(), n))
        d += dt.timedelta(days=1)
    langs = ["Java", "TypeScript", "JavaScript", "PLSQL", "HTML", "SCSS", "Kotlin", "Shell", "Python"]
    periods = []
    for y in range(start.year, today.year + 1):
        for q in range(4):
            if dt.date(y, q * 3 + 1, 1) > today:
                break
            w = {l: max(0, rnd.gauss(30 - i * 4 + (y - start.year) * (3 if l == "TypeScript" else 0), 6))
                 for i, l in enumerate(langs)}
            periods.append({"label": f"{y}Q{q + 1}", "langs": {k: int(v) for k, v in w.items()}})
    repos = [{"name": f"acme/{n}", "private": i % 3 != 0, "lang": langs[i % len(langs)],
              "commits": int(800 / (i + 1.3))}
             for i, n in enumerate(["cms-core", "web-component-builder", "groupware", "gateway",
                                    "batch-jobs", "auth-service", "admin-ui", "infra", "notice-api",
                                    "sticky-book", "dotfiles", "playground", "docs", "etl"])]
    times = []
    for _ in range(2500):
        day = rnd.choices(range(7), [8, 9, 9, 8, 7, 2, 2])[0]
        hour = int(rnd.choice([rnd.gauss(11, 2), rnd.gauss(16, 2), rnd.gauss(22, 1.5)])) % 24
        t = dt.datetime(2025, 1, 6 + day, hour, rnd.randint(0, 59), tzinfo=dt.timezone.utc)
        times.append((t - dt.timedelta(hours=9)).isoformat())
    total = sum(n for _, n in days)
    return {
        "login": "sample",
        "totals": {"contributions": total, "commits": int(total * 0.8), "prs": 214, "issues": 61,
                   "reviews": 388, "private": int(total * 0.7), "repos": len(repos), "stars": 23,
                   "owned": 41},
        "days": days, "periods": periods, "repos": repos,
        "languages": {"Java": 5_200_000, "TypeScript": 2_100_000, "JavaScript": 1_400_000,
                      "PLSQL": 900_000, "HTML": 600_000, "SCSS": 300_000, "Kotlin": 200_000,
                      "Shell": 90_000, "Python": 50_000},
        "commit_times": times,
    }

# -------------------------------------------------------------- render ---


THEMES = {
    "light": {"bg": "#ffffff", "border": "#d0d7de", "text": "#1f2328", "sub": "#656d76",
              "grid": "#eaeef2", "accent": "#257de0", "empty": "#ebedf0", "other": "#a8b1bb",
              "series": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"],
              "seq": ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]},
    "dark": {"bg": "#0d1117", "border": "#30363d", "text": "#e6edf3", "sub": "#8d96a0",
             "grid": "#21262d", "accent": "#338ced", "empty": "#161b22", "other": "#6e7681",
             "series": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"],
             "seq": ["#0e3d7e", "#0f4a96", "#1757ac", "#1b64be", "#2370cd", "#338ced", "#6aabf1"]},
}
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
W_HALF, W_FULL = 480, 980


def fmt(n):
    n = int(round(n))
    if n >= 10000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return f"{n:,}"


def card(w, h, th, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}" role="img" aria-label="{escape(title)}">'
            f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="{th["bg"]}" '
            f'stroke="{th["border"]}"/>'
            f'<text x="20" y="32" font-size="15" font-weight="600" fill="{th["text"]}">{escape(title)}</text>'
            f'{body}</svg>')


def lang_order(data):
    """Fixed language order (by all-time commits, then bytes) so colors follow the entity."""
    score = Counter()
    for p in data["periods"]:
        score.update(p["langs"])
    ranked = [l for l, _ in score.most_common() if l != "Other"]
    if not ranked:
        ranked = [l for l, _ in Counter(data["languages"]).most_common()]
    return ranked[:7]


def lang_color(th, order, lang):
    return th["series"][order.index(lang)] if lang in order else th["other"]


def svg_summary(data, th):
    t = data["totals"]
    items = [("Contributions", t["contributions"]), ("Commits", t["commits"]),
             ("Pull requests", t["prs"]), ("Code reviews", t["reviews"]),
             ("Issues", t["issues"]), ("Repositories", t["repos"])]
    body = ""
    for i, (label, v) in enumerate(items):
        x, y = 20 + (i % 3) * 150, 82 + (i // 3) * 74
        body += (f'<text x="{x}" y="{y}" font-size="28" font-weight="700" fill="{th["text"]}">{fmt(v)}</text>'
                 f'<text x="{x}" y="{y + 22}" font-size="12" fill="{th["sub"]}">{label}</text>')
    share = t["private"] / t["contributions"] if t["contributions"] else 0
    bx, by, bw = 20, 196, W_HALF - 40
    body += (f'<rect x="{bx}" y="{by}" width="{bw}" height="8" rx="4" fill="{th["empty"]}"/>'
             f'<rect x="{bx}" y="{by}" width="{max(8, bw * share):.1f}" height="8" rx="4" fill="{th["accent"]}"/>'
             f'<text x="{bx}" y="{by + 26}" font-size="12" fill="{th["sub"]}">Private {share:.0%}</text>'
             f'<text x="{bx + bw}" y="{by + 26}" font-size="12" text-anchor="end" fill="{th["sub"]}">'
             f'Public {1 - share:.0%}</text>')
    return card(W_HALF, 240, th, "Overview", body)


def streaks(days):
    cur = longest = run = 0
    cur_start = run_start = long_range = None
    for d, n in days:
        if n > 0:
            if run == 0:
                run_start = d
            run += 1
            if run > longest:
                longest, long_range = run, (run_start, d)
        else:
            run = 0
    # current streak: walk back from today (today may still be 0)
    seq = list(days)
    if seq and seq[-1][1] == 0:
        seq = seq[:-1]
    end = seq[-1][0] if seq else None
    for d, n in reversed(seq):
        if n == 0:
            break
        cur += 1
        cur_start = d
    return cur, (cur_start, end), longest, long_range


def short(d):
    if not d:
        return "-"
    x = dt.date.fromisoformat(d)
    return f"{x.year % 100:02d}.{x.month:02d}.{x.day:02d}"


def svg_streak(data, th):
    cur, cr, longest, lr = streaks(data["days"])
    active = sum(1 for _, n in data["days"] if n > 0)
    cols = [(W_HALF / 6, fmt(active), "Active days", f'{short(data["days"][0][0]) if data["days"] else "-"} ~'),
            (W_HALF / 2, str(cur), "Current streak", f"{short(cr[0])} ~ {short(cr[1])}" if cur else "-"),
            (W_HALF * 5 / 6, str(longest), "Longest streak", f"{short(lr[0])} ~ {short(lr[1])}" if lr else "-")]
    body = ""
    cx = W_HALF / 2
    r = 46
    body += (f'<circle cx="{cx}" cy="118" r="{r}" fill="none" stroke="{th["empty"]}" stroke-width="7"/>')
    frac = min(1, cur / longest) if longest else 0
    if frac > 0:
        circ = 2 * math.pi * r
        body += (f'<circle cx="{cx}" cy="118" r="{r}" fill="none" stroke="{th["accent"]}" stroke-width="7" '
                 f'stroke-linecap="round" stroke-dasharray="{circ * frac:.1f} {circ:.1f}" '
                 f'transform="rotate(-90 {cx} 118)"/>')
    for x, big, label, rng in cols:
        y = 128
        body += (f'<text x="{x:.0f}" y="{y}" font-size="30" font-weight="700" text-anchor="middle" '
                 f'fill="{th["text"]}">{big}</text>'
                 f'<text x="{x:.0f}" y="{y + 64}" font-size="12" font-weight="600" text-anchor="middle" '
                 f'fill="{th["text"]}">{label}</text>'
                 f'<text x="{x:.0f}" y="{y + 82}" font-size="11" text-anchor="middle" fill="{th["sub"]}">{rng}</text>')
    return card(W_HALF, 240, th, "Streak", body)


def arc(cx, cy, r0, r1, a0, a1):
    large = 1 if a1 - a0 > math.pi else 0
    p = lambda r, a: (cx + r * math.sin(a), cy - r * math.cos(a))
    x0, y0 = p(r1, a0)
    x1, y1 = p(r1, a1)
    x2, y2 = p(r0, a1)
    x3, y3 = p(r0, a0)
    return (f"M{x0:.2f},{y0:.2f}A{r1},{r1} 0 {large} 1 {x1:.2f},{y1:.2f}"
            f"L{x2:.2f},{y2:.2f}A{r0},{r0} 0 {large} 0 {x3:.2f},{y3:.2f}Z")


def svg_languages(data, th):
    order = lang_order(data)
    langs = Counter(data["languages"])
    total = sum(langs.values()) or 1
    top = sorted(((l, langs[l]) for l in order if langs.get(l)), key=lambda kv: -kv[1])
    rest = total - sum(v for _, v in top)
    if rest > 0:
        top.append(("Other", rest))
    cx, cy, r1, r0 = 110, 138, 74, 48
    a, body = 0.0, ""
    for l, v in top:
        da = 2 * math.pi * v / total
        if da >= 2 * math.pi - 1e-6:
            body += (f'<circle cx="{cx}" cy="{cy}" r="{(r0 + r1) / 2}" fill="none" '
                     f'stroke="{lang_color(th, order, l)}" stroke-width="{r1 - r0}"/>')
        else:
            body += (f'<path d="{arc(cx, cy, r0, r1, a, a + da)}" fill="{lang_color(th, order, l)}" '
                     f'stroke="{th["bg"]}" stroke-width="2"/>')
        a += da
    body += (f'<text x="{cx}" y="{cy + 6}" font-size="16" font-weight="700" text-anchor="middle" '
             f'fill="{th["text"]}">{len(langs)}</text>'
             f'<text x="{cx}" y="{cy + 22}" font-size="10" text-anchor="middle" fill="{th["sub"]}">langs</text>')
    for i, (l, v) in enumerate(top):
        y = 66 + i * 21
        body += (f'<rect x="220" y="{y - 9}" width="10" height="10" rx="2" fill="{lang_color(th, order, l)}"/>'
                 f'<text x="238" y="{y}" font-size="12" fill="{th["text"]}">{escape(l)}</text>'
                 f'<text x="{W_HALF - 20}" y="{y}" font-size="12" text-anchor="end" fill="{th["sub"]}">'
                 f'{v / total:.1%}</text>')
    return card(W_HALF, 240, th, "Languages", body)


def smooth(points):
    if len(points) < 3:
        return "L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    d = f"{points[0][0]:.1f},{points[0][1]:.1f}"
    for i in range(1, len(points)):
        x0, y0 = points[i - 1]
        x1, y1 = points[i]
        mx = (x0 + x1) / 2
        d += f"C{mx:.1f},{y0:.1f} {mx:.1f},{y1:.1f} {x1:.1f},{y1:.1f}"
    return d


def nice_max(v):
    if v <= 0:
        return 1
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= v:
            return m * e
    return 10 * e


def svg_activity(data, th):
    last = data["days"][-30:]
    left, right, top, bottom = 44, W_HALF - 20, 52, 200
    mx = nice_max(max([n for _, n in last] + [1]))
    step = (right - left) / max(1, len(last) - 1)
    pts = [(left + i * step, bottom - (n / mx) * (bottom - top)) for i, (_, n) in enumerate(last)]
    body = ""
    for k in range(3):
        v = mx * k / 2
        y = bottom - (v / mx) * (bottom - top)
        body += (f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{th["grid"]}"/>'
                 f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="10" text-anchor="end" fill="{th["sub"]}">'
                 f'{fmt(v)}</text>')
    if pts:
        line = smooth(pts)
        body += (f'<defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1">'
                 f'<stop offset="0" stop-color="{th["accent"]}" stop-opacity="0.28"/>'
                 f'<stop offset="1" stop-color="{th["accent"]}" stop-opacity="0"/></linearGradient></defs>'
                 f'<path d="M{line}L{pts[-1][0]:.1f},{bottom}L{pts[0][0]:.1f},{bottom}Z" fill="url(#ag)"/>'
                 f'<path d="M{line}" fill="none" stroke="{th["accent"]}" stroke-width="2"/>')
        peak = max(range(len(last)), key=lambda i: last[i][1])
        px, py = pts[peak]
        body += (f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{th["accent"]}" stroke="{th["bg"]}" stroke-width="2"/>'
                 f'<text x="{px:.1f}" y="{py - 10:.1f}" font-size="11" font-weight="600" text-anchor="middle" '
                 f'fill="{th["text"]}">{last[peak][1]}</text>')
        for i in (0, len(last) // 2, len(last) - 1):
            d = dt.date.fromisoformat(last[i][0])
            body += (f'<text x="{pts[i][0]:.1f}" y="{bottom + 18}" font-size="10" text-anchor="middle" '
                     f'fill="{th["sub"]}">{d.month}/{d.day}</text>')
    total = sum(n for _, n in last)
    body += (f'<text x="{W_HALF - 20}" y="32" font-size="13" font-weight="600" text-anchor="end" '
             f'fill="{th["text"]}">{fmt(total)}</text>')
    return card(W_HALF, 240, th, "Last 30 days", body)


LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]
GRASS = {"light": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
         "dark": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]}


def level_of(data, date, count, nonzero):
    lv = data.get("levels", {}).get(date)
    if lv in LEVELS:
        return LEVELS.index(lv)
    if not count or not nonzero:
        return 0
    rank = sum(1 for v in nonzero if v <= count) / len(nonzero)
    return min(4, 1 + int(rank * 4 - 1e-9))


def svg_calendar(data, th, mode):
    """GitHub's own contribution calendar layout: last 53 weeks, Sunday-first columns."""
    days = dict(data["days"])
    end = dt.date.fromisoformat(data["days"][-1][0]) if data["days"] else dt.date.today()
    start = end - dt.timedelta(days=(end.weekday() + 1) % 7 + 52 * 7)
    nonzero = sorted(v for d, v in days.items() if v and d >= start.isoformat())
    cell, gap, left, top = 14, 3, 48, 64
    body, total, d = "", 0, start
    last_month = None
    while d <= end:
        col = (d - start).days // 7
        row = (d.weekday() + 1) % 7
        n = days.get(d.isoformat(), 0)
        total += n
        c = GRASS[mode][level_of(data, d.isoformat(), n, nonzero)]
        x, y = left + col * (cell + gap), top + row * (cell + gap)
        body += f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{c}"/>'
        if row == 0 and d.month != last_month and col < 52:
            if last_month is not None or d.day <= 7:
                body += (f'<text x="{x}" y="{top - 8}" font-size="11" fill="{th["text"]}">'
                         f'{d.strftime("%b")}</text>')
            last_month = d.month
        d += dt.timedelta(days=1)
    for row, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        body += (f'<text x="{left - 8}" y="{top + row * (cell + gap) + 11}" font-size="11" text-anchor="end" '
                 f'fill="{th["text"]}">{label}</text>')
    ly = top + 7 * (cell + gap) + 14
    lx = left + 53 * (cell + gap) - 5 * (cell + gap) - gap
    body += (f'<text x="{lx - 8}" y="{ly + 11}" font-size="11" text-anchor="end" fill="{th["sub"]}">Less</text>'
             + "".join(f'<rect x="{lx + i * (cell + gap)}" y="{ly}" width="{cell}" height="{cell}" rx="2.5" '
                       f'fill="{c}"/>' for i, c in enumerate(GRASS[mode]))
             + f'<text x="{lx + 5 * (cell + gap) + 5}" y="{ly + 11}" font-size="11" fill="{th["sub"]}">More</text>')
    return card(W_FULL, ly + 34, th, f"{total:,} contributions in the last year", body)


def svg_monthly(data, th):
    months = Counter()
    for d, n in data["days"]:
        months[d[:7]] += n
    keys = sorted(months)
    left, right, top, bottom = 50, W_FULL - 20, 56, 230
    mx = nice_max(max(months.values() or [1]))
    n = max(1, len(keys))
    slot = (right - left) / n
    bw = max(2, slot - 2)
    body = ""
    for k in range(5):
        v = mx * k / 4
        y = bottom - (v / mx) * (bottom - top)
        body += (f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{th["grid"]}"/>'
                 f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="10" text-anchor="end" fill="{th["sub"]}">'
                 f'{fmt(v)}</text>')
    peak = max(keys, key=lambda k: months[k]) if keys else None
    for i, k in enumerate(keys):
        v = months[k]
        h = (v / mx) * (bottom - top)
        x = left + i * slot + (slot - bw) / 2
        r = min(3, bw / 2, h / 2) if h else 0
        fill = th["accent"]
        body += (f'<path d="M{x:.1f},{bottom}V{bottom - h + r:.1f}Q{x:.1f},{bottom - h:.1f} {x + r:.1f},{bottom - h:.1f}'
                 f'H{x + bw - r:.1f}Q{x + bw:.1f},{bottom - h:.1f} {x + bw:.1f},{bottom - h + r:.1f}V{bottom}Z" '
                 f'fill="{fill}"/>' if h else "")
        if k.endswith("-01") or i == 0:
            body += (f'<line x1="{x - 1:.1f}" x2="{x - 1:.1f}" y1="{top - 6}" y2="{bottom + 6}" '
                     f'stroke="{th["border"]}" stroke-dasharray="2 3"/>' if i else "")
            body += (f'<text x="{x:.1f}" y="{bottom + 20}" font-size="11" fill="{th["sub"]}">{k[:4]}</text>')
        if k == peak:
            body += (f'<text x="{x + bw / 2:.1f}" y="{bottom - h - 6:.1f}" font-size="11" font-weight="600" '
                     f'text-anchor="middle" fill="{th["text"]}">{fmt(v)}</text>')
    # 6-month moving average
    avg = []
    for i in range(len(keys)):
        win = [months[keys[j]] for j in range(max(0, i - 5), i + 1)]
        avg.append((left + i * slot + slot / 2, bottom - (sum(win) / len(win) / mx) * (bottom - top)))
    if len(avg) > 2:
        body += f'<path d="M{smooth(avg)}" fill="none" stroke="{th["series"][1]}" stroke-width="2"/>'
    body += (f'<rect x="{W_FULL - 230}" y="22" width="10" height="10" rx="2" fill="{th["accent"]}"/>'
             f'<text x="{W_FULL - 214}" y="31" font-size="11" fill="{th["sub"]}">Monthly</text>'
             f'<line x1="{W_FULL - 150}" x2="{W_FULL - 134}" y1="27" y2="27" stroke="{th["series"][1]}" stroke-width="2"/>'
             f'<text x="{W_FULL - 128}" y="31" font-size="11" fill="{th["sub"]}">6-month average</text>')
    return card(W_FULL, 260, th, "Contributions per month", body)


def svg_language_trend(data, th):
    order = lang_order(data)
    periods = [p for p in data["periods"]]
    # drop leading empty quarters
    while periods and not sum(periods[0]["langs"].values()):
        periods.pop(0)
    keys = order + ["Other"]
    left, right, top, bottom = 50, W_FULL - 160, 56, 230
    body = ""
    if not periods:
        return card(W_FULL, 260, th, "Commit share by language", body)
    shares = []
    for p in periods:
        tot = sum(p["langs"].values())
        row = {k: 0.0 for k in keys}
        for l, v in p["langs"].items():
            row[l if l in order else "Other"] += v / tot if tot else 0
        if not tot:
            row = None
        shares.append(row)
    # carry forward quarters without commits so the stream stays continuous
    last = {k: (1.0 if k == "Other" else 0.0) for k in keys}
    for i, s in enumerate(shares):
        if s is None:
            shares[i] = dict(last)
        last = shares[i]
    n = len(shares)
    xs = [left + (right - left) * (i / max(1, n - 1)) for i in range(n)]
    for k in range(5):
        y = bottom - (k / 4) * (bottom - top)
        body += (f'<text x="{left - 8}" y="{y + 4:.1f}" font-size="10" text-anchor="end" fill="{th["sub"]}">'
                 f'{k * 25}%</text>')
    base = [0.0] * n
    label_y = {}
    for k in keys:
        lo = [bottom - b * (bottom - top) for b in base]
        hi_v = [base[i] + shares[i][k] for i in range(n)]
        hi = [bottom - b * (bottom - top) for b in hi_v]
        if max(shares[i][k] for i in range(n)) > 0:
            if n == 1:
                path = f"M{left},{hi[0]:.1f}H{right}V{lo[0]:.1f}H{left}Z"
            else:
                top_pts = list(zip(xs, hi))
                bot_pts = list(zip(xs, lo))[::-1]
                path = f"M{smooth(top_pts)}L{smooth(bot_pts)}Z"
            body += (f'<path d="{path}" fill="{lang_color(th, order, k) if k != "Other" else th["other"]}" '
                     f'stroke="{th["bg"]}" stroke-width="1.5"/>')
            label_y[k] = (hi[-1] + lo[-1]) / 2
        base = hi_v
    for i, p in enumerate(periods):
        if p["label"].endswith("Q1") or i == 0:
            body += (f'<text x="{xs[i]:.1f}" y="{bottom + 20}" font-size="11" text-anchor="middle" '
                     f'fill="{th["sub"]}">{p["label"][:4]}</text>')
    # legend on the right, in stack order
    for i, k in enumerate(reversed([k for k in keys if k in label_y])):
        y = top + 6 + i * 20
        c = lang_color(th, order, k) if k != "Other" else th["other"]
        body += (f'<rect x="{right + 22}" y="{y - 9}" width="10" height="10" rx="2" fill="{c}"/>'
                 f'<text x="{right + 38}" y="{y}" font-size="12" fill="{th["text"]}">{escape(k)}</text>')
    return card(W_FULL, 260, th, "Commit share by language", body)


def svg_punchcard(data, th, tz_hours):
    grid = Counter()
    for t in data["commit_times"]:
        x = dt.datetime.fromisoformat(t.replace("Z", "+00:00")) + dt.timedelta(hours=tz_hours)
        grid[(x.weekday(), x.hour)] += 1
    mx = max(grid.values() or [1])
    left, top, cw, ch = 54, 60, (W_HALF - 74) / 24, 24
    body = ""
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for d in range(7):
        y = top + d * ch + ch / 2
        body += (f'<text x="{left - 10}" y="{y + 4:.1f}" font-size="11" text-anchor="end" '
                 f'fill="{th["sub"]}">{days[d]}</text>')
        for h in range(24):
            v = grid[(d, h)]
            x = left + h * cw + cw / 2
            if v:
                r = 2 + (min(cw, ch) / 2 - 2.5) * math.sqrt(v / mx)
                body += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{th["accent"]}"/>'
            else:
                body += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.5" fill="{th["grid"]}"/>'
    for h in (0, 6, 12, 18, 23):
        body += (f'<text x="{left + h * cw + cw / 2:.1f}" y="{top + 7 * ch + 16}" font-size="10" '
                 f'text-anchor="middle" fill="{th["sub"]}">{h}h</text>')
    sign = "+" if tz_hours >= 0 else "-"
    body += (f'<text x="{W_HALF - 20}" y="32" font-size="11" text-anchor="end" fill="{th["sub"]}">'
             f'UTC{sign}{abs(tz_hours)} · {fmt(sum(grid.values()))} commits</text>')
    return card(W_HALF, 260, th, "Commit hours", body)


def squarify(items, x, y, w, h):
    """Squarified treemap. items: list of (key, value) sorted desc. Returns {key: (x, y, w, h)}."""
    out = {}
    items = [(k, v) for k, v in items if v > 0]
    total = sum(v for _, v in items)
    if not items or w <= 0 or h <= 0:
        return out
    scale = w * h / total
    rects = [(k, v * scale) for k, v in items]

    def worst(row, side):
        s = sum(a for _, a in row)
        return max(max(side * side * a / (s * s), s * s / (side * side * a)) for _, a in row)

    while rects:
        side = min(w, h)
        row = [rects.pop(0)]
        while rects and worst(row + [rects[0]], side) <= worst(row, side):
            row.append(rects.pop(0))
        s = sum(a for _, a in row)
        if w >= h:
            cw = s / h
            yy = y
            for k, a in row:
                out[k] = (x, yy, cw, a / cw)
                yy += a / cw
            x, w = x + cw, w - cw
        else:
            rh = s / w
            xx = x
            for k, a in row:
                out[k] = (xx, y, a / rh, rh)
                xx += a / rh
            y, h = y + rh, h - rh
    return out


def svg_treemap(data, th, mask_private):
    order = lang_order(data)
    repos = sorted(data["repos"], key=lambda r: -r["commits"])
    top, rest = repos[:12], repos[12:]
    items, meta = [], {}
    pcount = 0
    for r in top:
        if r["private"] and mask_private:
            pcount += 1
            label = f"private-{pcount}"
        else:
            label = r["name"].split("/", 1)[1]
        key = r["name"]
        items.append((key, r["commits"]))
        meta[key] = (label, r["lang"], r["commits"])
    if rest:
        items.append(("__other__", sum(r["commits"] for r in rest)))
        meta["__other__"] = (f"+{len(rest)} more", "Other", items[-1][1])
    items.sort(key=lambda kv: -kv[1])
    rects = squarify(items, 20, 50, W_HALF - 40, 190)
    body = ""
    for k, (x, y, w, h) in rects.items():
        label, lang, v = meta[k]
        c = lang_color(th, order, lang) if lang != "Other" else th["other"]
        body += (f'<rect x="{x + 1:.1f}" y="{y + 1:.1f}" width="{max(0, w - 2):.1f}" height="{max(0, h - 2):.1f}" '
                 f'rx="4" fill="{c}"/>')
        if w > 56 and h > 34:
            fs = 12 if w > 90 else 10
            maxc = int((w - 12) / (fs * 0.58))
            text = label if len(label) <= maxc else label[:max(1, maxc - 1)] + "…"
            body += (f'<text x="{x + 8:.1f}" y="{y + 18:.1f}" font-size="{fs}" font-weight="600" fill="#ffffff">'
                     f'{escape(text)}</text>'
                     f'<text x="{x + 8:.1f}" y="{y + 18 + fs + 3:.1f}" font-size="{fs - 1}" fill="#ffffff" '
                     f'fill-opacity="0.85">{fmt(v)}</text>')
    return card(W_HALF, 260, th, "Commits by repository", body)


def main():
    out = os.environ.get("OUT_DIR", "dashboard")
    tz = int(os.environ.get("TZ_OFFSET", "9"))
    mask = os.environ.get("MASK_PRIVATE", "true").lower() != "false"
    if "--sample" in sys.argv:
        data = sample()
    else:
        token, login = os.environ.get("GH_TOKEN"), os.environ.get("GH_LOGIN")
        if not token or not login:
            sys.exit("GH_TOKEN and GH_LOGIN are required (or pass --sample)")
        data = fetch(token, login)
    os.makedirs(out, exist_ok=True)
    for name, th in THEMES.items():
        charts = {
            "overview": svg_summary(data, th),
            "streak": svg_streak(data, th),
            "languages": svg_languages(data, th),
            "activity": svg_activity(data, th),
            "calendar": svg_calendar(data, th, name),
            "monthly": svg_monthly(data, th),
            "language-trend": svg_language_trend(data, th),
            "punchcard": svg_punchcard(data, th, tz),
            "treemap": svg_treemap(data, th, mask),
        }
        for k, svg in charts.items():
            with open(os.path.join(out, f"{k}-{name}.svg"), "w", encoding="utf-8") as f:
                f.write(svg)
    print(f"wrote {len(charts) * len(THEMES)} SVGs to {out}/")


if __name__ == "__main__":
    main()
