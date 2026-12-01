# Percollate Bid Workbench

A local web application that helps a renewable-energy developer's bid team decide **whether and at what tariff to bid** in an Indian reverse-auction tender (SECI, NTPC, NHPC). It reads the three things a bid team works from:
- the tender document (RfS);
- the developer's Excel financial model;
- the history of past auctions.

It turns them into one traceable recommendation: bid range, no bid, insufficient evidence, or blocked.

This repository is a take-home assessment for Percollate.

## Quick start

**1. Get access.** The repository is private. Accept the GitHub collaborator invite for https://github.com/aniketmohite/percollate.

**2. Install the prerequisites (once).**
- **macOS:** `brew install uv node` and `brew install --cask libreoffice`
- **Ubuntu/Debian:** install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`) and Node.js 20 or newer, then run `sudo apt-get install -y libreoffice-calc`
- **Windows:** not tested. Use WSL2 and follow the Ubuntu steps.

LibreOffice is needed for calculations. Without it the app still starts, but it can't compute results.

**3. Clone and set up.**

```bash
git clone https://github.com/aniketmohite/percollate.git
cd percollate
./setup.sh
```

If git asks for credentials, run `gh auth login` first, or use the SSH URL. `setup.sh` creates `.env`, installs the backend (Python 3.12) and frontend packages, and creates the local database.

**4. Configure AI (optional).** Nothing is required. To turn on the AI assistant, edit `.env`:

```
PERCOLLATE_LLM_PROVIDER=openai
PERCOLLATE_LLM_MODEL=gpt-5.4-mini
PERCOLLATE_LLM_API_KEY=<your key>
```

Without these, everything except the assistant works. All settings are listed under [Environment variables](#environment-variables).

**5. Start the app.** Use two terminals, both in the `percollate` folder:

```bash
# Terminal 1: API
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: web app
cd frontend && npm run dev
```

**6. Use it.** Open **http://localhost:5173**.
1. **Create an account.** Any email works; the password needs at least 10 characters.
2. **Create a project.** Click *New bid project*, type a name, then click *Create project and add files*.
3. **Upload the three files:** the *Tender PDF*, the *Financial model* (.xlsx) and the *Auction history* (.xlsx).
   - Wait for **All three files ready**. It takes 1–2 minutes; keep the tab open.
   - No files of your own? Use the sample set in [`backend/tests/fixtures/clean_pack/`](backend/tests/fixtures/clean_pack/).
4. **Answer the review questions.** Click *Review what Percollate understood* and answer the questions. The recommended answers are marked. Then click *Continue to the bid decision*.
5. **Get the recommendation.** Enter a capacity (MW) and a minimum equity IRR (%), then click *Calculate recommendation*. It takes 10–30 seconds. Expected results:

   | Files | Inputs | Result |
   |---|---|---|
   | Supplied assessment files | 200 MW, 14% | No bid |
   | Supplied assessment files | 200 MW, 12.5% | Bid range ₹2.49–₹2.54/kWh |
   | Sample pack | 100 MW, 12% | No bid (500 MW tender, 8 comparable auctions) |

6. **See the details.** *Source evidence and calculation details* opens the analyst views and the AI assistant.

The full walkthrough, with the exact answers to choose, is under [Reviewer walkthrough](#reviewer-walkthrough).

**7. Stop or reset.**
- To stop, press Ctrl+C in both terminals.
- To start from scratch, delete the `data/` folder, then run `cd backend && uv run alembic upgrade head`.

**Troubleshooting**
- **"Calculations unavailable":** LibreOffice wasn't found. Install it, or set `PERCOLLATE_SOFFICE_PATH` in `.env`.
- **Port already in use:** stop whatever is running on port 8000 or 5173.
- **Status check:** http://127.0.0.1:8000/api/readiness

---

**Contents**
- [Quick start](#quick-start)
- [Product overview](#product-overview)
- [Core capabilities](#core-capabilities)
- [Technology stack](#technology-stack)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Environment variables](#environment-variables)
- [AI configuration](#ai-configuration)
- [Reviewer walkthrough](#reviewer-walkthrough)
- [Expected results](#expected-results)
- [Architecture](#architecture)
- [Testing](#testing)
- [Limitations: where it breaks](#limitations-where-it-breaks)
- [What was left out](#what-was-left-out)
- [AI usage and cost](#ai-usage-and-cost)
- [How this becomes a product](#how-this-becomes-a-product)
- [Further documentation](#further-documentation)

---

## Product overview

**The business problem.** A bid team has days to read a tender of more than 100 pages, adapt a fragile multi-sheet financial model to it, and decide the lowest tariff it can accept, before a live e-reverse auction. The mistakes are expensive. A misread eligibility clause can disqualify the bid. A hardcoded cell in the model can overstate returns. A tariff chosen by gut feel can either lose the auction or win a project that never earns its cost of equity.

**Who uses it.** The bid manager, who is not a spreadsheet engineer, is short on time and answers to an investment committee. Analysts use the same workspace to check the model and the tender in detail.

**How it supports the decision.** Each project is one workspace:
- **Tender:** the requirements that matter (capacity limits, eligibility, guarantees, timelines, auction rules), each with a verbatim quotation verified on its page. Where the tender is silent or contradictory, the user records the decision, with name and time.
- **Financial model:** what the workbook is, which inputs drive which results, and what looks wrong. Scenarios and break-even searches run on real recalculations of a copy of the workbook.
- **Market:** the auction history, cleaned only with the user's approval, and the comparable auctions.
- **Bid decision:**
  - each candidate tariff is replayed against the comparable historical auctions under this tender's rules;
  - each is costed in the model;
  - the result is a recommended range with its evidence, assumptions and what would need to change.

**Why it is more than a document chatbot.**

| A document chatbot | This workbench |
|---|---|
| Paraphrases the tender | Extracts typed requirements with verified page quotations, conflicts and missing items |
| Estimates numbers in prose | Computes every financial number by recalculating the actual workbook with LibreOffice |
| Answers one question at a time | Builds a persistent knowledge base of the model (concepts, dependencies, health findings) and of the tender and market |
| Decides silently | Leaves interpretations and data corrections to the user, records them, and shows where each one is used |
| Gives a "probability of winning" | Reports what actually happened in comparable auctions ("allocation in 7 of 13") and says plainly that it is not a probability |

The AI assistant is optional and secondary. It calls the same typed tools as the screens and cannot change data, approve corrections or decide interpretations. Its arithmetic always comes from a tool, never from the model's text.

## Core capabilities

1. **Generic Excel ingestion.**
   - Reads workbooks without assuming a template: sheets (including hidden ones), formulas and saved values, workbook- and sheet-scoped named ranges, merged and multi-row headers, hardcoded values inside formula series, units and percentage conventions.
   - Builds a cell-level dependency graph.
   - Limits are checked by streaming before a workbook is loaded.
   - Macros and external links are never run or followed.
2. **Financial model understanding and agent actions.**
   - Identifies about 28 renewable-project concepts (tariff, capacity, CUF, capex, debt terms, IRRs, DSCR…) with evidence and confidence. Ambiguous ones are listed for confirmation instead of guessed.
   - Model health covers formula errors, broken series, incomplete ranges, unused inputs, circularity, external links, outdated notes and a methodology review.
   - Scenarios, sensitivity batches, adaptive goal seek (break-even), and grouped corrections with preview and approval. All run on LibreOffice recalculations.
   - An AI assistant with typed tools, budgets, a grounding check and a full trace.
3. **Tender context, market intelligence and bid simulation.**
   - Tender PDF analysis with printed and physical page numbers, tables, two-column pages and optional OCR for scanned pages.
   - 35 requirement concepts; deterministic compliance checks, in which "unknown" never counts as "passed".
   - Template-free auction-history ingestion with a data-quality report and user-approved normalisations.
   - Comparable selection, a deterministic auction engine with an execution trace, historical replay, a bid frontier including partial awards, a continuous break-even, levers and alternative capacities.
4. **User interface and decision support.**
   - A guided three-step journey for the bid manager: **Files → Review → Decision**.
     - *Files*: analysis starts on its own as soon as a file is uploaded, with no analysis buttons to press.
     - *Review*: only the questions that change the recommendation, each in plain language with its evidence and a recommended answer.
     - *Decision*: just two inputs, the capacity and the minimum equity IRR.
   - Analysts open the detailed views from any step (*Source evidence and calculation details*, *See all requirements with their quotations*, *Open the model details*). These have six sections: Overview, Documents, Tender, Financial model, Market and Bid decision, plus the AI assistant.
   - Figures are formatted by meaning and unit (14.21%, ₹2.6039/kWh, 1.31×, INR 8 lakh), and each is traceable to a page, a cell or a run.

**Multi-user isolation and local persistence.**
- Email-and-password accounts with HttpOnly session cookies, CSRF protection and sign-in throttling.
- Every project, file and run is scoped to its owner. Another user receives "not found" (verified in the browser and the API).
- Data lives locally in a SQLite database (three tables) and a private data directory (`0700`). Uploaded originals are stored unchanged and read-only; a replacement becomes a new version.

## Technology stack

| Layer | Technology | Why |
|---|---|---|
| Frontend | React 18, TypeScript, Vite 6, React Router 6 | Typed UI matching the backend contracts; small dependency set. Charts are hand-written SVG, so no charting library is needed |
| Backend | Python 3.12, FastAPI, Pydantic | Typed request and response contracts; Python has the best libraries for Excel, PDF and numeric work |
| Persistence | SQLite via SQLAlchemy, Alembic migrations | Zero-setup local database. Analysis artefacts are JSON files in the project's data directory |
| Calculation | LibreOffice (headless), one process per run, working on a copy | A real spreadsheet engine evaluates the workbook's own formulas. It was chosen over Python formula libraries after a measured comparison ([Phase 1](docs/phase-1/CALC_ENGINE_DECISION.md)) |
| Documents | openpyxl and streaming XML (Excel); pdfplumber/pdfminer and pypdfium2 (PDF); Tesseract (optional OCR) | Standard, well-understood parsers; OCR stays local |
| AI (optional) | Provider adapters for OpenAI, Anthropic, Gemini, DeepSeek, OpenRouter, Groq, OpenAI-compatible endpoints, Ollama and LM Studio | Configured by the deployment. One controlled agent with typed tools |
| Tooling | uv (Python), npm, pytest, Playwright | Locked, reproducible installs; real-engine tests |

## Prerequisites

**Tested environment:** macOS 26.6 on Apple Silicon (arm64) with Python 3.12.11 (uv 0.8.2), Node.js 22.16.0, LibreOffice 26.8.3.1 and Tesseract 5.5.5. Linux (Ubuntu 22.04+ / Debian 12+) should work with the same commands but **has not been verified**. Windows has not been tested; WSL2 is the likely route.

| Dependency | Version | Role | Required? |
|---|---|---|---|
| [uv](https://docs.astral.sh/uv/) | recent | Installs Python 3.12 and the locked backend packages | **Yes** |
| Node.js + npm | 20+ (tested 22.16) | Installs and serves the frontend | **Yes** |
| LibreOffice | 7.6+ (tested 26.8.3.1) | Recalculates workbooks for baselines, scenarios, goal seek and bid simulation | **Yes, for calculations.** Without it the app runs in a reported *degraded* mode: accounts, uploads and analysis work, and calculations show as unavailable |
| Tesseract | 5.x with `eng` and `osd` data (tested 5.5.5) | Reads scanned tender pages | **Optional.** Text-based PDFs, including the supplied tender, do not need it. Without it, scanned pages are listed as unreadable |

Install commands:
- **macOS:** `brew install uv node` · `brew install --cask libreoffice` · `brew install tesseract` (optional).
- **Debian/Ubuntu:** install uv with `curl -LsSf https://astral.sh/uv/install.sh | sh`, Node.js 20+ from your usual source, then `sudo apt-get install -y libreoffice-calc` and, optionally, `tesseract-ocr`.

Docker is not used or needed.

## Installation

```bash
git clone <repository-url> percollate
cd percollate
./setup.sh
```

`setup.sh` does four things:
1. creates `.env` from `.env.example` (mode `0600`);
2. installs the locked backend packages (`uv sync --frozen --python 3.12`);
3. runs the database migrations (`alembic upgrade head`);
4. installs the locked frontend packages (`npm ci`).

It is safe to re-run and warns if LibreOffice is missing. It is the verified procedure: a clean-copy installation was checked end to end in Phase 6B, using existing package caches.

The manual equivalent:

```bash
cp .env.example .env && chmod 600 .env
cd backend && uv sync --frozen --python 3.12 && uv run alembic upgrade head && cd ..
cd frontend && npm ci --no-audit --no-fund && cd ..
```

**Configure (optional).** Every setting in `.env` is optional for local use; see [Environment variables](#environment-variables). To enable the AI assistant, set the four `PERCOLLATE_LLM_*` variables (see [AI configuration](#ai-configuration)). Restart the backend after changing `.env`.

**Start** (two terminals, from the repository root):

```bash
# terminal 1 – API on http://127.0.0.1:8000
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2 – UI on http://localhost:5173 (proxies /api to the backend)
cd frontend && npm run dev
```

Open **http://localhost:5173** and choose **Create account**: any email, and a password of at least 10 characters. Accounts are local to this installation.

Status checks:
- `GET http://127.0.0.1:8000/api/readiness` reports the database, the calculation engine (proven by a startup self-check), OCR and AI separately. It never includes the AI key.
- The header of the UI shows whether the calculation engine is available.

**Stop.** Press `Ctrl+C` in both terminals. Calculation processes stop with the API.

**Local data.** Everything is stored in `./data/` (git-ignored; change it with `PERCOLLATE_DATA_DIR`):
- the SQLite database `app.sqlite`;
- uploads and analysis results under `users/<user>/projects/<project>/`;
- a generated session secret `secret.key`.

To start from scratch, stop the servers, delete `data/`, and run `cd backend && uv run alembic upgrade head`.

Only one backend may use a data directory at a time; a second one refuses to start.

## Environment variables

All configuration is read by the backend from `.env` in the repository root, which `setup.sh` creates from [`.env.example`](.env.example). **Nothing is required for local use**: with an empty `.env` the app runs with every deterministic feature, and with AI switched off. `.env` is git-ignored; never commit it.

| Variable | Default | Purpose |
|---|---|---|
| `PERCOLLATE_DATA_DIR` | `./data` | SQLite database, uploads, analysis results and the generated session secret |
| `PERCOLLATE_SECRET_KEY` | generated once into `data/secret.key` | Session signing secret. Set it explicitly for any shared deployment |
| `PERCOLLATE_COOKIE_SECURE` | `false` | Set to `true` when served over HTTPS |
| `PERCOLLATE_SESSION_TTL_MINUTES` | `720` | Session lifetime |
| `PERCOLLATE_ALLOWED_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON list of browser origins allowed to call the API. Add the URL if you serve the UI from another address |
| `PERCOLLATE_MAX_UPLOAD_MB` | `25` | Maximum upload size |
| `PERCOLLATE_CALC_WORKERS` | `2` | Calculations that run at the same time |
| `PERCOLLATE_RUN_TIMEOUT_SECONDS` | `120` | Time limit per calculation run |
| `PERCOLLATE_SOFFICE_PATH` | autodetected | LibreOffice binary, if it is not found automatically (macOS: `/Applications/LibreOffice.app/Contents/MacOS/soffice`) |
| `PERCOLLATE_LLM_PROVIDER` | `none` | AI provider: `openai`, `anthropic`, `gemini`, `deepseek`, `openrouter`, `groq`, `openai_compatible`, `ollama`, `lmstudio` or `none` |
| `PERCOLLATE_LLM_MODEL` | none | Model id; required when a provider is set |
| `PERCOLLATE_LLM_API_KEY` | none | The configured provider's key (not needed for Ollama or LM Studio) |
| `PERCOLLATE_LLM_BASE_URL` | none | Required for `openai_compatible`; optional for Ollama and LM Studio |
| `PERCOLLATE_AGENT_MAX_COST_USD` | `2.0` | Cost cap per assistant question, enforced when a price is configured |
| `PERCOLLATE_LLM_PRICE_INPUT_PER_MTOK`, `PERCOLLATE_LLM_PRICE_OUTPUT_PER_MTOK` | none | Prices in USD per million tokens, used for the cost shown with each answer |

`.env.example` documents the remaining tuning options: AI timeouts, token and tool-call budgets, model options and a pricing table.

The frontend has no `.env`. The Vite dev server proxies `/api` to `http://127.0.0.1:8000`; to use another backend address, start it with `PERCOLLATE_API_URL=http://127.0.0.1:<port> npm run dev`.

## AI configuration

The application is **provider-independent** and works **without any AI**. These features are fully deterministic and need no key:
- accounts, uploads and workbook analysis;
- concept identification, model health and recalculation;
- scenarios, goal seek and corrections;
- tender extraction, compliance and market analysis;
- bid simulation and the recommendation.

AI adds three things:
- the assistant;
- an optional second opinion on concept mapping, which can only add doubt, never confirm;
- an optional second pass over the tender, whose items are accepted only with a quotation the application finds on the page.

Without a configured provider, the assistant says it is unavailable; nothing is simulated.

The deployment chooses the provider, model and key, server-side in `.env`; users cannot. The same four variables apply to every provider:

```bash
PERCOLLATE_LLM_PROVIDER=openai     # openai | anthropic | gemini | deepseek | openrouter | groq | openai_compatible | ollama | lmstudio | none
PERCOLLATE_LLM_MODEL=gpt-5.4-mini  # a model id your provider offers (there is no default)
PERCOLLATE_LLM_API_KEY=<your key>  # not needed for ollama / lmstudio
PERCOLLATE_LLM_BASE_URL=           # required for openai_compatible; optional for ollama / lmstudio
```

Provider-specific names such as `OPENAI_API_KEY` are not read. [`.env.example`](.env.example) contains placeholders only. Check the configuration without printing the key:

```bash
cd backend && uv run python -m app.llm.check --no-probe   # configuration and model availability, no model calls
cd backend && uv run python -m app.llm.check              # adds capability probes (text, tool calling, structured output); costs a little
```

The assistant needs a model with native tool calling.

**Verification by provider**

| Provider | Live answer quality tested with real workflows | Real endpoint error handling | Contract tests |
|---|---|---|---|
| **OpenAI** (reference provider) | **Yes**: `gpt-5.4-mini` on financial, tender and bidding workflows, in the API and the browser | Yes | Yes |
| Anthropic, Gemini, DeepSeek, OpenRouter, Groq | No | Yes (invalid key) | Yes |
| OpenAI-compatible, Ollama, LM Studio | No | n/a | Yes |

"Supported" means the protocol is implemented and contract-tested; it does not mean every model gives good answers.

**What is sent to the provider:** the question, plus the evidence the tools return (labels, values, formulas, results and tender quotations), not whole files. Keys and account details are never placed in prompts, and keys never reach the database, logs, API responses or the browser.

## Reviewer walkthrough

You need the three supplied assessment files: `tender.pdf` (SECI 700 MW ISTS solar RfS, C&I-1), `bid_model.xlsx` and `auction_history.xlsx`. They are not in the repository. Keep them anywhere and upload them through the browser.

A second, self-contained file set is included for a quick check without the supplied files: [`backend/tests/fixtures/clean_pack/`](backend/tests/fixtures/clean_pack/) (`test_tender_clean.pdf`, `test_bid_model_clean.xlsx`, `test_auction_history_clean.xlsx`).

The app is a three-step journey per project: **Files → Review → Decision**. The step bar under the header shows where you are and how many questions still need you.

1. **Create an account.** Open http://localhost:5173 → *Create account*. Use any email and a password of at least 10 characters. The account menu (avatar, top right) shows who is signed in and has *Sign out*.
2. **Create a project.** *New bid project* → type a name → *Create project and add files*.
3. **Upload the files (step 1, Files).** Drop each file on its card: *Tender PDF* `tender.pdf`, *Financial model* `bid_model.xlsx`, *Auction history* `auction_history.xlsx`.
   - Analysis starts by itself; there are no analysis buttons. Progress is shown per file and takes 1–2 minutes in total.
   - **Keep the tab open while it runs.** Processing continues only while a project screen is open, and resumes when you come back.
   - When the panel says **All three files ready**, click *Review what Percollate understood*.
   - *Project settings* at the bottom of this page renames, starts over (deletes the files and analysis, keeps the name) or deletes the project.
4. **Answer the open questions (step 2, Review).** The page shows what was understood from each file: tender, financial model and market. Only questions that change the recommendation are asked. Each one shows what was found, the evidence, and a recommended answer.
   - *Is there a maximum tariff you are allowed to bid?* → **No ceiling: any tariff can be bid**.
   - *Are the tariffs for auction MOCK-2023-008 recorded in paise?* → **Yes: convert to rupees (divide by 100)**.
   - *N auction rules the tender leaves open* → **Use the recommended answers**. This covers, for example, whether exactly 50 MW is allowed, how the price band is rounded and the partial-award sizes.
   - Every quotation links to its page (*Show where this comes from*, *See all requirements with their quotations*).
   - When nothing is left open, click *Continue to the bid decision*.
5. **Get the recommendation (step 3, Decision).** There are two inputs, both with sliders:
   - *Proposed capacity*: enter `200` (MW);
   - *Minimum acceptable equity IRR*: enter `14` (%).

   Click *Calculate recommendation*. It takes 10–30 seconds: each tariff is recalculated in the real workbook and replayed against the comparable auctions. The result shows the outcome, an *In short* explanation, the key figures, *How your minimum return changes the answer* and *What you should know before acting*.
6. **Change the target.** Set the IRR to `12.5` and click *Update recommendation*. The outcome changes from *No bid* to a *Bid range*.
7. **Open the detailed views (optional, analyst level).** *Source evidence and calculation details* at the bottom of the result opens the detailed workspace. It has six sections: Overview, Documents, Tender, Financial model, Market and Bid decision.
   - *Financial model*: model health, assumptions and mappings, the spreadsheet inspector and *Scenarios & goal seek*. For a goal seek, use input `Inputs!C12` (tariff), output `Returns!C8` (equity IRR), target `0.14` and bounds `2` and `5`.
   - *Bid decision*: the bid frontier and the per-auction *Trace*, which replays one historical auction step by step.
   - *Tender* → *Eligibility and compliance*: enter `200` MW → *Check*.
8. **Ask the AI assistant** (needs AI configured; see [AI configuration](#ai-configuration)). In the detailed views click *Ask the assistant*, for example: *"Should we participate at our 12.5% target? Explain the recommendation with its evidence."* A typical question costs $0.002–0.015 with `gpt-5.4-mini`. Without AI configured, the assistant says it is unavailable and everything else works.

*Back* and *Done* in the sticky footer move between steps. *Done* returns to the project list.

## Expected results

**With the supplied files**, following the steps above (verified in the browser against the API):

| Item | Expected |
|---|---|
| Model as supplied (tariff ₹2.62/kWh) | Equity IRR **14.21%**, project IRR 11.34%, minimum DSCR 1.31×. The recalculation matches the file's saved values |
| Goal seek: tariff for a 14% equity IRR | **₹2.6039/kWh** |
| Compliance at 200 MW | 8 met, 0 failed, 5 cannot be checked from these files (e.g. the bidder's net worth) |
| Comparable auctions | 13 of 40 in the dataset; clearing tariffs ₹2.52–2.60/kWh |
| Decision at 200 MW and a **14%** target | **No bid.** The required tariff (₹2.6039) is above the competitive boundary (₹2.54, allocation in 7 of 13 comparables) |
| Decision at 200 MW and a **12.5%** target | **Bid range ₹2.49 – ₹2.54/kWh**. Required tariff ₹2.4884 |

**With the clean test pack** (`backend/tests/fixtures/clean_pack/`):

| Item | Expected |
|---|---|
| Tendered capacity | **500 MW**, cited to page 2 ("Procurement capacity 500 MW"), high confidence. It is kept separate from the model's own 100 MW |
| Other tender terms | Bid size 50–300 MW in 10 MW steps, PPA 25 years, minimum CUF 24%, commissioning 18 months after PPA signing, no tariff ceiling (stated on page 2) |
| Product | Solar, ISTS-connected (`solar_ists`) |
| Comparable auctions | **8** (TND-2024-01 to -05, TND-2025-01 to -03) |
| Decision at 100 MW (pre-filled) and a 12% target | **No bid.** Competitive boundary ₹2.57/kWh (allocation in 4 of 8), where the model earns 4.91% equity IRR |

The clean model has no target-return cell, so the IRR field starts empty; enter `12`.

The main assumptions behind these figures:
- The supplied auction history **declares itself synthetic** and contains no C&I auctions, so comparables are the closest available product.
- Historical final tariffs are held fixed; the replay is not a forecast.
- Ties at the margin count as lost (the conservative end).
- "Allocation in k of n" is a historical frequency, **not a probability of winning**.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI["React + TypeScript workspace<br/>(Vite dev server :5173)"]
  end
  subgraph Backend["FastAPI backend :8000 (one process per data directory)"]
    API["REST API<br/>auth · projects · sources · runs"]
    KB["Knowledge base<br/>workbook · tender · market"]
    WK["Background run workers<br/>bounded pools, child processes"]
    AG["AI agent<br/>typed tools, budgets, grounding check"]
  end
  subgraph Engines["Analysis and calculation"]
    WB["Workbook ingestion<br/>structure · graph · concepts · health"]
    LO["LibreOffice headless<br/>recalculates a copy"]
    TD["Tender analysis<br/>PDF · OCR · requirements · rules"]
    MK["Market analysis<br/>ingestion · quality · comparables"]
    AU["Auction engine + replay<br/>bid frontier"]
    RC["Recommendation engine"]
  end
  DB[("SQLite<br/>users · projects · runs")]
  FS[("Data directory<br/>originals (read-only) · artefacts")]
  LLM["LLM provider (optional)"]

  UI -- "/api, session cookie + CSRF header" --> API
  API --> DB
  API --> KB --> FS
  API --> WK
  WK --> WB --> LO
  WK --> TD
  WK --> MK
  WK --> AU --> LO
  AU --> RC
  API --> AG --> LLM
  AG -- "same tools as the UI" --> KB
  AG --> WK
```

**Components**
- **Frontend** (`frontend/src/`): one project workspace with a navigation rail, sections, and a side panel for the assistant. It only displays and requests: nothing is calculated in the browser, and every value comes from the API.
- **API** (`backend/app/api/`): typed contracts (`backend/app/contracts/`) and owner-scoped access on every route. Long work is started as a *run* that the UI polls.
- **Persistence** (`backend/app/db/`, `backend/migrations/`): SQLite with three tables (users, projects, runs), managed by Alembic. The per-project knowledge base is JSON on the project row. Large artefacts (workbook structure, dependency graph, findings, tender pages, market dataset) are files under the project's data directory, as are the immutable original uploads.
- **Workbook ingestion** (`backend/app/workbook/`): streaming XML reading with limits applied first; structure, named ranges and merged headers; the dependency graph and model-health scans.
- **Calculation engine** (`backend/app/calc/`): headless LibreOffice with a private profile per run and macros disabled. Inputs are written into a copy, so the original is never opened for writing. Batches (tariff sweeps, goal-seek grids) run in one engine process. Saved values are compared with recalculated ones before results are trusted.
- **Financial knowledge base** (`backend/app/semantic/`, `backend/app/workbook/kb.py`): concept discovery with evidence, unit normalisation, user confirmations, worksheet roles, outdated-note and methodology checks. It is stored per exact file version, so a replaced workbook makes earlier results outdated.
- **Controlled AI tools** (`backend/app/agent/`, `backend/app/llm/`): one agent loop over typed tools that read and calculate. Approval, interpretation and data decisions are not available to the AI. Uploaded text that reads like instructions is withheld from the model. Every answer carries its tool trace, token usage and cost.
- **Tender and market analysis** (`backend/app/tender/`, `backend/app/market/`): requirement extraction with page-verified quotations, rules for simulation, compliance checks, auction-data normalisation proposals and comparable selection.
- **Auction replay** (`backend/app/auction/`): a deterministic implementation of the tender's selection rules: eligible capacity, elimination of the highest bidder, price band, tie-break and partial awards. Each candidate tariff is inserted into each comparable historical auction and replayed, giving "allocation in k of n" with an execution trace.
- **Recommendation engine** (`backend/app/bid/`): combines the replay counts with LibreOffice-recalculated returns for each tariff (the frontier). The walk-away tariff is the lowest evaluated tariff meeting the targets; the competitive ceiling is the highest tariff meeting the competitiveness threshold. Their relationship decides the outcome.
- **Background workers** (`backend/app/workers/`): bounded pools (2 calculations and 2 AI questions at a time by default), time and memory limits per run, and crash recovery at start-up.
- **Multi-user isolation:** owner scoping in every query and file path, per-project locks for writes, and separate engine profiles and temporary folders per run. 8 concurrent users completed full workflows with no cross-user leakage and results identical to a serial run.

**Design decisions and trade-offs**
- **A real spreadsheet engine, not reimplemented formulas.** Correct results for unfamiliar workbooks matter more than speed. The cost is about 1 s per recalculation and a native dependency. The full log is in [docs/phase-0/DECISIONS.md](docs/phase-0/DECISIONS.md).
- **AI never does financial arithmetic or makes decisions.** Numbers come from tools; the AI explains them and can be wrong in prose, which the grounding check flags. The trade-off is less flexibility in exchange for answers that can be checked.
- **Unknown is never "passed", and ambiguity is never guessed.** Missing tender information and uncertain cell mappings become explicit decisions for the user. This means more clicks, but the user can trust what they see.
- **Historical frequency instead of a probability model.** With 13 synthetic comparables, a fitted probability would be false precision; counts with replay traces are honest and auditable.
- **SQLite and a single process.** This gives a zero-setup, reproducible local install, enforced by a data-directory lock. Scaling out would need a server database, an object store and a job queue.
- **Local development server for the UI.** It keeps setup simple for reviewers. It is not a hardened production web server.

## Testing

```bash
cd backend && uv run pytest                    # backend suite (hermetic: no real LLM calls; LibreOffice tests skip without it)
cd frontend && npm run build                   # TypeScript type-check and production build
cd frontend && npx playwright install chromium && npm run e2e   # browser tests against a real backend and LibreOffice on ports 8765/5174
# if those ports are busy: PERCOLLATE_E2E_API_PORT=8766 PERCOLLATE_E2E_WEB_PORT=5175 npx playwright test
```

The hermetic suites strip AI credentials, so they never call a real model and cost nothing. Supplied-file tests run only when the files are present in `assessment-files/` (git-ignored). Opt-in live-AI tests (`PERCOLLATE_LIVE_LLM=1`, `PERCOLLATE_E2E_LIVE=1`) spend money against the configured provider and are not part of the default run.

**Latest verified results**

| Check | Result | When |
|---|---|---|
| Backend suite | **445 passed, 8 skipped**, 0 failed, with the supplied files present. Skipped tests are opt-in live-AI tests; they did not run and are not counted as passed. Without the supplied files, their tests also skip. Includes `tests/test_clean_pack.py` (39 tests: extraction, citations, product normalisation, comparables and the API journey on the clean pack) | Final code |
| Browser suite (Playwright) | **28 passed, 5 skipped**, 0 failed. The 5 skipped are the opt-in live-AI browser tests. `e2e/journey.spec.ts` runs the Files → Review → Decision journey and checks 14% → No bid and 12.5% → Bid range against the API | Final code |
| Walkthrough with the supplied files | **63 of 63 checks passed**: every figure on screen equals the API, plain language only, no horizontal overflow at 1280–1920 px | Final code |
| Concurrency | **8 concurrent users** completed full workflows; outputs equal an independent oracle and a serial run; no isolation failures | Phase 6B |
| Installation | **Clean-copy native setup verified** with `setup.sh`, using the machine's existing uv and npm package caches | Phase 6B |

Details are in the [Phase 6B report](docs/phase-6/PHASE_6B_REPORT.md) and the [Phase 6C report](docs/phase-6/PHASE_6C_REPORT.md).

## Limitations: where it breaks

**Workbooks**
- Accepted formats are `.xlsx` and `.xlsm` (macros are ignored and never run). `.xls`/`.xlsb`, encrypted files, data tables, pivot refresh, VBA/UDFs and Power Query are detected and blocked.
- Functions outside the verified set are reported, not guaranteed.
- **External workbook links:** outputs that depend on another file are reported as not computable.
- **Iterative calculation:** circular models that rely on Excel iteration are labelled as such. Results can differ from Excel or fail to converge. One public model that depends on iteration could not be recalculated at all.
- **Fixed concept catalogue:** discovery covers about 28 concepts. Other inputs are listed but not interpreted, and terse or unit-only labels lower recall (the system abstains rather than guesses).

**Tenders**
- **OCR uncertainty:** scanned pages need Tesseract. Every OCR-derived value must be confirmed against the page image, and very low-resolution scans mostly stay unreadable.
- **Interpretations are required:** where the tender is silent or contradictory (e.g. rounding of the price-band bound), the simulation waits for the user's decision.
- Extraction covers 35 requirement concepts. It was tested on the supplied SECI tender, one other public SECI tender and generated variants, not on a broad corpus.

**Market and simulation**
- **Data quality and representativeness:** the result is only as good as the comparables. The supplied history **declares itself synthetic** and has no C&I auctions, so its counts describe that dataset, not the real market.
- **Replay is not a predictive probability model:** competitors' historical tariffs are held fixed and e-RA dynamics are not modelled. Policy settings (competitiveness threshold, minimum comparables) are user assumptions.
- Partial awards are evaluated by changing the model's capacity, so costs that do not scale with capacity inherit that limitation (Model health reports it).
- Contradictions inside an auction file are not yet flagged. For example, the clean test pack's "highest winning tariff" column disagrees with its own won and lost bids; the replay uses the individual bids.
- A recommendation takes 10–30 seconds, because every candidate tariff is a real LibreOffice recalculation.

**AI**
- **Provider coverage:** live answer quality was tested with OpenAI `gpt-5.4-mini` only. Other providers are contract-tested, not quality-tested.
- **Answers can contain unsupported suggestions:** the grounding check flags numbers that no tool produced, but it cannot prove an explanation or recommendation in prose is right. Answers are non-deterministic between runs.

**Operations**
- **Configurable limits:** upload size, workbook cells and formulas, PDF pages and decompression, auction rows, per-run memory and time, and concurrent workers are configurable (`PERCOLLATE_*`). Per-run memory is enforced by sampling the process tree, not by the operating system, so a very fast allocation can briefly overshoot.
- **Single backend process per data directory** (enforced by a lock). The design does not support multiple API workers.
- **Processing follows the open screen.** File analysis is started from the browser, so it runs only while a project screen is open. Closing the tab mid-upload pauses it until the project is opened again.
- **Frontend advisories:** two moderate React Router v6 advisories remain (GHSA-wrjc-x8rr-h8h6, GHSA-337j-9hxr-rhxg). They were assessed **not applicable** as configured: link targets are literals and there is no server rendering or data router. Fixing them requires React Router 7, which was deliberately not adopted ([Phase 6B §8](docs/phase-6/PHASE_6B_REPORT.md)).
- **Phone-width layouts are not verified.** Laptop and desktop widths (1280–1920 px) are.
- Local authentication only: no password reset, email verification or SSO.

## What was left out

The following are not built; they are possible future work, not current functionality:
- live e-RA bidding support or a real-time auction-day "war room";
- probabilistic competitor modelling;
- automatic retrieval of new tenders and auction results;
- collaboration features (shared projects, roles, comments, approval workflow);
- production deployment (HTTPS web server, server database, object storage, job queue, SSO);
- an Excel add-in;
- `.xls` support;
- a mobile layout.

## AI usage and cost

**During development.**
- AI coding agents (including Claude Code) and LLMs were used throughout: design, implementation, tests and documentation.
- Their subscription and usage costs were **not separately measured** and are not included below.
- Development was organised in documented phases (`docs/phase-0` to `docs/phase-6`) and went well beyond the assignment's suggested 4–6 hours.

**Application API expenditure (measured).** Every real call the application made to an LLM provider during testing was recorded in a spend ledger:
- **US$2.253 in total**, across 472 recorded entries, all OpenAI `gpt-5.4-mini`;
- an approved budget of $5.

**What it costs to run (measured with `gpt-5.4-mini`)**

| Action | Typical cost |
|---|---|
| One assistant question | $0.002–0.015 |
| Tender AI second pass | about $0.022 |
| Model-concept AI review | about $0.008 |
| Everything else | $0 (no AI) |

Each answer shows its tokens and estimated cost, and per-question budgets cap tokens, calls, time and cost.

## How this becomes a product

The workbench reduces tender review time, speeds up financial scenario work, catches spreadsheet errors before they reach a bid, and gives investment committees a consistent, auditable basis for every tariff decision. The one-page product vision (target customer, workflow, value, trust, differentiation, pricing hypotheses and roadmap) is in **[docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md)**.

## Further documentation

This README is enough to install, run and evaluate the application, and it describes the current version. The following are supporting material. The phase reports describe the application as it was at the end of each phase; the guided Files → Review → Decision journey came after them.
- [docs/REQUIREMENTS_TRACEABILITY.md](docs/REQUIREMENTS_TRACEABILITY.md): each assignment requirement mapped to the implementation, demo steps and evidence.
- [docs/FINAL_SUBMISSION_REPORT.md](docs/FINAL_SUBMISSION_REPORT.md): submission status, results and limitations.
- [docs/README.md](docs/README.md): an index of the design documents and phase reports, including architecture, the decision log, calculation-engine comparison, contracts and test evidence.

Repository layout:

```
backend/    FastAPI application (app/), Alembic migrations, pytest suite
frontend/   React + TypeScript workspace (src/), Playwright browser tests (e2e/)
docs/       product vision, traceability, design decisions, phase reports and test evidence
spikes/     early investigation code (calculation-engine comparison); not part of the application
setup.sh    one-time local setup
```
