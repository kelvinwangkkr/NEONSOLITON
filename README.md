# NEONSOLITON

Sends a prompt and a package of SOLITON files to Gemini 4 Neon through Google's API, from Kelvin's computer, and saves the answer in `outputs\` (kept out of Git). Set up 5 Dec 2026 by Monsoon's desk at Kelvin's word.

| Item | What it is |
|---|---|
| `gemini_run.py` | The script. Standard Python only. `python gemini_run.py <job> --dry` lists what would be sent and sends nothing. |
| `RUN_1A.cmd`, `RUN_1B.cmd` | Double-click to run a job. |
| `prompts\shared_header.md` | Context and rules put at the top of every job. |
| `prompts\<job>.md` | The task for a job. |
| `packages\<job>_files.txt` | The files a job sends: one `role | path` per line, relative to the `Soliton Hedge Fund` folder; a `repo:` prefix means a file in this repository. |
| `outputs\` | For each run: the manifest of what was sent, the answer, and `<job>_latest.md`. |
| `logs\` | Token counts for each run. |

Rules:
- The API key lives in `%USERPROFILE%\gemini_key.txt` (one line), outside OneDrive and outside any shared folder. Never put it in this folder or in a chat.
- Only text files are sent. The package is capped at about 700,000 tokens.
- Gemini's answers are outside opinion. The desk checks them against the files before anything is acted on. Nothing here changes a rule, a skill or a position.
- To add a job: add `prompts\<job>.md` and `packages\<job>_files.txt`, then run `python gemini_run.py <job>`.

## Agent work (Antigravity or Claude Code)

Two jobs run as an agent with this repository as the place it writes, and `_gemini_pack_20261205` (a copy of SOLITON files) as read-only source material:

| Prompt | What it produces |
|---|---|
| `antigravity\PROMPT_REVIEW.md` | `review\A_review.md` (review and gaps), then after a go-ahead `review\B_design.md` (trading system, backtests, path to live) |
| `antigravity\PROMPT_STRATEGIES.md` | `strategies\reports\01_inventory.md`, then after a go-ahead the tests and `03_report.md` |

`AGENTS.md` holds the rules: read-only source, branches named `gemini/...`, nothing licensed in Git, `work\` for anything with vendor figures, Kelvin merges.
