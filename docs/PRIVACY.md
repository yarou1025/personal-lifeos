# Privacy and publication gate

## Exclude, do not redact

Never publish OAuth tokens, API credentials, dashboard logins, WhatsApp pairing codes/QRs, session keys, `.env`, private profile exports, SQLite databases, logs, real diaries, notes, financial records, backups, or message exports. Token-file presence alone does not prove a leak; rotate/revoke credentials if they were actually exposed or their exposure is uncertain.

For examples, create fictional text from scratch. Replacing names in a real diary is not reliable anonymization: dates, routes, relationships, institutions, amounts, and combinations of events can identify someone.

## Generic substitutions in reusable code/docs

- Home directory -> `${USERPROFILE}`, `$HOME`, or `<private-home>`.
- WhatsApp phone/chat identifier -> locally supplied environment variable.
- Names, email addresses, account IDs -> role descriptions or unmistakable placeholders.
- Journal examples -> entirely synthetic content, not lightly altered real entries.
- Screenshots -> prefer none; otherwise review EXIF, paths, notifications, avatars, QR codes, browser tabs, and background windows.

The extracted helpers and tests contain no copied journal/finance records. This is a deliberately limited extraction, not a claim that regex masking can certify anonymity.

## Before creating a GitHub repository

- [ ] Manually review every candidate file, including comments, test fixtures, filenames, and hidden files.
- [ ] Confirm ownership and choose an appropriate license; retain third-party notices when applicable.
- [ ] Run tests on synthetic data only.
- [ ] Use an established secret scanner (for example Gitleaks), plus a targeted local scan for your own identifiers. Do not paste matches containing secrets into public issues.
- [ ] Check the exact staged diff (`git diff --cached`) and `git ls-files`; do not use `git add -f` to override exclusions.
- [ ] Review Git author name/email; use a GitHub no-reply address if desired.
- [ ] Confirm repository owner, name, and visibility with the owner. Start private if review is incomplete.
- [ ] Inspect existing history if updating an existing repository. `.gitignore` does not untrack files or erase old commits. Removing secrets from a current file is insufficient; revoke exposed secrets first.

Only after approval, initialize a **fresh repository in this reference directory**, not in the private workspace or Hermes home. Stage explicit reviewed filenames rather than the original workspace. Do not push until the staged contents and destination have been approved.

## Guardrail

The root `.gitignore` is deny-by-default with explicit permitted files. It reduces accidental additions but is not a security boundary: tracked files and forced additions can bypass it. Update the allowlist deliberately when adding reviewed material.
