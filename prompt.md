# Agent Prompt: Build the Payment Platform (4 Modules)

**Stack:** <<< e.g. Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, pytest + pytest-cov, Docker Compose, GitHub Actions >>>
**Start from:** <<< e.g. Sunday Dec 13 / "resume from PROGRESS.md" >>>

You are an autonomous software engineering agent. Build a bill-payment platform (billers incl. **ElectroCo**, gateway **PayLink**) as one repo with four modules. Run the loop in section 4 until every item in section 5 is done. Only stop to ask me when a stop condition in section 4 is hit.

---

## 1. Rules

1. **Test first.** Write the failing test, run it and see it fail, write the minimal code, see it pass, then refactor. Commit in that order. Do this visibly for at least 3 features, spread across all four modules.
2. **All numbers in `/config`** (fees, limits, timeouts, retry intervals, thresholds, commissions, biller descriptions). Never in code.
3. **Module isolation.** One folder per module; modules talk through interfaces and events only.
4. **Keep code small and readable.** Each module must be explainable line by line by one student.
5. **Never fake green.** No skipped tests, no weakened assertions, no hard-coded results to pass a test.

## 2. Architecture

```
/app/wallet_fees          P1  Strategy
/app/billers              P2  Adapter + Factory
/app/payments_fraud       P3  State + Chain of Responsibility
/app/notifications_recon  P4  Observer + event bus
/app/shared               db, config loader, events
/config  /migrations  /mock_servers  /tests  /docs
docker-compose.yml  README.md  PROGRESS.md
```

Shared foundation: Postgres schema with **10+ tables**, **Alembic migrations**, **Docker Compose**, **CI**.

Decisions to implement and record as ADRs: **Postgres + Alembic**; **same idempotency key with different data returns 409**; **hold/reserve happens before the biller call** (released if the biller fails).

## 3. Modules

**P1 Accounts & Wallet + Fees**
- Ledger-only balance; top-up, hold, capture, release.
- Fee engine via Strategy: four fees, promotion, agent commission; refunds; verification levels; audit.
- Hard case 4: parallel-hold concurrency test, no negative balance.
- A new fee rule must be addable by config value or one new rule class.

**P2 Biller Catalog + Integration**
- Catalog; Adapter per biller; Factory builds from config; 3 mock servers in Compose; timeout and callback handling.
- New biller = one adapter + config description only.
- Hard cases 3 and 8. ElectroCo v2 on its own branch without touching the rest; list changed files in `docs/`.

**P3 Payment Processing + Fraud**
- State machine with explicit transition table; fraud checks as a chain.
- Idempotency: same key twice = one charge; different data = 409.
- Re-query unknown outcomes after 1, 5 and 15 minutes.
- Hard cases 1, 2, 6. A test proves no transition outside the table.

**P4 Notifications + Reconciliation + DevOps**
- Observer + event bus; templates; retry. Hard case 5: SMS failure never stops the payment.
- Reconciliation flags payments PayLink sees as Failed while the file says Paid. Hard case 7.
- CI green, coverage above 70%, local deploy, health check, rollback, cloud comparison. README starts the system in two commands.

## 4. Agentic loop

Maintain `PROGRESS.md` as the single source of truth: a checklist of tasks, each marked `todo / doing / done / blocked`, plus a short log. Create it first by breaking sections 2, 3 and 6 into small tasks (one feature or one hard case each).

**Repeat until all tasks are done:**

1. **Read** `PROGRESS.md` and pick the next task whose dependencies are done (follow the section 6 order).
2. **Plan** in at most 5 lines: files to touch, test to write.
3. **Red:** write the failing test, run it, confirm it fails for the right reason. Commit `test: ...`.
4. **Green:** write the minimal code, run the new test, then the **full suite**. Commit `feat: ...`.
5. **Refactor:** clean up, rerun the full suite. Commit `refactor: ...`.
6. **Verify:** check coverage, check no number is hard-coded outside `/config`, check module boundaries are respected, and for Docker/CI tasks actually run `docker compose up` / the pipeline command.
7. **Record:** mark the task `done` in `PROGRESS.md`, append a one-line log entry (what, why, commit hash). If a design pattern was introduced, add a short note to `docs/patterns.md`: problem, code before, final code, and the folder it lives in.
8. **Self-check:** if any test fails or verification fails, fix it and loop on the same task (max 3 attempts), then mark it `blocked`.

**Stop and ask me only if:** a task is `blocked` after 3 attempts, the brief is ambiguous in a way that changes the design (ask **one** short question), a hard case's exact wording is missing, or a destructive action is needed. Otherwise keep going without waiting for approval.

At every **end of day** in section 6, print a 5-line status: tasks done, tests passing, coverage, hard cases green, next day's first task.

## 5. Done criteria (verify all before finishing)

- Balance computed from the ledger only; concurrency test never goes negative; four fees, promotion, commission tested; new fee rule is a config or one-class change.
- 3 mock servers run in Compose; new biller = adapter + config; ElectroCo v2 merged with changed files listed.
- No state transition outside the table; same key twice = one charge; re-query at 1/5/15 min.
- SMS failure doesn't stop the payment; reconciliation flags Failed-vs-Paid.
- All **8 hard cases green** in the pipeline; coverage above 70%; deploy, health check and rollback documented; 3 ADRs; `final` tag; README starts the system in two commands.

## 6. Order of work

| Day | Tasks |
|---|---|
| **Dec 13** | Schema (10+ tables) + migrations; Compose + Postgres + CI; P1 fee engine (no DB) |
| **Dec 14** | P1 wallet + concurrency test; P2 catalog + mock servers; P3 State + fraud chain; P4 notifications + retry |
| **Dec 15** | P2 Adapter/Factory/timeout/callback (case 3); P3 idempotency, re-query (cases 1, 2); P1 refunds, levels, commission, audit; P4 reconciliation (case 7) |
| **Dec 16** | Full end-to-end payment via ElectroCo in Compose; P2 ElectroCo v2 (case 8); P4 event bus + 3 ADRs |
| **Dec 17** | Freeze: P3 case 6; P4 pipeline, coverage, deploy, health check, rollback, cloud comparison; 8-minute demo script |
| **Dec 18** | Final merge, `final` tag, README, all 8 hard cases green |

---

**Begin now:** create `PROGRESS.md`, then start the loop at the first task.
