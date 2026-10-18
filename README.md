# LifeOS WhatsApp

A maintained personal LifeOS deployment: Hermes + local Ollama models, WhatsApp journal capture, deterministic journal tools, and an independent raw-message archive.

**Code and generic settings belong in Git. Personal settings, credentials, sessions, and journals do not.** The original installation uses this project for its running Docker deployment; cloning the public repository does not expose or connect to that account.

## Structure

| Path | Purpose | Public? |
| --- | --- | --- |
| `docker-compose.yml` | Ollama, Hermes gateway, network-disabled archive worker | Yes |
| `archive_whatsapp.py` | Copy persisted user messages to a separate SQLite ledger and atomic Markdown exports | Yes |
| `lifeos_state.py` | Journal originals, daily state, pending notes, notes/FTS | Yes |
| `profile/` | Generic instructions, capture skill, config and schedule templates | Yes |
| `models/` | Model definitions, no weights | Yes |
| `manage.py` | Capture private configuration, back up, and explicitly apply reviewed settings | Yes |
| `.env` | Local Docker paths, chat identifier, existing project/volume names | **No: ignored** |
| `local/` | Actual gateway/profile config, personal SOUL, scheduler snapshots | **No: ignored** |
| External Hermes home | Live credentials, sessions, journals, databases, scheduler state | **No: outside repo** |

## Current deployment / operations

See [OPERATIONS.md](docs/OPERATIONS.md) for the migrated setup, configuration workflow, backups, rollback, and security limits. The deployment retains the existing private Hermes home and Ollama volume. Do not start the old Compose stack separately or delete its volume.

```powershell
# From this repository, after private .env has been configured:
docker compose ps
docker compose logs --tail 30 lifeos-archive
docker compose restart hermes
```

Do not post unredacted logs or resolved `docker compose config` output publicly.

## Model

Both the default gateway and the WhatsApp LifeOS profile use `qwen3.5-27b-lifeos`, built from `models/Modelfile.lifeos`. Compose mounts this file at `/Modelfile` in Ollama. After editing it, rebuild explicitly:

```powershell
docker compose exec ollama ollama create qwen3.5-27b-lifeos -f /Modelfile
docker compose restart hermes
```

The old general-purpose model tag may remain in the private Ollama volume for rollback; deleting its former Modelfile from this repository does not remove model weights.

## How journals are saved

```text
WhatsApp -> Hermes private history -> independent raw archive
                  |
                  +-> LifeOS capture skill -> journal originals -> optional approved notes
```

The archive only protects messages Hermes has already persisted; it does not capture missing inbound messages or media binaries. Same-disk archives are not off-device backups. Read [architecture and limits](docs/ARCHITECTURE.md).

## Tests and isolated demo

Python 3.10+, SQLite FTS5, and timezone data (Windows may need `python -m pip install tzdata`):

```sh
python -m unittest -v test_archive test_state test_manage
```

Tests use synthetic temporary databases and do not open live history. For a local journal demo, always use a fresh private output directory:

```powershell
$env:LIFEOS_ROOT = Join-Path $env:TEMP ("lifeos-demo-" + [guid]::NewGuid())
python ./lifeos_state.py init
python ./lifeos_state.py append-journal "Fictional example: I completed a small task today."
```

The flat CLI layout requires explicit `LIFEOS_ROOT`. The Docker mount preserves the installed profile CLI path, so existing skills and jobs keep working.

## New installations

This is a deployment project, not a fully automated WhatsApp onboarding tool. You need Docker Desktop/WSL2, a supported NVIDIA GPU for the supplied Compose file, Hermes initialized and paired privately, appropriate model tags, and an existing Ollama volume. Copy `.env.example` to `.env` and fill private values; copy/adapt generic profile templates locally. Do not use the original owner's credentials or upload your live Hermes home. See operations before applying anything.

The proposed `profile/lifeos-proposal.yaml` documents earlier design intentions; it does not itself implement Google permissions, batching, backup scheduling, or an approval executor.

## Privacy

The `.gitignore` permits only reviewed project files. It is not encryption and does not remove tracked data or history. Review staged changes and use a secret scanner before each public push. See [privacy checklist](docs/PRIVACY.md) and the [initial cleanup review](docs/CLEANUP_REVIEW.md).

No new license is asserted for the extracted code. No actual journal or financial records are included; `examples/journal.md` is fictional.
