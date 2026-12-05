# NEONSOLITON: notes for Claude Code

This repository runs review and design jobs for SOLITON through the Gemini API (`gemini-4-neon`), from Kelvin's workstation. Read `AGENTS.md` (rules for every agent) and `README.md` first. Where this file and `AGENTS.md` differ, `AGENTS.md` governs.

## Rules
- **The API key.** It lives in `%USERPROFILE%\gemini_key.txt` or the environment variable `GEMINI_API_KEY`. Never print it, echo it, write it to a file in this repository, or put it in a commit, a log or a chat message. If the user pastes a key into the chat, tell them to revoke it and make a new one.
- **Nothing licensed goes into Git.** `outputs/` and `logs/` are ignored on purpose: answers can carry figures from data vendors, broker research or course material. Do not force-add them. Never name a course provider, its items or its IDs in any committed file.
- **Read-only on SOLITON.** The script reads from the Soliton Hedge Fund folder (OneDrive) and writes only inside this repository's `outputs/` and `logs/`. Do not edit anything under the Soliton Hedge Fund folder from here.
- **Gemini's answers are outside opinion.** They change no rule, skill, model or position. Check claims against the source files before repeating them as fact.
- **No trading.** Nothing here places, sizes or routes an order.

## Running a job
- Dry run (sends nothing, needs no key): `python gemini_run.py 1A --dry`. It writes a manifest of what would be sent to `outputs/`.
- Real run: `python gemini_run.py 1A`, then `python gemini_run.py 1B` (1B reads `outputs/1A_latest.md`).
- If the Soliton Hedge Fund folder is not at `%USERPROFILE%\OneDrive\Desktop\Soliton Hedge Fund`, set `SOLITON_ROOT`.
- The first real call is untested. If the API rejects the request, read the error, fix `gemini_run.py`, and say what changed.

## Adding a job
Add `prompts/<job>.md` and `packages/<job>_files.txt` (one `role | path` per line; `repo:` prefix for a file inside this repository). Keep a package under about 700,000 tokens.

## Git
Small, clear commits. Ask before pushing anything that changes what is sent to Gemini.
