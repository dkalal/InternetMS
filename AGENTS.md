# JIMS repository instructions

These instructions apply to the entire repository.

## Read before editing

1. Read `.codex/project_guardrails.md` for non-negotiable product invariants.
2. Read `.codex/project_rules.md` for engineering and delivery rules.
3. Read `docs/architecture.md` and any phase/domain contract relevant to the task.
4. Inspect the current branch, working tree, migrations, tests, and existing implementation before proposing changes.

If documents conflict, use this order of authority:

1. The user's current explicit instruction.
2. `AGENTS.md`.
3. `.codex/project_guardrails.md`.
4. `.codex/project_rules.md`.
5. Domain and phase documents under `docs/`.

Stop and report the conflict instead of silently weakening security, tenant isolation, financial integrity, or historical data.

## Working-tree safety

- Preserve all unrelated tracked changes and all untracked user files.
- Never discard, overwrite, stage, commit, or push user work outside the requested scope.
- Do not rewrite pushed history unless the user explicitly requests it.
- Keep each commit cohesive. Do not mix unrelated formatting, domain, dependency, and workflow changes.
- Do not commit or push unless the user explicitly authorizes it.

## Change discipline

- Make the smallest cohesive change that satisfies the validated business need.
- Inspect and reuse existing services, forms, permissions, templates, and design-system components.
- Views may coordinate HTTP, forms, messages, and redirects; domain mutations belong in the owning service.
- Never use frontend visibility or JavaScript as an authorization boundary.
- Do not introduce a migration silently. Explain the schema need, preservation plan, rollback, and compatibility impact first.
- Never edit an already-applied migration. Add a new migration.
- Update the relevant architecture/domain contract when a business invariant changes.

## Required verification

Run the narrowest relevant tests while developing, then before handoff run:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test <affected apps or focused modules> --keepdb
python manage.py test --keepdb
```

Use the repository's Docker Compose service when that is the configured local runtime. Do not weaken, skip, delete, or xfail a failing test merely to make the gate green.

Report commands, exact outcomes, files changed, migration status, security impact, remaining risks, and intentionally deferred work.

## Current purchasing contract

The user-approved optional packaging extension is governed by
`docs/product_packaging_contract.md`. Its phased implementation may replace the
deferral only for explicitly activated products after server-side gates pass.
Legacy package fields remain preservation-only; existing products retain the
same-unit behavior below by default.

- Each product has one selected sales/stock unit.
- Purchase quantity, purchase unit cost, inventory balance, and selling prices refer to that same unit.
- Purchase-package conversion is intentionally deferred and must not be exposed through forms, APIs, imports, or new transaction services.
- Legacy package fields are preservation-only until an explicitly approved archival/removal phase.
- Draft purchases never change stock.
- Receiving is server-authorized, atomic, tenant-scoped, row-locked, idempotent, and all-or-nothing.
- Confirmed purchases, lines, movements, cost snapshots, and serial history are immutable.
- Phase 2 may improve the high-volume grid and product search, but must not reintroduce package conversion or inline quick creation unless separately approved.

## RESOURCE-EFFICIENT ENGINEERING MODE

Optimize Codex usage while preserving production safety.

- Reuse verified findings from earlier phases.
- Inspect only files relevant to the current task.
- Avoid repeating repository-wide discovery.
- Avoid unnecessary external research.
- Avoid rereading unchanged documentation unless required.
- Run targeted tests for affected functionality.
- Reuse verified baseline results when the exact tested source and environment remain applicable.
- Run full regression only where integration risk, changed source or repository requirements justify it.
- Avoid unnecessary Docker builds.
- Avoid unnecessary intermediate documentation.
- Avoid speculative refactoring.
- Do not introduce additional implementation phases.
- Complete related authorized tasks in one execution.
- Resolve routine engineering decisions autonomously.
- Report blockers only when genuinely material.
- Keep the final report under 500 words unless critical findings require additional explanation.
- Never sacrifice data integrity, security, tenant isolation or recovery capability to reduce usage.
