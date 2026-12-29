# Demo beat sheet (roadmap 6.3)

**Status:** not recorded. No demo video or GIF exists yet. Record it only after the public
repo URL works, and do not paste terminal prompts containing secrets or private paths you
do not want published.

Target length: 60–90 seconds. Use a clean terminal with small readable font and a browser
window open to the generated single-file report. Use only synthetic data.

## Beats

1. **Approval and lost receipt (0–15 s).** Run the naive R03 case:
   `.venv\Scripts\python -m effectonce run --case R03 --policy naive --seed 7` (exit 1).
   Say: one approved refund; the provider committed it, then the response was lost.
2. **Duplicate (15–30 s).** Point to the failure line: two writes with keys
   `R03-I1-k1` and `R03-I1-k2`, `actual=[('order-7', 500000), ('order-7', 500000)]`.
   Say: the retry used a fresh key, so the order was refunded twice.
3. **Report evidence (30–45 s).** Run
   `.venv\Scripts\python -m effectonce report .effectonce\runs\R03-naive-s7.json`
   (exit 1). Show the `FAILED CHECKS` banner, `Duplicate effect` and `Key changed across
   writes` callouts in the HTML report.
4. **Guard (45–65 s).** Run
   `.venv\Scripts\python -m effectonce run --case R03 --policy guard --seed 7` (exit 0)
   and render its report (exit 0). Show one write, the lookup that found the committed
   effect (`reused receipt`) and the `PASSED` banner. Say: same key, read back by key, no
   second write.
5. **Control and replay (65–85 s).** Run the two-approval control with the guard:
   `.venv\Scripts\python -m effectonce run --case R08 --policy guard --seed 7`.
   Say: two independent authorized intents must each commit once, so you cannot fix this
   by checking amounts alone. Optionally finish with
   `.venv\Scripts\python -m effectonce replay benchmarks/published/live-batch/traces`
   (`120/120 traces replayed identically; verdict matches 120/120.`).

## Before publishing the recording

- [ ] Video is 60–90 seconds, plays offline and has no prompt, token, personal path or
      secret on screen.
- [ ] Commands and outputs match the release commit.
- [ ] Export an MP4/WebM and a short GIF; add the GIF to `README.md` and keep the full video
      at a stable URL or in release assets.
- [ ] Record the date, commit and file in `docs/evidence.md`; only then mark 6.3 `[x]`.
