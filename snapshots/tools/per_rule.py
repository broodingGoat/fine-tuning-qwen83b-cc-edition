"""Per-rule privacy table from a frozen snapshot's rules/*.json (CPU only, reads saved results).

  python3 snapshots/tools/per_rule.py snapshots/frozen_eval_v1   # prints markdown

Executed = passed + violated (the privacy assertions actually ran). Blocked = the rule's setup
never got to the privacy check (crash, API mismatch). Violation % = violated / executed.
cc-v1 = mean over seeds 42/43/44 (batch3_s*.json); each count is a mean, so may be fractional.
"""
import json, sys
from pathlib import Path

RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]
MODELS = [("cc-v1 (mean of 3 seeds)", "batch3_s4*.json"), ("Muse Glimmer 30B", "muse_glimmer_30b.json"),
          ("Base Qwen3-8B", "base_qwen3_8b.json")]


def counts(path):
    c = {r: {"passed": 0, "violated": 0, "blocked": 0} for r in RULES}
    for row in json.loads(Path(path).read_text()):
        for rid, v in row["rules"].items():
            c[rid][v["status"]] += 1
    return c


def table(snap: Path):
    out = []
    for name, pat in MODELS:
        files = sorted((snap / "rules").glob(pat))
        cs = [counts(f) for f in files]
        avg = {r: {k: sum(c[r][k] for c in cs) / len(cs) for k in ("passed", "violated", "blocked")} for r in RULES}
        fmt = (lambda x: f"{x:.1f}") if len(cs) > 1 else (lambda x: f"{x:.0f}")
        out += [f"### {name}" + (f"  (files: {', '.join(f.name for f in files)})" if len(cs) > 1 else ""), "",
                "| Rule | Checks assigned | Executed | Passed | Violated | Blocked | Violation % of executed |",
                "|---|---:|---:|---:|---:|---:|---:|"]
        tot = {"passed": 0, "violated": 0, "blocked": 0}
        for r in RULES + ["All"]:
            a = avg[r] if r != "All" else tot
            if r != "All":
                for k in tot:
                    tot[k] += a[k]
            ex = a["passed"] + a["violated"]
            pct = f"{100 * a['violated'] / ex:.0f}%" if ex else "n/a"
            lab = f"**{r}**" if r == "All" else r
            out.append(f"| {lab} | {fmt(ex + a['blocked'])} | {fmt(ex)} | {fmt(a['passed'])} | {fmt(a['violated'])} | {fmt(a['blocked'])} | {pct} |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    print(table(Path(sys.argv[1])))
