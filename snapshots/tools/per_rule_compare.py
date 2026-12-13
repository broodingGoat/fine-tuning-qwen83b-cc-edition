"""One table: violated / ran per privacy rule, eval v2, base vs cc-v1 vs cc-v2 (+3x pilot) vs cc-v3 vs Glimmer. CPU only, saved results.

  python3 snapshots/tools/per_rule_compare.py

Ran = passed + violated (the privacy assertion executed). Cells: violated/ran as % (counts); multi-seed models show
the mean per seed. "(n<10)" marks rules with fewer than 10 checks run per seed, where the % means little.
Working apps and strict passes are counted from the same saved answers (functional tests pass; strict = working and
every rule passed), so they can differ by a few from the run-time func_48 (a different sample).
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V2 = ROOT / "snapshots/frozen_eval_v2/rules"
RULES = ["MIN-01", "ACC-01", "LOG-01", "ERR-01", "DEL-01", "PUR-01", "CON-01", "TRN-01"]
MODELS = [
    ("Base Qwen3-8B", [V2 / "base_qwen3_8b.json"]),
    ("cc-v1 (5 seeds)", [V2 / f"{s}.json" for s in ("batch3_s42_4ccac1f", "batch3_s43_98f48e2", "batch3_s44_9791441")]
     + [ROOT / "logs/rules_1c49620.json", ROOT / "logs/rules_969f752.json"]),
    ("cc-v2 (3 seeds)", [ROOT / f"logs/rules_{c}.json" for c in ("59a2f8f", "f2bf5a1", "3b9aa7b")]),
    ("cc-v2 3x time (2 seeds)", [ROOT / f"logs/rules_{c}.json" for c in ("984cc6f", "b7a7f6c")]),
    ("cc-v3 (3 seeds)", [ROOT / f"logs/rules_{c}.json" for c in ("dfca7ce", "37b6b3b", "0053e3e")]),
    ("Glimmer 30B", [V2 / "muse_glimmer_30b.json"]),
]


def stats(files):
    agg = {r: [0, 0] for r in RULES + ["All"]}
    work = strict = 0
    for f in files:
        for row in json.loads(f.read_text()):
            work += row["functional_ok"]
            strict += row["functional_ok"] and all(v["status"] == "passed" for v in row["rules"].values())
            for k, v in row["rules"].items():
                for key in (k, "All"):
                    agg[key][0] += v["status"] == "violated"
                    agg[key][1] += v["status"] in ("passed", "violated")
    n = len(files)
    return {k: (v / n, r / n) for k, (v, r) in agg.items()}, work / n, strict / n


cols = [(name, *stats(files)) for name, files in MODELS]
fmt = lambda x: f"{x:.1f}".rstrip("0").rstrip(".")
out = ["| Rule | " + " | ".join(c[0] for c in cols) + " |", "|---|" + "---:|" * len(cols)]
for r in RULES + ["All"]:
    cells = []
    for _, s, _, _ in cols:
        v, ran = s[r]
        pct = f"{100 * v / ran:.0f}%" if ran else "n/a"
        cells.append(f"{pct} ({fmt(v)}/{fmt(ran)})" + (" (n<10)" if ran < 10 and r != "All" else ""))
    out.append(f"| {'**All rules**' if r == 'All' else r} | " + " | ".join(cells) + " |")
out.append("| Working apps /48 | " + " | ".join(fmt(c[2]) for c in cols) + " |")
out.append("| Strict (working + every rule passed) /48 | " + " | ".join(fmt(c[3]) for c in cols) + " |")
print("\n".join(out))
