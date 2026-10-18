# Architecture and integration boundaries

## Observed data flow

```text
WhatsApp self-chat
    |
    v
Hermes gateway --------------------------> private Hermes state.db
    |                                             |
    | model + LifeOS skill                        | read-only SQLite query
    v                                             v
record-user-message                        independent archive worker
    |                                             |
    v                                             v
inbox_events / daily_state                 archive/whatsapp/archive.db
    |                                             |
append-journal                                    v
    |                                      YYYY/MM/YYYY-MM-DD.md
    v                                      status.json
journal_entries (commit original first)
    |
    v
journal/YYYY/MM/YYYY-MM-DD.md
    |
optional note proposals -> user approval -> notes + memories/FTS
```

The active deployment uses Docker services for Ollama, the Hermes gateway, and a network-disabled archive sidecar. A LifeOS profile holds instructions, skills, and private runtime data. The older workspace contains legacy diaries and an optimization pack; it is not the authoritative location for every current journal.

## Three different records

1. **Hermes history:** source conversation records, including assistant replies.
2. **Raw archive:** complete persisted user text for one configured WhatsApp chat, filtered to the `lifeos` profile or a NULL legacy profile. Includes ordinary conversational requests, not only diary entries.
3. **Journal/notes:** explicit tool-generated records; note classification is optional and model-driven.

A chat-memory summary is not proof of durable storage. Before saying a journal is missing, search each storage layer, including legacy files.

## Required Hermes source schema

The archiver expects these columns:

- `sessions`: `id`, `source`, `chat_id`, `profile_name`
- `messages`: `id`, `session_id`, `role`, `timestamp`, `content`, `platform_message_id`

Timestamps must be Unix seconds. Source IDs identify messages within one database lineage. A different Hermes schema needs an adapter; a replaced/unrelated source database needs a fresh archive destination to avoid collisions.

## Capture-first integration contract

For daily-life input, the skill should:

1. Record the original user message.
2. Immediately append the complete original to the journal, before classification or confirmation.
3. Check the tool result before claiming success.
4. Offer optional writing-note proposals, with their returned proposal IDs.
5. Require explicit approval before committing proposed writing notes.

Do not interpolate untrusted user text directly into shell commands. Use argument arrays, a structured tool interface, or a safely implemented stdin adapter. The CLI examples are demonstrations, not an instruction to build shell strings from chat text.

The original optimization-pack skill does not enforce exactly the same capture-first sequence as the active skill. It is intentionally not copied as an installation-ready instruction.

## Reliability and limitations

- Archive message-ID deduplication preserves two identical messages sent separately.
- Archive SQLite commits precede atomic Markdown export; dirty days retry after export failure.
- Journal originals commit before file append, but failed journal exports have no equivalent automatic dirty-day recovery in this helper.
- Journal CLI retries use new UUIDs and can duplicate entries. Note approval/file writes are not an all-or-nothing transaction across the database and filesystem.
- Expiry is checked by `confirm_notes`, but this is not a hardened multi-user approval gateway. The `journal_only` CLI branch does not perform the same expiry/status checks; `--force` can bypass unrecognized confirmation text. Do not expose this CLI as an authorization boundary.
- Pending-action tables are schema scaffolding, not an implemented Google approval executor. Proposed YAML permissions do not enforce credential isolation.
- Morning/nudge state is not a verified WhatsApp delivery receipt.
- The archive does not recover messages Hermes never received/persisted or media binaries. It does not propagate source deletions.
- Same-disk copies are not independent backups. Use encrypted off-device backups and SQLite backup APIs, or stop writers before database copies.
- The source query loads all matching history per pass. Large histories may require incremental scanning and a separate reconciliation strategy.
- Europe/Paris is fixed in the current helpers. Changing timezone requires reviewing existing day assignments and exports.
