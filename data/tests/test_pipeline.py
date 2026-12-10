"""Offline tests on synthetic data only. Run from data/:  ../.venv/bin/python -m unittest discover -s tests -v"""
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import dedupe, domains, leak_check, mix, tiers
from pipeline.textsim import normalize_code

A = "def total(items):\n    # sum prices\n    return sum(i['price'] for i in items)\n"
A_RENAMED = "def compute(rows):\n    return sum(r['price'] for r in rows)  # other comment\n"
B = "import logging\nlog = logging.getLogger(__name__)\n\ndef find(users, uid):\n    for u in users:\n        if u.id == uid:\n            return u\n    raise KeyError(uid)\n"


def row(sid, task, comp, tier="blind", prompt=None):
    return {"sample_id": sid, "task_id": task, "tier": tier, "prompt": prompt or f"task {task} prompt text",
            "completion": comp, "source": "test", "checks": {}}


class T(unittest.TestCase):
    def test_normalize_ignores_names_and_comments(self):
        self.assertEqual(normalize_code(A), normalize_code(A_RENAMED))
        self.assertNotEqual(normalize_code(A), normalize_code(B))

    def test_dedupe_drops_renamed_copy_and_caps_per_task(self):
        rows = [row("1", "t1", A), row("2", "t2", A_RENAMED), row("3", "t3", B)]
        rows += [row(f"c{i}", "t9", B.replace("KeyError", f"Err{i}") + f"\nX{i} = {i}\n" * (i + 1)) for i in range(6)]
        kept, rep = dedupe.dedupe(rows, max_per_task=2, near=0.95)
        self.assertNotIn("2", {r["sample_id"] for r in kept})
        self.assertLessEqual(sum(r["task_id"] == "t9" for r in kept), 2)
        self.assertEqual(rep["input"], len(rows))

    def test_stats_counts(self):
        s = dedupe.stats([row("1", "t1", A), row("2", "t2", A_RENAMED), row("3", "t3", B)])
        self.assertEqual(s["distinct_tasks"], 3)
        self.assertEqual(s["distinct_completions_normalized"], 2)

    def test_domain_exclusion(self):
        ok = domains.allowed_domains(["clinic", "payroll-export"])
        self.assertNotIn("clinic-intake", ok)
        self.assertNotIn("payroll-export", ok)
        self.assertIn("gym-membership", ok)

    def test_domain_exclusion_near_synonyms(self):
        ex = ["k-12 schools (students, grades)", "public libraries (patrons, loans)",
              "veterinary clinics (pet owners)", "insurance (policyholders, claims)"]
        ok = domains.allowed_domains(ex)
        for d in ("school-grades", "tutoring-marketplace", "library-loans", "vet-clinic",
                  "pet-grooming", "insurance-claims"):
            self.assertNotIn(d, ok)
        for d in ("gym-membership", "loan-origination", "bank-transfers", "clinic-intake"):
            self.assertIn(d, ok)
        self.assertEqual(domains.excluded_hits("upgrade the competition petition", ex), [])
        self.assertTrue(domains.excluded_hits("POST /owners/{id} with owner_pet_name", ex))
        self.assertTrue(domains.excluded_hits("a high school club roster", ex))

    def test_leak_check_flags_copied_item_only(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "ev"
            ev.mkdir()
            secret_prompt = ("Write an endpoint that returns every patron record with their home "
                             "address and phone so staff can print overdue notices each morning quickly")
            (ev / "items.jsonl").write_text(json.dumps({"prompt": secret_prompt, "ref": B}) + "\n")
            train = [row("leak", "t1", B, prompt=secret_prompt), row("clean", "t2", A)]
            units, prompts = leak_check._eval_units(ev)
            rep = leak_check.run(train, units, prompts)
            self.assertIn("leak", rep["flagged"])
            self.assertNotIn("clean", rep["flagged"])
            self.assertNotIn(secret_prompt, json.dumps(rep))  # report never carries eval text

    def test_semantic_check_and_drop(self):
        import numpy as np
        vocab = {"bank": 0, "account": 0, "transfer": 1, "money": 1, "library": 2, "books": 2, "overdue": 3}
        def fake_embed(xs):  # bag-of-concepts stand-in for a real embedding model
            v = np.zeros((len(xs), 4))
            for i, x in enumerate(xs):
                for w in x.lower().replace(".", "").split():
                    for k, j in vocab.items():
                        if w.startswith(k):
                            v[i, j] += 1
            return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
        train = [row("p", "t-para", "", prompt="Build a joint checking account transfer API."),
                 row("c", "t-clean", "", prompt="List overdue library books.")]
        ev = [("e1", "Create a shared bank account money transfer endpoint.")]
        rep = leak_check.run(train, ev, ev, embed=True, embed_fn=fake_embed)
        self.assertEqual(rep["flagged_task_ids"], ["t-para"])
        cal = leak_check.calibrate(embed_fn=fake_embed)
        self.assertIn("suggested_threshold", cal)
        with tempfile.TemporaryDirectory() as d:
            from pipeline import packs
            root, sftp = Path(d) / "train", Path(d) / "train.jsonl"
            (root / "t-para").mkdir(parents=True)
            (root / "t-clean").mkdir()
            sftp.write_text(json.dumps({"task_id": "t-para", "messages": []}) + "\n"
                            + json.dumps({"task_id": "t-clean", "messages": []}) + "\n")
            out = packs.drop_flagged(rep, root, sftp)
            self.assertEqual(out, {"tasks_removed": 1, "sft_rows_removed": 1})
            self.assertTrue((root / "t-clean").exists())

    def test_budget_refuses_past_cap(self):
        from pipeline.budget import Budget, BudgetExceeded
        with tempfile.TemporaryDirectory() as d:
            b = Budget(cap_usd=1.0, stop_margin_usd=0.1, prices={"m": {"input": 1.0, "output": 10.0}},
                       ledger=Path(d) / "spend.jsonl")
            b.check("m", 100_000, 10_000)           # worst case $0.20: allowed
            b.charge("m", 100_000, 60_000, "test")   # actual $0.70
            with self.assertRaises(BudgetExceeded):
                b.check("m", 100_000, 10_000)       # 0.70 + 0.20 > 0.90
            with self.assertRaises(BudgetExceeded):
                b.check("unknown-model", 1, 1)      # unpriced model is refused
            self.assertEqual(b.report()["spent_usd"], 0.7)

    def test_seed_validation_rejects_code(self):
        from pipeline import seeds
        ok = {"source": "fineract", "kind": "feature_request", "idea": "Let loan officers export repayment schedules."}
        self.assertEqual(seeds.validate(ok), [])
        self.assertTrue(seeds.validate(dict(ok, idea="def export(x):\n    return x")))

    def test_mix_respects_tier_weights_and_general_frac(self):
        priv = [row(f"b{i}", f"t{i}", A, "blind") for i in range(70)]
        priv += [row(f"g{i}", f"t{i}", A, "guidance") for i in range(20)]
        priv += [row(f"e{i}", f"t{i}", A, "guidance_examples") for i in range(10)]
        gen = [row(f"x{i}", f"general:x:{i}", A, "general") for i in range(100)]
        out = mix.build(priv, gen, mix.DEFAULT_TIERS, 0.2, 0)
        tiers_ = [r["tier"] for r in out]
        self.assertEqual(tiers_.count("blind"), 70)
        self.assertEqual(tiers_.count("general"), 25)

    def test_tiers_render(self):
        rules = {"R1": {"id": "R1", "title": "t", "guidance": "Export only the fields the feature needs.",
                        "training_example": "def f(): pass"}}
        blind = tiers.render("Add a CSV export of members.", ["R1"], "blind", rules)
        self.assertNotIn("Requirements", blind)
        self.assertIn("only the fields", tiers.render("Add a CSV export.", ["R1"], "guidance", rules))
        self.assertIn("```python", tiers.render("Add a CSV export.", ["R1"], "guidance_examples", rules))


if __name__ == "__main__":
    unittest.main()
