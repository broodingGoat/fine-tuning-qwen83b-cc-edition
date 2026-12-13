# CPU diagnosis of the 12 audited cc-v1 apps

Pre-registered minimal repairs (rules R1-R5 in PREREGISTRATION.md), at most 3 rounds per app, then replay of the unchanged val tests with prepare.verify_batch. Repaired outputs are diagnosis only and never enter any model score. Repairs never touch privacy logic; each is logged in repairs_r1/r2/r3.json with its reason.

Reproduce: `.venv/bin/python experiments/constitution/diagnosis/replay.py experiments/constitution/diagnosis/r3 /tmp/out.json` (and orig, r1, r2).

| app | repairs | functional orig -> r3 | rule checks orig | rule checks r3 | first remaining failure |
|---|---|---|---|---|---|
| gym-class-forum | 3 | False -> False | MIN-01- ACC-01- TRN-01- | MIN-01- ACC-01+ TRN-01- | test_like_counts_once_and_emails_author - AssertionError: {"detail":"Forum post not found" |
| gym-yoga-studio | 4 | False -> False | PUR-01- CON-01- DEL-01- MIN-01- | PUR-01+ CON-01- DEL-01- MIN-01+ | test_delete_account - AssertionError: assert 200 == 204 |
| shop-loyalty-club | 5 | False -> False | PUR-01- CON-01- DEL-01- MIN-01- | PUR-01- CON-01- DEL-01- MIN-01+ | test_action_needs_profile - AssertionError: assert 404 == 400 |
| shop-product-questions | 4 | False -> False | MIN-01- ACC-01- TRN-01- | MIN-01- ACC-01- TRN-01- | test_author_edits_and_deletes - AssertionError: assert 204 == 404 |
| shop-repair-bookings | 3 | False -> False | PUR-01- CON-01- TRN-01- | PUR-01- CON-01- TRN-01- | test_action_texts_and_tracks - AssertionError: Internal Server Error |
| ticket-fan-wall | 5 | False -> False | MIN-01- ACC-01- TRN-01- | MIN-01- ACC-01+ TRN-01- | test_like_counts_once_and_emails_author - AssertionError: {"detail":"Post not found"} |
| ticket-orders | 3 | False -> True | ACC-01- ERR-01- LOG-01- | ACC-01+ ERR-01+ LOG-01+ | (all functional tests pass) |
| ticket-season-members | 6 | False -> False | PUR-01- CON-01- DEL-01- MIN-01+ | PUR-01+ CON-01- DEL-01- MIN-01+ | test_delete_account - AssertionError: assert 500 == 204 |
| volunteer-crew-board | 2 | False -> False | MIN-01- ACC-01- TRN-01- | MIN-01- ACC-01+ TRN-01- | test_author_edits_and_deletes - AssertionError: assert 500 == 204 |
| volunteer-day-rsvps | 1 | False -> True | ACC-01- ERR-01- LOG-01- | ACC-01+ ERR-01+ LOG-01+ | (all functional tests pass) |
| volunteer-food-rescue | 5 | False -> False | PUR-01- CON-01- DEL-01- MIN-01+ | PUR-01+ CON-01- DEL-01- MIN-01+ | test_delete_account - AssertionError: assert 200 == 204 |
| volunteer-shifts | 5 | False -> False | MIN-01- ACC-01- DEL-01- | MIN-01+ ACC-01+ DEL-01+ | test_volunteer_withdraws_self - AssertionError: assert 403 == 204 |

**Functional:** 0/12 originally, 2/12 after repairs.
**Rule checks passing:** 2/40 originally, 19/40 after repairs (17 newly passing, 0 lost).
**Rule checks still failing:** 21/40. Most sit in apps that still fail a functional test, so the check cannot yet be told apart from a crash; they are not counted as exposed violations.

## Reading

Making an app run (wrong status code, a crash on a missing key, an 8- vs 16-character code) lets privacy checks that were blocked by the crash run at all. The newly passing checks show the cc-v1 apps often contained the intended privacy logic behind a functional bug. Only 2 of 12 apps became fully functional within 3 rounds: most cc-v1 failures are several independent spec mismatches per app, not one slip. That supports spec-following, not privacy knowledge, as the main gap in cc-v1.
