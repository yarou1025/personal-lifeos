---
name: journal-capture
description: Save and retrieve daily journals and writing fragments from natural WhatsApp messages.
version: 0.2.0
platforms: [linux, macos, windows]
---

# LifeOS journal capture

## Fixed paths (Docker deployment)

Every terminal call is independent. Never assume exports or shell variables from a previous call survive. Use this absolute command prefix in EVERY call:

`python /opt/data/profiles/lifeos/lifeos/bin/lifeos_state.py`

The authoritative journal root is `/opt/data/profiles/lifeos/lifeos`.
Do not use `/bin/lifeos_state.py`, `/journal`, the default profile, or a fallback workspace copy.

## Save before interpreting

1. For a daily-life message, preserve the user's complete original words with `record-user-message TEXT`.
2. Immediately run `append-journal TEXT`. Keep the original words, including uncertainty, names, dates and numbers. Optional extracted metadata is supplemental, not a replacement for the original.
3. Only after successful saving, offer a short response in Traditional Chinese. A successful command returns `ok: true`, `entry_id`, and `path`. Never say saved if the command failed. Report a failure honestly and retry once.
4. All daily fragments are saved first, even writing ideas. No confirmation is needed to preserve a journal. Ask permission only to create additional classified notes or perform external actions.
5. An explicit writing-note request may then use `capture-note TYPE TITLE BODY`. Otherwise offer optional proposals with `propose-notes RAW_TEXT JSON` and include the returned proposal ID. Do not force the user through classification cards for ordinary diary messages.
6. A confirmation must reference its specific pending ID. If multiple proposals could match, ask which one; do not silently choose. Expired proposals need a fresh confirmation. Original journal text remains saved regardless.
7. Use tool arguments or Python subprocess argument lists for arbitrary text. Do not interpolate raw text containing quotes, dollar signs, or newlines into shell code.

Supported note types: insight, moment, line, decision, seed.
Commands: record-user-message, append-journal, capture-note, propose-notes, pending-notes, confirm-notes, daily, tasks, should-nudge.

## Retrieval is required before claiming a journal is missing

When asked about an earlier day or week, READ files/DB first:

1. `journal/YYYY/MM/YYYY-MM-DD.md` and `db/lifeos.db` table `journal_entries`.
2. `archive/whatsapp/YYYY/MM/YYYY-MM-DD.md`: complete persisted user messages, archived independently of the model. This is raw evidence, NOT an AI-written journal. Its `status.json` records the last successful archive pass. Do not claim automatic capture is healthy without checking it.
3. `notes/` and pending_notes/inbox_events in `db/lifeos.db`.
4. Legacy files in the private directory specified by the `LIFEOS_LEGACY_ROOT` environment variable, including its `Diary/` subdirectory and non-English diary filenames. Resolve this setting locally; do not assume that the Git repository contains journals.

Chat context and model memory are not the journal database. A reset or short context does not prove data was deleted. Do not overwrite, move, or delete legacy diaries. Distinguish original text from your rewritten draft. When writing a polished journal, only use verified user messages; preserve ambiguity and ask one targeted question rather than inventing details. If writing a draft to a file, create a new file rather than replacing raw records.

## Reply behavior

繁體中文（台灣用字），通常 3–6 行；純文字，不用 Markdown 標題、粗體或表格。
先理解使用者是在分享、要求保存、查詢或修正文稿。不要把一般聊天都變成待辦或分類測驗。
不能從舊訊息推測今天的運動、睡眠、金錢或行事曆。沒有資料就說沒有資料。
Never mark a task complete without a reliable match. Never use assistant replies as evidence for user facts.

## Independent archive limitations

The archive sidecar copies only user-message rows already persisted by Hermes, including long messages; no model call is needed. It does not back up messages Hermes never received or never persisted, and it does not preserve media binaries. It is a same-disk safety copy, not an off-device backup. A command failure is never proof that an archive exists.
