# Limud — Autonomous Study Agent (BGU Moodle → RAG → Telegram)

> **🇮🇱 עברית:** סוכן לימודים אוטונומי — מסנכרן קורסים מ-Moodle של אוניברסיטת ב"ג (קריאה בלבד), מזריק אותם למנוע RAG self-hosted, בודק כל 24 שעות חומרים ועבודות חדשים, שולח התראות לטלגרם ומדריך "איך לגשת" לכל עבודה (מפה — לא פתרון), ולווה בפתרון בצ'אט עם LLM מקומי.

A local-first, self-hosted study agent for my studies at BGU (Ben-Gurion University). It keeps a private RAG knowledge base of all my course materials up to date from Moodle, watches for new materials and assignments every 24 hours, pushes alerts + a per-assignment "how to approach it" guide (PDF, never a solution) to Telegram, and then tutors me through the material in an interactive chat backed by a local LLM.

Everything runs on my own Mac — **no cloud, no data leaves the machine** (except Telegram notifications to my own phone).

## Highlights

- 🔒 **Read-only by design.** Moodle access is strictly via Web Services REST with a personal token; submission/quiz-attempt APIs are never called. Quizzes are tracked by metadata only — never opened.
- 🔄 **Idempotent incremental sync.** Content fingerprinting per module/file, state diffing against `moodle_state.json`, safe resume after interruption (already-downloaded files are skipped by size, RAG dedupes by `(course_id, document_id)`).
- 🧠 **Self-hosted hybrid RAG.** BM25 + BGE-M3 dense vectors + RRF fusion + BGE reranker, in Docker (PostgreSQL + FastAPI). The agent answers study questions strictly from retrieved passages, with citations.
- 🤖 **Local LLM agent.** Runs on a local model server (oMLX on Apple Silicon) through an OpenCode agent with hardened rules (`agent/limud.md`).
- 📬 **Dual-channel notifications.** macOS native alerts + Telegram bot (text, files — the assignment guide is delivered as a generated PDF).
- 📄 **Hebrew RTL PDF generation.** Markdown → RTL HTML → PDF via headless Chrome, zero Python dependencies (stdlib only).
- ⏰ **Daily automation.** Scheduled check at 08:30 Asia/Jerusalem: sync → diff → alerts → guide generation for new assignments.

## Architecture

```mermaid
flowchart LR
    M[BGU Moodle<br/>Web Services API] -->|read-only sync| S[moodle_sync.py<br/>diff + download]
    S --> F[(materials/<br/>course files)]
    S --> R[RAG service<br/>Docker :8100<br/>BM25 + BGE-M3 + RRF]
    DC[daily_check.sh<br/>08:30 daily] --> S
    DC --> N[macOS osascript alerts]
    DC --> T[Telegram bot<br/>alerts + files]
    R --> A[limud agent<br/>local LLM + OpenCode]
    A --> G[guide_pdf.py<br/>approach guide PDF]
    G --> T
    A -->|tutoring chat| U((Me))
```

## Repository layout

```
├── scripts/
│   ├── moodle_sync.py      # Sync engine: fetch → classify → diff → download → RAG ingest → state
│   ├── daily_check.sh      # Daily orchestrator: RAG health → sync → alerts → Telegram
│   ├── rag.sh              # RAG CLI client (health / query / ingest)
│   ├── guide_pdf.py        # Markdown → RTL Hebrew HTML → PDF (headless Chrome, stdlib only)
│   ├── telegram_send.py    # Telegram text + file sender (with retry)
│   └── telegram_setup.py   # Chat-ID discovery + .env save
├── agent/limud.md          # The agent definition (system prompt, hard safety rules)
├── docs/PROJECT_PROMPT.md  # Full project brief for any AI agent
├── courses.example.json    # Template for tracked courses
└── .env.example            # Template for secrets (never commit .env)
```

## The RAG service (external dependency)

The knowledge base is a separate Dockerized FastAPI service. This repo only contains its client. Expected contract:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Status + index stats (documents / chunks / courses) |
| `POST /query` | `{query, top_k, course_id?, category?}` → ranked passages |
| `POST /ingest` | JSON `{text, ...}` or multipart `{file, ...}` with `course_id`, `document_id`, `category` |

Stable document IDs produced by the sync: `moodle-cm<cmid>-s<sortorder>` (files), `moodle-cm<cmid>-text` (page content), `assign-<id>` (assignments), `quiz-cm<cmid>` (quiz metadata only). Categories: `lecture`, `practice`, `assignment`, `other` — assigned heuristically from Moodle section titles (e.g. `תרגול` → practice).

## Setup

**Prerequisites:** macOS, Docker Desktop, Google Chrome, Python 3.9+ (stdlib only — no pip packages), a Telegram bot, and a Moodle Web Services token.

```bash
# 1. Clone and configure secrets
cp .env.example .env        # fill in real values
chmod 600 .env

# 2. Configure tracked courses
cp courses.example.json courses.json

# 3. First sync (dry run first!)
python3 scripts/moodle_sync.py --dry-run
python3 scripts/moodle_sync.py

# 4. Discover your Telegram chat id
python3 scripts/telegram_setup.py

# 5. Daily check manually / or schedule it (cron, launchd, or agent automation)
./scripts/daily_check.sh
```

## Safety rules (hard, never overridden)

1. Moodle is **read-only** — no submissions, no quiz attempts, no state-changing API calls.
2. Quizzes: metadata only (name + dates). Never opened or rendered.
3. Secrets live only in `.env` (chmod 600) and are never printed to chat or logs.
4. Course materials are private and copyrighted — `materials/`, `assignments/`, `state/` and `logs/` are gitignored; this repo never contains them.
5. The automatic assignment guide explains **how to approach** an assignment (relevant topics, plan, deadline) — it never contains a solution. Solution help happens interactively, tutor-style, in chat.

## Screenshots

<p align="center">
  <img src="docs/screenshots/telegram-demo.gif" alt="Live demo: Telegram alert, mission sheet and approach guide on the phone" width="360">
</p>

<p align="center"><i>Daily alert on the phone — open the mission sheet, read the approach guide. No laptop required.</i></p>

<table>
  <tr>
    <td align="center" width="33%"><img src="docs/screenshots/telegram-alert.png" alt="Telegram deadline alert" width="100%"></td>
    <td align="center" width="33%"><img src="docs/screenshots/mission-sheet.png" alt="Assignment mission sheet PDF" width="100%"></td>
    <td align="center" width="33%"><img src="docs/screenshots/approach-guide.png" alt="Assignment approach guide PDF" width="100%"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Alert</b> — course, deadline, days left</sub></td>
    <td align="center"><sub><b>Mission sheet</b> — submission facts from Moodle metadata</sub></td>
    <td align="center"><sub><b>Approach guide</b> — plan &amp; cited course material, never a solution</sub></td>
  </tr>
</table>

## Tech stack

`Python 3 (stdlib: urllib, json, hashlib)` · `Bash` · `Docker / FastAPI / PostgreSQL` · `BGE-M3 embeddings + BM25 + RRF + reranker` · `oMLX (local LLM server, Apple Silicon)` · `OpenCode agent automation` · `Telegram Bot API` · `headless Chrome (PDF)`

---

**License:** MIT — see [LICENSE](LICENSE). Course content, tokens and personal data are not part of this repository.
