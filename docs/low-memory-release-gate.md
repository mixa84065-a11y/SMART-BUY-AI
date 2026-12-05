# Low-memory catalog recovery — release gate

2026-12-05. Reviewed candidate `6c9af3c353094b476384bc48f01f431d0105d69d` on `feature/low-memory-feed-recovery` (PR #4, open, not merged).

## Confirmed pre-release evidence
- [Low-memory recovery CI](https://github.com/mixa84065-a11y/SMART-BUY-AI/actions/runs/47502410099): success; 5 bounded XML tests, 19 discovery tests, actual parser equivalence, disposable SQLite first-wave integration (1 test).
- [Affiliate diagnostics safety CI](https://github.com/mixa84065-a11y/SMART-BUY-AI/actions/runs/47502414714): success on the same head; full patched backend, isolated live-only homepage, synthetic multi-store recovery, Android debug build without release keys. Prior mock signature failure is no longer reproduced.

## Separate authorized release stage (not executed)
1. Recheck candidate SHA and both checks; inspect changes since this evidence. Verify existing service, approved feed configuration and recoverability without exposing URLs or credentials. Obtain explicit release approval; coordinate with existing catalog monitor to avoid overlapping imports.
2. Only in that release stage deploy approved candidate using existing infrastructure; verify health and baseline memory before any import. Do not retry the old OOM importer. Use one bounded import, not overlapping jobs.
3. Record per-source outcome for all 12 configured Pampadu feeds, distinct accepted product counts, rejected/duplicate counts and elapsed time. Synthetic success is not real feed success. Verify repeated-import idempotency in an isolated database, not by launching a second production import automatically.
4. Observe service memory throughout import; require peak below 512 MiB and no OOM/restarts. Verify live homepage and product links against actual imported inventory. Missing telemetry or failed sources means gate remains unconfirmed.
5. On failure stop further imports, retain data, record evidence and propose a separately authorized recovery. No automatic deletion or production rollback.

Current state: CI gate passed on reviewed SHA; release and real catalog gates pending. No production changes or costs authorized by this document.
