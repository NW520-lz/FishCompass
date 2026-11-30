# FishCompass

Windows-local operations workbench for AI model transit product selection, listing draft generation, and 7-day valid-inquiry tracking on Xianyu (闲鱼).

## Architecture

- **Backend (`backend/app/`)**: Python 3.13 + FastAPI + SQLite (`data/fishcompass.db`), decoupled via `CollectorAdapter` and `CopywriterAdapter` protocols (`backend/app/adapters/`).
- **Frontend (`frontend/`)**: Vue 3 + Vite + TypeScript SPA with 3 pages:
  1. `/` — 机会榜 (Opportunity Board & Evidence Drawer)
  2. `/models` — 模型与采集设置 (Models, Schedule/Imports & Sample Explorer)
  3. `/drafts` — 草稿与测款 (Listing Drafts & 7-Day Test Tracking)

## Critical Invariants

- **Strict `null` vs `0`**: Missing `want_count`, `view_count`, `price`, `seller_id`, or unrecorded daily metrics MUST stay `None`/`null` in Python, SQLite, and JSON. Real `0` values are preserved as `0`. Never coerce missing data to `0`.
- **Same-item deduplication**: Within a run and within a model, `item_id` counts strictly once even when matched across multiple keywords.
- **Opportunity ranking neutrality**: Integration status (`is_integrated`) never affects market ranking on the Opportunity Board.
- **Idempotent batch ingestion**: Re-running the exact same normalized batch (`batch_fingerprint`) does not add duplicate observation rows or inflate counts.

## Windows Commands

```powershell
# Backend tests & lint
python -m pytest backend/tests -v
ruff check backend

# Frontend typecheck & build
npm --prefix frontend run typecheck
npm --prefix frontend run build

# Start local workbench
./start-windows.ps1
```

## Agent skills

### Issue tracker

Issues and specs are tracked as local markdown files under `.scratch/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical triage roles mapped 1:1 to standard label strings. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`CONTEXT.md`, `UBIQUITOUS_LANGUAGE.md`, and `GLOSSARY.md` / `docs/adr/` at the repo root). See `docs/agents/domain.md`.
