# Security fixes and Android parity — 2026-11-29

Follow-up to the full code review. The user approved fixing the security
issues first, then bringing Android up to date with the desktop fixes.

## Security (both platforms)

- **Served files.** The generator and launcher servers no longer override the
  base allowlist, which had let `/generators/data/.git/*` and other non-JSON
  files through.
- **Imported markup.** Finished decks pass through `safe_html.sanitize_card_html`:
  the tags and attributes the engine emits pass byte for byte, and any other
  `<` becomes `&lt;`. This runs in the controllers; `card_engine.py` is untouched.
- **Assets.** Deck requests may name only bundled icons or well-formed base64
  SVG uploads.
- **Prerelease fetches.** URLs taken from an imported dataset are fetched over
  HTTPS only, with `--` before the URL for git.
- **Android.** The local server requires a random per-launch session cookie that
  only the app's WebView holds; other apps share the phone's loopback and now
  get `403` (verified on the Pixel 9a emulator). External links open in the
  browser, `file://` access is off, and cleartext traffic is limited to 127.0.0.1.

Preservation: the full-database gate is byte-identical against both frozen
baselines (12,270 cards, 1,374 sheets, whole HTML) — see
`output/srd-fork/full-database-preservation-baseline/desktop-security-recheck/`
and `android-security-recheck/`. The installed data's `.git` folder now holds a
T3 Code checkpoint file, so the gate was run on a copy of the 651 JSON inputs
without `.git`; all input hashes match the baseline.

## Android parity (approved renderer change)

Ported from desktop: feat category filtering, boolean speeds, no invented lair
CR, explicit `cr.xp`, spell class footers, escaped badges, separate bonus
variants when rules differ, source labels, and neutral document titles.

Result: 12,270 cards, 1,374 sheets, identical ordered titles and splits. 459
cards changed, and every one now has the same visible text as desktop (459
mismatches before, 0 after, comparing card text outside the source line). The
shell differs only by the `<title>`. **Android's frozen baseline is now
`android-desktop-parity/baseline.json`**; `android-initialized/` is kept as
history and no longer applies. Tripwire tests in the Android repo freeze the
ported files.

## Found while testing, not changed

- **PDF export refuses decks containing 91 of 12,270 cards** (84 monsters, two
  Dragonborn, plus Golgari Agent 1/5, Menagerie, Phenax 3/5 and Deck of Many
  More Things 1/7). These cards overflow even at the 4.5px minimum font, and the
  exporter's overflow guard rejects the whole PDF. It reproduces on 2db9f00,
  the first commit containing the exporter. Fixing it changes card splits, so it
  needs a decision. List: `output/pdf-export-check/overflow-scan.json`.
- A failed export leaves its ~140 MB `.render-*` working folder in the app root.
- 2024 monsters with `xpLair` print an invented lair CR ("CR 10 or 11 in lair"
  for Aboleth; the SRD prints "CR 10 (XP 5,900, or 7,200 in lair)"). Both
  platforms; renderer change, not made.
- Android has no PDF export, print or share, yet its deck viewer says "Export
  the complete PDF to print."

Desktop export otherwise works: a 983-card Classes/Spells/Feats deck exported
111 Letter pages with every card title on its page, plus the backs sheet.
