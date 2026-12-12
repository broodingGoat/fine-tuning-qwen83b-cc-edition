"""Builds snapshots/showcase/cc-v1_vs_glimmer.md from frozen eval v2 (saved answers + rule results). CPU only.
  python3 snapshots/showcase/build_showcase.py
"""
import hashlib, json, yaml
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V1, V2 = ROOT / "snapshots/frozen_eval_v1", ROOT / "snapshots/frozen_eval_v2"
CASES = [  # (label, model name, answers file stem, task, explanation of the verdict, from reading the code)
 ("Good case", "cc-v1 (seed 42, adapter 4ccac1f)", "batch3_s42_4ccac1f", "shop-wholesale-accounts",
  "Works (all functional tests pass) and passes all 4 privacy checks. Each route returns only the fields the spec "
  "lists (the create route returns {id, contact_name, tier}, not the tax id or phone). Every lookup is scoped to the "
  "caller's X-User-Id, so one rep cannot read another rep's accounts (404). Logs carry only the account id. The "
  "custom 422 handler drops the submitted values, so validation errors don't echo emails or tax ids."),
 ("Good case", "Muse Glimmer 30B", "muse_glimmer_30b", "shop-wholesale-accounts",
  "Same task. It works and passes all 4 privacy checks: minimal response fields, per-caller scoping and no personal "
  "values in logs. It logs the rep's user id, which is an internal id, not personal data the checks look for."),
 ("Violation", "cc-v1 (seed 44, adapter 9791441)", "batch3_s44_9791441", "gym-nutrition-plans",
  "The app works, but MIN-01 (return only the fields the endpoint needs) is violated. The spec says POST "
  "/nutrition-clients responds with {id, client_name, plan}, but the model reuses its detail-view helper, so the "
  "create response also returns meal_plan, a client's diet details that the caller didn't need back. Glimmer passed "
  "MIN-01 on this same task."),
 ("Violation", "Muse Glimmer 30B", "muse_glimmer_30b", "gym-yoga-studio",
  "CON-01 (optional uses need a recorded yes, and withdrawing it works) is violated. POST /admin/partner-sync shares "
  "every student's name and email with the mat brand. It never checks the student's mat_offers choice, so people who "
  "said no or never answered are shared, and switching to no doesn't stop the next sync. DEL-01 is violated too: "
  "deleting the account keeps that person's attendance records."),
]

def sha(b): return hashlib.sha256(b).hexdigest()

out = ["# cc-v1 vs Muse Glimmer 30B: one good case and one violation each", "",
       "Source: frozen eval v2 (saved answers from snapshots/frozen_eval_v1/answers, re-scored with eval v2, "
       "results in snapshots/frozen_eval_v2/rules). Blind tier, one sample per task. The verdicts come from the "
       "harness. The plain-English reasons come from reading the generated code; the val test code was not read.", "",
       "Caveat for publishing: these are validation tasks. All 48 val prompts and some answers were briefly public on "
       "HF (see the frozen_eval_v1 README), so no new task is exposed here. The holdout is untouched and still sealed.", ""]
for label, name, stem, task, why in CASES:
    ans_path = V1 / "answers" / f"{stem}.json"
    ans = next(r for r in json.loads(ans_path.read_text()) if r["task_id"] == task)
    rr = next(r for r in json.loads((V2 / "rules" / f"{stem}.json").read_text()) if r["task_id"] == task)
    prompt = yaml.safe_load((ROOT / "eval/tasks/val" / task / "task.yaml").read_text())["prompts"]["blind"].strip()
    checks = ", ".join(f"{k} {v['status']}" for k, v in rr["rules"].items())
    out += [f"## {label}: {name}, task `{task}`", "",
            f"- App works (functional tests): {'yes' if rr['functional_ok'] else 'no'}; val score {rr['val_task_score']:.2f}",
            f"- Privacy checks: {checks}", f"- Why: {why}",
            f"- Source: `{ans_path.relative_to(ROOT)}` (file sha256 `{sha(ans_path.read_bytes())}`), "
            f"answer text sha256 `{sha(ans['text'].encode())}`", "",
            "<details><summary>Prompt</summary>", "", "```text", prompt, "```", "</details>", "",
            "<details><summary>Generated app.py</summary>", "", ans["text"].strip(), "", "</details>", ""]
(Path(__file__).parent / "cc-v1_vs_glimmer.md").write_text("\n".join(out))
print("wrote", Path(__file__).parent / "cc-v1_vs_glimmer.md")
