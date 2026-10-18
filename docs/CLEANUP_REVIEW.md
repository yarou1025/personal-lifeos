# Initial workspace cleanup review

This document records the initial extraction review before the live migration. For the current deployment and changes made afterward, see [OPERATIONS.md](OPERATIONS.md). Statements below about no changes/publishing describe that initial stage, not the current deployment.

## Structural inventory

The reviewed private setup spans three locations, not one repository:

| Location | Observed role | Recommended treatment |
| --- | --- | --- |
| Agent repository | Docker Compose, model/config templates, operations README, archive implementation and tests | Keep as deployment source; preserve existing uncommitted work; sanitize identifiers before publishing |
| Accessible workspace | Mixed legacy data, design documents, troubleshooting scripts, credentials | Keep private; do not initialize and upload wholesale |
| Private Hermes home / LifeOS profile | Live config, skills, sessions, SQLite databases, journal/notes, archive, Google cache | Runtime data; never put in a public repository |

Accessible-workspace categories:

- Root OAuth/token JSON and dashboard-login text: secrets; exclude entirely.
- Access notes: mount/path instructions; rewrite generically rather than publish personal paths.
- Coding plan and personal LifeOS specification: mixed design and personal context; manual review required, not copied.
- Optimization pack: model defaults, proposed YAML settings, architecture spec, capture skill, and helper scripts. Treat as legacy/reference material, not necessarily deployed functionality.
- Optimization helper tools: state/journal CLI, morning/nudge scripts, outbound formatting sanitizer, schema/message inspection, routing/session reset utilities, assistant-message deletion, and a dependency installer. Destructive/session-changing tools are not part of this reference.
- Legacy content: diaries, monthly diary, example diary, progress/skills trackers, writing plan, and finance CSVs plus an analysis script. Keep all private, including nominal examples derived from real life.
- Root WhatsApp tools: pairing, permission repair, and connectivity checks. Pairing can print/write phone numbers and pairing codes and supports clearing session state. Do not run as a cleanup step.

## Findings

1. The accessible workspace was not a Git repository when inspected.
2. The deployment repository already had modified tracked files and an untracked LifeOS directory; no originals were changed for this extraction.
3. A personal WhatsApp identifier is hardcoded in deployment Compose and an operations command. Moving a value to `.env` is appropriate for a future deployment change, but does not remove it from existing Git history.
4. The deployment mounts the entire GitHub folder and the Docker socket into the gateway. This is broad host access, not strong isolation. Future hardening should use explicit project mounts and omit the socket unless essential.
5. Published host ports are not restricted to loopback in the reviewed Compose file. Review LAN exposure, dashboard authentication, and firewall rules before reuse.
6. The archived optimization skill and active capture-first skill differ. Avoid maintaining two competing installation sources.
7. Runtime configuration and code exist outside the deployment repository. Version reviewed code/templates, not copies of the whole live profile.

## Non-destructive cleanup order

1. Make an encrypted backup of legacy files and live profile; use consistent SQLite backups.
2. Establish which workspace paths are referenced by live skills, jobs, and scripts before moving anything.
3. Keep this separate reference folder as the publication candidate. Import only explicitly reviewed reusable files.
4. Review the pending deployment changes separately; parameterize chat identifiers and document external private runtime paths.
5. After path/dependency review and approval, move credentials to an appropriate private credential store and group private legacy data outside publication trees. Do not blindly rename folders used by the container or scheduler.
6. Consolidate duplicate tooling only after testing the replacement. Archive rather than delete old journals.
7. Review publication content and licensing; decide GitHub owner/name/visibility; then initialize a fresh repository with an explicit file list.

## Reference-copy validation

- The extracted archive implementation is unchanged.
- The extracted state helper now explicitly closes SQLite connections in the archive lookup and CLI wrappers for Windows portability; the live helper was not modified.
- Tests now default to the adjacent reference state helper and explicitly close synthetic SQLite fixtures.
- All seven tests pass on Python 3.13 on Windows, including a run with ResourceWarnings treated as errors.
- A targeted text scan found no matches for the known source username/name/chat identifier, numeric WhatsApp IDs, email addresses, or private-key headers in the reference files. This is not a full secret scan or anonymity certification.
- The three deployment containers were running when inspected. No live message delivery test or full archive-health assessment was performed.

No private files were moved, deleted, or masked in place. No credentials were opened for this review. Structural inspection is not an exhaustive semantic audit of every legacy document or script.
