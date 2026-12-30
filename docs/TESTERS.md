# Observed tester sessions (roadmap 5.5)

Goal: two or three developers who have never used EffectOnce run the quickstart with their
screen shared while the moderator stays quiet. The roadmap proof is written findings and
one tester reaching a correct result unaided.

**Status:** protocol ready; **0 external sessions recorded** as of 2026-12-30. Roadmap 5.5
stays unchecked until sessions are logged in
[findings/5.5-observed-testers.md](findings/5.5-observed-testers.md).

## Who counts

- Peers, OSS Discord members or local developers who are not the author.
- They can use git and a terminal; no payment, refund or idempotency knowledge is needed.
- Ask two or three people, 20–30 minutes each.

## Before the session

1. Share the public repository URL. Do not zip your working folder: untracked local kit
   files must stay out. The tester can start exactly like the tutorial:
   ```powershell
   git clone https://github.com/KURO-1125/effectonce.git effectonce
   cd effectonce
   ```
   For an offline session, create a tracked-files-only bundle instead
   (`git bundle create dist\effectonce-main.bundle main`) and clone from the bundle.
   If the session runs on this laptop, use a fresh clone into a temporary directory.
   Record which start method was used and the commit (`git rev-parse --short HEAD`).
2. Ask for consent before taking notes: "May I keep anonymized notes about where you get
   stuck for the project's findings? I won't record video or names, and you can stop
   anytime."
3. Do not pre-explain the architecture, the report or the guard. The tester may think
   aloud if they want.

## Moderator rules

- Do not narrate or point at files. Let the tester drive.
- Say only: "Please follow `docs/TUTORIAL.md` from the top, as if you just found the repo.
  Tell me when you reach the first failing result and the passing result."
- If stuck for about 2 minutes, repeat the current goal. If stuck for 5 minutes, log the
  stumble, give the smallest hint that unblocks the next command, mark the session
  "hinted", and continue.
- Do not fix docs or code during the session. Log the exact command, error text and quote.
- Stop when the tester reaches a correct result or at 30 minutes.

## Primary task

Starting from the clean clone, follow [TUTORIAL.md](TUTORIAL.md) through section 4:

1. run R03 under `naive` and see exit code `1` with `FAILED CHECKS (effects_match)`;
2. run R03 under `guard` and see exit code `0` with `PASS`;
3. render/open both HTML reports and explain in their own words what went wrong in the
   naive report and why the guard did not duplicate.

Optional if time remains: run the test suite or `examples/provider_shape.py`. Do not make
optional steps a pass/fail condition.

Correct-result criteria:

- both expected exit codes observed;
- tester can point to the two writes / changed key in the naive report;
- tester can say the guard read back by key and committed one effect.

## What to record

For each session, log in
[findings/5.5-observed-testers.md](findings/5.5-observed-testers.md):

- anonymous ID (`T1`, `T2`, ...), date, rough background, OS/Python version, start method
  (public clone / bundle clone / local clone), total minutes;
- outcome: correct unaided, correct with hint, or not reached;
- every stumble: step, exact command/output or quote, severity (`blocker` cannot continue,
  `major` wrong result/needs hint, `minor` friction), hinted yes/no;
- privacy: no real names, secrets, private repos or private traces in notes; keep raw
  notes private and publish only anonymized findings.

## Copy-paste invitation

Send this to one developer at a time (email, DM or Discord); replace only the scheduling
line:

> Hi [name] — I built a small open-source Python tool called EffectOnce and I am looking
> for 20–30 minutes of feedback from developers who have never used it. It is a local
> fault harness that shows how a refund agent can pay twice after a lost response, and how
> a guard prevents the duplicate.
>
> Would you be willing to share your screen and try the quickstart from the public repo
> https://github.com/KURO-1125/effectonce while I stay quiet and take anonymized notes on
> where you get stuck? You only need git and a terminal; no payment or refund knowledge is
> needed. I will not record video or your name, and you can stop anytime. The main path is
> cloning the repo, creating a venv, and running two short commands from
> `docs/TUTORIAL.md` (about 10 minutes if installs go smoothly).
>
> Are you free [two specific time options]? If now is not a good time, no problem.

Do not send the repository as a zip and do not pre-explain the guard or the report. If
someone wants to try asynchronously, ask them to note the exact command and output where
they pause and send anonymized notes instead of a screen recording.

## Anonymized session note template

Keep raw notes private; copy only the anonymized version into
[findings/5.5-observed-testers.md](findings/5.5-observed-testers.md).

```text
Session: T[1]
Date: YYYY-MM-DD
Background: [peer / OSS community / local developer; no name]
OS / Python: [e.g. Windows 11 / Python 3.12.4]
Commit: [git rev-parse --short HEAD]
Start method: [public clone / bundle clone / local clone]
Consent for anonymized notes: yes
Minutes: [total]
Outcome: [correct unaided / correct with hint / not reached]
Correct-result criteria met:
- naive exit 1 observed: [yes/no]
- guard exit 0 observed: [yes/no]
- tester pointed to two writes / changed key: [yes/no + quote]
- tester explained read-back by key: [yes/no + quote]

Stumbles (one per line):
- Step: [tutorial section / command]
  Observed: [exact command, error text or quote]
  Severity: [blocker / major / minor]
  Hinted: [yes/no]
  Fix candidate: [none yet / idea]

Optional steps attempted: [tests / provider example / none]
Anything else: [short quote or none]
```

## After the sessions

List every stumble, fix the top three, and re-check one tester if a fix changes the
quickstart. Update the findings log with what changed and link the commit. Only then mark
5.5 `[x]` in `ROADMAP.md` and record the evidence.
