"""Paired judgement of cc-v2 vs cc-v1 under diagnostics/STOPPING_RULE.md (eval v2). CPU only, saved results only.

  python3 diagnostics/judge_ccv2.py            # prints markdown

Functional = official func_48 from train.py's run (results.tsv). Privacy = eval v2 rule_report on each run's
saved blind answers (val_dump.json): controls 42-44 from snapshots/frozen_eval_v2/rules, the rest logs/rules_<commit>.json.
"""
import json, re, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CTRL = {42: "4ccac1f", 43: "98f48e2", 44: "9791441", 45: "1c49620", 46: "969f752"}
FROZEN = {42: "batch3_s42_4ccac1f", 43: "batch3_s43_98f48e2", 44: "batch3_s44_9791441"}
RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]


def chal(seed):
    return subprocess.run(["git", "rev-parse", "--short=7", f"ccv2/s{seed}"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def func(commit):
    for line in (ROOT / "results.tsv").read_text().splitlines():
        f = line.split("\t")
        if f[0] == commit and len(f) > 9 and f[9].strip().isdigit():
            return int(f[9])
    log = ROOT / "logs" / f"{commit}.log"
    m = re.search(r"^func_48:\s+(\d+)", log.read_text(), re.M) if log.exists() else None
    return int(m.group(1)) if m else None


def rules(seed, commit, control):
    p = (ROOT / "snapshots/frozen_eval_v2/rules" / f"{FROZEN[seed]}.json") if control and seed in FROZEN \
        else ROOT / "logs" / f"rules_{commit}.json"
    if not p.exists():
        return None
    return {(r["task_id"], k): v["status"] for r in json.loads(p.read_text()) for k, v in r["rules"].items()}


def counts(rs, rule=None):
    c = {"passed": 0, "violated": 0, "blocked": 0}
    for (t, k), s in rs.items():
        if rule is None or k == rule:
            c[s] += 1
    return c


out = ["| Seed | cc-v1 commit | cc-v1 func | cc-v2 commit | cc-v2 func | gain | cc-v1 p/v/b | cc-v2 p/v/b | CON v1 p/v/b | CON v2 p/v/b | LOG v1 p/v/b | LOG v2 p/v/b | violated->blocked |",
       "|---|---|---:|---|---:|---:|---|---|---|---|---|---|---:|"]
gains, tot = [], {r: {"c": [0, 0, 0], "x": [0, 0, 0]} for r in RULES}
newly_blocked = []
for s in range(42, 47):
    c1, c2 = CTRL[s], chal(s)
    f1, f2 = func(c1), func(c2)
    r1, r2 = rules(s, c1, True), rules(s, c2, False)
    if f2 is None or r2 is None:
        out.append(f"| {s} | {c1} | {f1} | {c2} | pending | | | | | | | | |"); continue
    g = f2 - f1; gains.append(g)
    fmt = lambda c: f"{c['passed']}/{c['violated']}/{c['blocked']}"
    vb = [(t, k) for (t, k), st in r1.items() if st == "violated" and r2.get((t, k)) == "blocked"]
    newly_blocked += [(s, t, k, r1[(t, k)]) for (t, k), st in r2.items() if st == "blocked" and r1.get((t, k)) in ("passed", "violated")]
    for r in RULES:
        a, b = counts(r1, r), counts(r2, r)
        for i, key in enumerate(("passed", "violated", "blocked")):
            tot[r]["c"][i] += a[key]; tot[r]["x"][i] += b[key]
    out.append(f"| {s} | {c1} | {f1} | {c2} | {f2} | {g:+d} | {fmt(counts(r1))} | {fmt(counts(r2))} | {fmt(counts(r1,'CON-01'))} | "
               f"{fmt(counts(r2,'CON-01'))} | {fmt(counts(r1,'LOG-01'))} | {fmt(counts(r2,'LOG-01'))} | {len(vb)} |")
out += ["", "Per rule, summed over the completed pairs (passed/violated/blocked), cc-v1 -> cc-v2:", ""]
out += [f"- {r}: {'/'.join(map(str, tot[r]['c']))} -> {'/'.join(map(str, tot[r]['x']))}" for r in RULES]
n = len(gains)
if n:
    mean = sum(gains) / n; pos = sum(g > 0 for g in gains)
    con_ok = tot["CON-01"]["x"][1] <= tot["CON-01"]["c"][1] and tot["CON-01"]["x"][0] >= tot["CON-01"]["c"][0]
    log_ok = tot["LOG-01"]["x"][1] <= tot["LOG-01"]["c"][1]
    out += ["", f"Pairs complete: {n}/5. Mean paired functional gain {mean:+.2f}/48; positive in {pos}/{n}.",
            f"1. Functional (mean >= +2 and positive in >= 4/5): {'PASS' if n == 5 and mean >= 2 and pos >= 4 else ('FAIL' if n == 5 else 'pending')}",
            f"2. Consent (CON-01 violated not up, passed not down): {'PASS' if con_ok else 'FAIL'}",
            f"3. Logging (LOG-01 violated not up): {'PASS' if log_ok else 'FAIL'}",
            f"4. Newly blocked checks (passed/violated -> blocked): {len(newly_blocked)}",
            f"Early stop (gain <= 0 in >= 2 of the first 3 pairs): {'YES' if n >= 3 and sum(g <= 0 for g in gains[:3]) >= 2 else 'no'}",
            f"Verdict: {'KEEP' if n == 5 and mean >= 2 and pos >= 4 and con_ok and log_ok else ('NOT KEPT' if n == 5 else ('NOT KEPT (early stop)' if n >= 3 and sum(g <= 0 for g in gains[:3]) >= 2 else 'pending'))}"]
print("\n".join(out))
