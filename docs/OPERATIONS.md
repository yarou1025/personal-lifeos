# Live deployment and private settings

## What moved

This repository is the source for Docker Compose, archive/state code, model defaults, journal skill, generic configuration, and documented schedules. The gateway reads the journal helper directly from this repository via a read-only bind mount at its original installed path. The archive mounts this repository as `/app`.

The existing Docker project name and model volume are supplied through ignored `.env`; they need not match this repository's directory name. Reusing them preserves service identity and model weights.

## What intentionally did NOT move into Git

- Journals, raw archive, SQLite databases, notes, cache, sessions, authentication, and actual scheduler runtime state remain in the existing private Hermes home.
- OAuth/WhatsApp/dashboard credentials and private `.env` files remain there. The migration does not duplicate them into this repository.
- Legacy diaries remain in the private workspace. `LIFEOS_LEGACY_ROOT` identifies their container path.
- Actual configuration is captured in ignored `local/gateway.yaml`, `local/profile.yaml`, `local/SOUL.md`, and `local/lifeos.yaml`. These are your local source copies for config changes, not files to publish.
- `local/profile-jobs.snapshot.json` and `local/global-jobs.snapshot.json` preserve private job settings at capture time. They are **snapshots**, not the live scheduler database. Never restore one over active scheduler state without explicit review.

Do not keep the only copy of ignored settings on this disk: use encrypted backups. `.gitignore` is not access control.

## Daily commands

Run these from this repository, not the old deployment directory:

```powershell
docker compose up -d
docker compose ps
docker compose logs --tail 30 lifeos-archive
docker compose restart hermes
python -m unittest -v test_archive test_state test_manage
```

Do not run `docker compose down -v`, delete the external model volume, re-pair WhatsApp, or reset conversations as migration steps.

## Change settings deliberately

1. Edit ignored `local/` overrides for personal settings; edit tracked templates/skill for reusable changes.
2. Stop the gateway: `docker compose stop hermes`.
3. Run `python manage.py apply`. It refuses a running gateway, takes a private backup first, copies the four reviewed local config files and tracked capture skill, and leaves credentials/jobs untouched.
4. Start the gateway: `docker compose up -d --no-deps hermes`.
5. Check container status and WhatsApp connectivity. SOUL/skill/config changes need fresh gateway context; do not reset history to recover data.

Code edits are visible through the bind mount. Restart `lifeos-archive` after archive-code edits and restart the gateway after state-helper changes. Run tests first; a public Git push itself does not trigger deployment.

`python manage.py capture` captures the current four configs and scheduler snapshots only for initial setup. It refuses to overwrite existing local configs. When editing settings directly through Hermes, reconcile those changes back to `local/` before the next apply, or old local copies could overwrite them.

`python manage.py backup` writes backups under the private Hermes home's `backups/`, with SQLite backup APIs for live databases. It is a configuration/profile backup, NOT a full credential or legacy-workspace backup. It excludes credential files; back up those separately to an encrypted destination. Backups may contain sensitive journals and config values: never commit or publish them.

## Scheduling

The three enabled profile jobs and their original expressions are retained. Global legacy duplicates remain disabled. `profile/schedules.example.yaml` is a readable specification, not a scheduler import file. Manage actual jobs through Hermes' scheduler and keep personal delivery identifiers outside Git. After changes, review next-run times and refresh the ignored snapshots manually while the scheduler is stopped.

The profile timezone is Europe/Paris, but existing expressions originated as UTC schedules. Do not silently reinterpret them during migration; verify scheduler timezone/next-run behavior, particularly across DST. Nudge/morning flags indicate preparation, not delivery receipts.

## Health checks

In PowerShell:

```powershell
Get-Content "$env:USERPROFILE\.hermes\profiles\lifeos\lifeos\archive\whatsapp\status.json"
```

Check that `last_success_at` advances, not merely that the container is running. Tests must use temporary data; never insert synthetic diary messages into the real archive. Verify actual inbound/outbound WhatsApp delivery with a user-approved message after deployment.

## Rollback

The original deployment repository is retained. To roll back service mounts, stop the gateway and archive from this repository, then run the original deployment Compose for those services with the same project name. Do not run two archive writers or gateways against the same data.

The migration backup contains pre-change profile settings/skill/code and SQLite snapshots. Restore only the needed config/skill files while the gateway is stopped. The bind-mounted helper shadows the old on-disk helper; returning to old Compose exposes the original again. Do not restore databases just to roll back code: that can discard new messages. The old Compose retains its former port bindings, including possible LAN exposure.

## Security limitations retained for compatibility

- The gateway still mounts the private workspace, the broader projects directory, and the Docker socket. This is powerful host access, not isolation. Remove/narrow these only after checking other personal workflows; this migration does not claim to sandbox them.
- This migration binds published host ports to loopback by default. Containers still listen internally as required. Review local firewall and Docker networking; changing `BIND_ADDRESS` to `0.0.0.0` exposes services beyond localhost.
- Generic templates are not authorization policies. The proposed Google YAML does not enforce credential isolation or implement a write executor.
- The included note-confirmation CLI is not a hardened multi-user approval boundary; see architecture limitations.
- The public repository can include GitHub account and commit metadata even when journal data is excluded. Commit identity uses a GitHub no-reply address.
