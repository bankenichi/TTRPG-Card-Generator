# Renderer review and fixes (2026-11-29)

Scope: card splitting, column balancing, font fitting and the parsing layer, on
desktop and Android. Branch `renderer-fixes` in both repositories.

## Result

| | Full database, before | Full database, after | SRD 5.2.1, before | SRD 5.2.1, after |
|---|---|---|---|---|
| Cards | 12,270 | 16,673 | 1,616 | 1,912 |
| Sheets | 1,374 | 1,865 | 186 | 218 |
| Cards the exporter refuses (overflow) | 91 | 0 | 1 | 0 |
| Cards with body text under 7px | 6,001 | 3 | 431 | 0 |
| Cards with body text under 6px | 4,030 | 0 | 246 | 0 |
| Median body size | 7.0px | 8.25px | 9.0px | 9.25px |
| Two-column height difference, median | 16.9% | 4.0% | 19.8% | 3.6% |
| Two-column cards differing by over 25% | 2,639 of 8,087 | 736 of 11,523 | 265 of 736 | 56 of 985 |
| Split items whose parts differ by over 2px | 1,013 of 1,560 | 84 of 4,237 | 56 of 91 | 4 of 304 |

Desktop and Android give the same numbers in every cell. All figures were
measured in the exporter's own setup (bundled Chromium 148, 816x1056 viewport,
bundled fonts, `PRINT_SHEET_CSS`, the deck's fit script, `CHECK_OVERFLOW`) with
`tools/renderer_metrics.py`. Height difference is the gap between the two
columns divided by the column height available.

Both decks were also exported through `pdf_export.render_pdf`. The SRD deck
(218 sheets) completed with layout and text verified in 318 seconds. The full
database (1,865 sheets, 16,673 cards) took 44.6 minutes: every sheet passed the
overflow, layout and text checks and all 1,865 pages of the merged 180 MB PDF
passed the page check. The exporter's last step, renaming the finished file,
failed because a check script of mine had the file open; the file was moved
into place by hand. Rendering one sheet per Chromium process took a median of
3.7 seconds a sheet with four workers (32 minutes), merging 3 minutes and the
final page check 9 minutes.

The extra cards are the cost of the 7px minimum chosen by the user. At the old
thresholds an item was split only when it could not fit at 4.5px.

### Smallest printed sizes

| Element | Rule | SRD deck | Full database |
|---|---|---|---|
| Body text | planned at 7px or more | 7.0px (5.25pt) | 6.5px on 3 cards, else 7.0px |
| Table cells | 90% of body | 6.3px (4.7pt) | 5.85px on 1 card, else 6.3px |
| Headings in the text | same as body, bold | 7.0px | 6.5px on 3 cards, else 7.0px |
| Title | 104% of body, never under 7px | 7.28px (5.5pt) | 7.0px |
| Type and source line | 70% of body, never under 6.3px | 6.3px (4.7pt) | 6.3px |
| Footer | 70% of body, never under 6.3px | 6.3px (4.7pt) | 6.3px |

The three full-database cards under 7px are Wild Magic Sorcery 3/8 (6.5px, one
table row taller than a column), Bestial Form 2/2 (6.5px) and Mantle of Fury
(6.75px); the last two use nested psionic lists the planner models roughly.

## Bugs found

Line numbers refer to the files before this change (`cf7586d`).

Layout and fitting:

1. `card_engine.py:990-1030`. Line counts assumed 45 characters per line for
   both the 202px portrait column and the 139px two-column column, and 85 for
   the 298px landscape column. Two-column cards were underestimated by about
   45%, which is where the overflowing cards came from.
2. `card_engine.py:1037-1045`. Two-column text was cut greedily: the first
   column took its target plus up to 4 lines and the second took the rest.
   Nothing balanced them. Measured: 2,639 two-column cards differed by more
   than a quarter of the column, and 1,583 cards were fitted more than 0.5px
   smaller than a balanced layout would allow.
3. `card_engine.py:1006-1023`. Split targets (30, 32 and 48 lines) only fit at
   the 4.5px minimum, so items were split only when unreadable. A third of all
   cards printed under 6px.
4. `card_engine.py:1039-1040`. The chunk count was `int(lines / target) + 1`
   with two spare lines per chunk, so the last part of a split item was short
   and was then fitted much larger than the others (1,013 of 1,560 split items
   differed by more than 2px between parts).
5. `card_engine.py:442-445, 460, 505-508`. Table rules ignored the space
   available: two tables never shared a column, a table chunk was capped at 14
   or 16 rows whatever the row height, and a column was closed after any table
   over 14 lines.
6. `card_engine.py:411-422`. `estimate_lines` returned 1 for every entry type
   it did not know, including an `item` with a long `entry`.
7. `card_engine.py:1250-1280`. At 4.5px a card that still did not fit was
   clipped by `overflow: hidden`. 91 cards lost text this way and the exporter
   refused the whole PDF.
8. `card_engine.py:527-557`. Split paragraphs were rebuilt by joining tokens
   with spaces, which printed a space between a tag and its punctuation
   ("Prone ." and "d20 s").
9. Stylesheet. A table breaking across the two columns of a one-chunk card got
   its header row repeated by Chromium in print but not on screen, so the
   printed layout differed from the fitted one. Tested directly: the PDF text
   had the header twice, the page text once.
10. Environment. Chromium on a standard-density Windows display, which
    includes the exporter, rounds the font to a whole pixel size and each
    glyph to a whole pixel. 6.5px text is exactly as wide as 7px text; 6.25px
    is as wide as 6px. This is why small changes moved line breaks
    unpredictably. Android and high-density displays use exact widths.
11. Android only. A long source code on the type line overflowed it (9 cards).

Parsing:

12. `parser_monsters.py:354-358`. A lair CR was invented from lair XP.
13. `parser_utils.py` `clean_tags`. 2024 stat block tags lost their meaning:
    `{@atkr m}` printed "m", `{@actSave dex}` printed "dex", and `{@actSaveFail}`,
    `{@actSaveSuccess}`, `{@actTrigger}`, `{@actResponse}`, `{@hom}`, `{@m}`
    and `{@dcYourSpellSave}` printed nothing (about 2,800 uses).
14. `clean_tags`. `{@classFeature}` and `{@subclassFeature}` printed the source
    code ("XPHB") instead of the feature name (885 uses). `{@adventure}`
    printed its last part, often a chapter number.
15. `clean_tags`. Tags with display text ignored it (`{@class druid||druids}`
    printed "Druid"). `str.title()` produced "Smith'S Tools" and "Zone Of
    Truth". `{@chance 50}` printed "50", `{@skillCheck acrobatics 6}` printed
    "acrobatics 6", and `{@dice ...|label}` printed the formula.
16. `card_engine.py` `flatten_entries` and `parse_entry_to_html`. These entries
    were dropped without trace: `itemSub` and `itemSpell` in lists (124
    strings), table `caption` (165 tables), `tableGroup`, the `by` of a quote,
    `abilityDc`, `abilityAttackMod`, and the names in `refOptionalfeature`,
    `refClassFeature`, `refSubclassFeature` and `refFeat` (199 entries).
17. `card_engine.py` `get_cell_text`. `bonusSpeed` cells and `{"special": ...}`
    cells printed nothing (76 cells).
18. `parser_monsters.py`. A creature with no challenge rating printed Python's
    "None (XP 0; PB +2)"; summoned creatures ignored `pbNote`.

`tools/parsing_inventory.py` found 315 source strings that never reached a
card before and 8 after. The 8 are names of embedded stat blocks, left out on
purpose.

## Design

`card_layout.py` (identical on both platforms) plans each item before any
browser sees it. It measures text with the bundled fonts' real advance widths
(`font_metrics.py`, generated by `tools/build_font_metrics.py`) and the
stylesheet's own numbers. For each word it takes the wider of the exact width
and the pixel-rounded width, so a plan fits both kinds of browser. Checked
against Chromium on 5,436 real blocks at six width and size combinations:
paragraphs, headings and bullets match to the pixel in 99.9% of cases and
tables in 99.4%. In the last calibration run the fitted font was at or above
the planned font on 16,658 of 16,673 cards.

Rules the planner keeps:

- Body text is planned at 7px or more. An item that does not fit gets more
  cards, each given the same amount of content.
- A table is one unit. The stylesheet forbids the browser to break it
  (`break-inside: avoid`) or to repeat its header. A table too tall for a
  whole column first gets tighter rows (1px instead of 2px above and below),
  which keeps most 20-level class tables on one card. Only if it still does
  not fit is it divided, and every part repeats the column headers; the
  caption stays on the first part. 59 of 5,260 tables are divided.
- A heading stays with what it introduces.
- A card ends between two blocks when one is within 15% of the even point,
  otherwise at a sentence end.
- A layout too narrow for a table loses to one that fits it.

The browser then balances the two columns itself (CSS columns) and the
existing fit script picks the largest size that fits. The fit script still
steps down to 4.5px rather than clip text if a card the planner could not
predict does not fit. That happened on none of the measured cards.

Two visible style changes come with this and can be reverted on their own:

- A heading directly followed by a paragraph now leads into it on the same
  line, as printed stat blocks do. `card_engine.RUN_IN_HEADINGS = False`
  restores the old look at a cost of about 4.5% more cards.
- Table captions from the data are now printed above their tables.

## Changed cards against the frozen baselines

`tools/compare_decks.py` groups cards into items and compares the joined rules
text word by word. Item order is unchanged (10,183 items, same sequence).

Strict check of the layout change alone: a build with the new planner and the
old parsing was compared with the baseline. Every item's text is identical
except 7 places where the old stray space is gone ("d20 s" to "d20s").

Final desktop deck against `desktop/baseline.json` (Android against
`android-desktop-parity/baseline.json` gives the same classification):

| Items | Change |
|---|---|
| 2,017 | unchanged, byte-identical cards |
| 3,944 | same cards; new column markup, 841 of them with wording fixes |
| 3,884 | split over more cards for the readable size, 1,885 with wording fixes |
| 270 | orientation changed at the same card count |
| 68 | fit on one card fewer |

Card count change per item: 6,231 unchanged, 3,462 one more, 331 two more, 91
three or more, 68 one fewer. The largest is The Infernal Machine of Lum the
Mad, a single table of long rows, from 20 cards to 42.

Wording changes by cause (items affected):

| Items | Cause |
|---|---|
| 1,166 | name capitals (Smith's Tools, Zone of Truth) |
| 734 | `{@atkr}` prints "Melee Attack Roll:" |
| 458 | table caption printed |
| 429 | `{@actSaveFail}` and similar print their label |
| 354 | `{@actSave}` prints "Dexterity Saving Throw:" |
| 516 | a tag prints its display text or name (item, classFeature, subclassFeature, adventure, class, chance, dice, race, spell, others) |
| 144 | `{@recharge}` prints "(Recharge 6)" |
| 86 | text that used to be dropped |
| 84 | missing challenge rating prints a dash |
| 62 | no invented lair CR |
| 50 | `pbNote` printed |
| 72 | percent chance, spell save DC, spell attack modifier, skill bonus |

`tools/tag_rewrites.py` lists every tag whose output changed, from the data
itself. 22 items had runs the tool could not match to a rule. All were read
by hand: stray-space repairs, long runs of adjacent display-text changes in
tables, new header rows from a table group, and two tables with the same
caption that the data itself repeats.

SRD deck: 1,488 items in the same order, 0 unexplained differences. 103 items
gained table captions, 27 lost an invented lair CR, 5 gained `pbNote`, 3
gained dropped text. Android SRD cards are byte-identical to desktop.

New baselines, next to the old ones:
`output/srd-fork/full-database-preservation-baseline/desktop-renderer-fixes-2026-11-29`
and `android-renderer-fixes-2026-11-29`. The gate passes against them.

## SRD portrait overrides

The six `_force_portrait` overrides in the SRD data (Chain Devil, Horned
Devil, Kraken, Planetar, Mysterious Deck, Dragonborn) are no longer needed.
With them removed the deck has no overflow and nothing under 7px, the six
items use the two-column layout, and Mysterious Deck takes 5 cards instead of
6. With them kept the deck is also clean. The SRD repository was not changed.

## Not fixed, not verified

- Android was measured by generating its deck with the Android sources and
  fitting it in desktop Chromium. No real WebView was run. The planner covers
  exact glyph widths by construction, but that is not a measurement.
- A Windows display scaled to 125% or more rounds glyphs differently again.
  The preview may fit a card one step smaller there than the export does.
- Android's two-column gutter is now 20px, the width its explicit columns
  had. The old one-chunk variant used a 40px gap, which the planner's widths
  do not allow for. This is a visible change on Android.
- 736 two-column cards still differ by more than a quarter of the column.
  They hold a table or heading group that may not be broken.
- 179 split items have parts more than 1px apart, for the same reason.
- A class's progression table is a separate item with the same title as the
  class text, so a deck can hold "Alchemist" and "Alchemist 1/4".
- Race and subrace merging can repeat a table (Dragonborn variants).
- Seven cards keep a stray space or empty placeholder that comes from the
  parsers or the data (Chromatic Rose, Path of the Zealot, Tiefling).
- Embedded stat blocks and images are left out by design.
- Generating the full database takes about 40 to 60 seconds, up from 30.

## Follow-up: portrait first, a size ceiling, book references

Three changes requested after the first round. The figures above describe the
first round; this section is the current state.

### What changed

1. **Portrait first.** Every item, whatever its type or tables, is laid out
   by the same rule (`card_layout._choose`):
   - the layout that needs the fewest cards at 7px wins;
   - among those, portrait wins if the item fits it at the standard size
     (`PORTRAIT_FONT`, 8.5px);
   - otherwise the layout that prints largest wins, two columns on a tie;
   - one long-lined landscape column is used only for a table too wide for
     the other columns, or for the old "wide table" items when it prints
     larger.
   Before, monsters and items with several tables never tried portrait, and
   items with a four-column table went straight to landscape.
2. **A body-size ceiling of 10px** (`card_layout.MAX_FONT`, one constant
   shared with the fit script). Title, headings, table cells, type line and
   footer keep their ratios to the body and stop with it. A capped card keeps
   its text at the top, as every card does; the space left stays empty. The
   ceiling adds no cards.
3. **`{@book}` prints only its display text** ("the Random Individual
   Treasure table"), like every other tag.

Two smaller planner fixes came with it. When no layout can hold a table whole,
each layout is now tried on its own (tighten rows, then divide) and the best
is kept; before, the layout was fixed first. And whole blocks are shared out
over split cards by trying the nearest break that fits, not only the nearest.

### Why 10px

- Open Sans has a tall x-height (0.535 em). At 11.5px it prints with a 1.6mm
  x-height, about that of 10pt book text; rules text on printed game cards
  is usually set smaller. 10px prints at 7.5pt with a 1.4mm x-height.
- The standard size is 8.5px and the minimum 7px, so 10px gives the same
  step above the standard as below it.
- At the old 11.5px maximum the median card that reached it used 46% of its
  text area. Short cards were being blown up to fill space.
- `output/renderer-fixes/font-ceiling/comparison.html` shows eight SRD cards
  at 9.5, 10, 10.5 and 11.5px. Cards a ceiling would cap, counted on the
  decks fitted at 11.5px: 9.5px caps 3,392 of 16,655 (SRD 694 of 1,905), 10px
  caps 3,057 (SRD 652), 10.5px caps 2,629 (SRD 557).

### Before and after

"Before" is the first round of this review. Desktop and Android give the same
numbers; both were fitted in desktop Chromium. The parent agent measured the
SRD deck in the real Android WebView separately.

| | Full DB before | Full DB after | SRD before | SRD after |
|---|---|---|---|---|
| Cards | 16,673 | 16,655 | 1,912 | 1,905 |
| Sheets | 1,865 | 1,862 | 218 | 217 |
| Portrait cards | 4,976 | 7,904 | 864 | 1,225 |
| Landscape, two columns | 11,523 | 8,673 | 985 | 668 |
| Landscape, one column | 174 | 78 | 63 | 12 |
| Landscape cards at 10px or more | 78 | 15 | 29 | 1 |
| Largest body size | 11.5px | 10px | 11.5px | 10px |
| Median body size | 8.25px | 8.25px | 9.25px | 9.25px |
| Overflowing cards | 0 | 0 | 0 | 0 |
| Cards under 7px | 3 | 2 | 0 | 0 |
| Two-column cards differing by over 25% | 736 | 171 | 56 | 9 |
| Split items with parts over 2px apart | 84 | 66 | 4 | 3 |

Body size per orientation, after:

| | Cards | Median | 7-7.75px | 8-8.25px | 8.5-9.75px | 10px |
|---|---|---|---|---|---|---|
| Full DB, portrait | 7,904 | 9.25px | 1,184 | 829 | 2,731 | 3,160 |
| Full DB, landscape two columns | 8,673 | 8.25px | 3,421 | 3,025 | 2,216 | 11 |
| Full DB, landscape one column | 78 | 7.75px | 41 | 27 | 6 | 4 |
| SRD, portrait | 1,225 | 10px | 117 | 79 | 366 | 663 |
| SRD, landscape two columns | 668 | 8.25px | 256 | 217 | 194 | 1 |
| SRD, landscape one column | 12 | 8px | 0 | 11 | 1 | 0 |

Smallest and largest printed size per element, after:

| Element | SRD | Full database |
|---|---|---|
| Body | 7 to 10px | 6.5 to 10px (2 cards under 7px) |
| Table cells | 6.3 to 9px | 6.3 to 9px |
| Headings in the text | 7 to 10px | 6.5 to 10px |
| Title | 7.28 to 10.4px | 7 to 10.4px |
| Type and source line | 6.3 to 7px | 6.3 to 7px |
| Footer | 6.3 to 7px | 6.3 to 7px |

The two cards under 7px are Bestial Form 2/2 (6.5px) and Mantle of Fury
(6.75px), the nested psionic lists noted earlier.

Landscape cards that still print large are there because portrait cannot hold
them at 8.5px: 2,216 two-column cards sit between 8.5 and 9.75px. A stat block
often packs better in two columns, because its ability table fills one column
instead of a full-width strip.

### The reported cases

| Item | Before | After |
|---|---|---|
| Mad Maggie, Banrion, Emo, Hag of the Fetid Gaze | landscape, 9.5px | portrait, 10px |
| Arrow, Arrows (20) | landscape one column, 10.25px | portrait, 10px |
| Horn of Valhalla | 2 landscape cards, 9.5 and 10.5px | 1 portrait card, 7.25px |
| Swarm of Insects | 2 landscape cards, 10.5 and 9.25px | 2 portrait cards, 9.25px |
| White Dragon Wyrmling, Young White Dragon | 2 landscape, 10.25 and 9.25px | 2 portrait, 9.25px |
| Confusion | 2 landscape, 10.75 and 8.25px | 2 portrait, 10 and 9.25px |
| Reincarnate | 2 landscape, 10.75 and 8.5px | 2 portrait, 10 and 8.75px |
| Control Weather | 2 landscape, 7.25 and 10.5px | 2 landscape, 7.25 and 10px |

Why the short items are split at all: at 7px they do not fit one card in any
layout. Swarm of Insects needs 292px of a 244px portrait column and three
landscape columns; the two dragons and Reincarnate are similar. Two cards
then hold little each and are fitted large. Confusion misses one portrait
card by 3px, inside the planner's 4% margin. Control Weather has three tables
that stay whole, so its cards cannot be evened out.

Experiment at the time of this follow-up: with the margin at 2% the full
database is 16,404 cards with 3 under 7px in export Chromium, and with no
margin 16,124 cards with 12 under 7px (none under 6.5px). Android's WebView
measures text without the pixel rounding that gave the export some slack, so
the margin stayed at 4% until that was measured there. It then was, and the
user chose 2%: see "Decision: the planner keeps 2% in reserve" below.

Four items take one card more than before (Guild Artisan and its two
variants, Gnome): the layout that keeps their tables whole needs it. Keeping
a table whole ranks above saving a card.

### Changed cards against the first-round baselines

- Item order unchanged; 7,791 items and 12,157 cards byte-identical.
- 1,477 items changed orientation at the same card count.
- 890 items kept their card count and orientation but are split at different
  points or reworded.
- 21 items use fewer cards (one of them two fewer), 4 use one more.
- Wording: 217 items changed by the `{@book}` fix (2,684 uses in the data),
  nothing else. One flagged difference was read by hand: a heading that is
  only a colon now starts a card, which the comparison joined to the previous
  word before.
- SRD: no wording change. Android text is identical to desktop; SRD cards are
  byte-identical.

New baselines: `desktop-orientation-ceiling-2026-11-29` and
`android-orientation-ceiling-2026-11-29`. The gate passes against both. The
tripwire hashes in both repositories were refreshed once for all three
changes.

## Decision: the planner keeps 2% in reserve

`card_layout.SAFETY = 0.02` (commit 7ab06ce on desktop, 3c5641c on Android).
The planner fills a card to 98% of its text area and leaves the rest for what
it cannot predict. The user chose 2% over 4% on 2026-11-29, after both were
measured with exact glyph widths, the way the Android WebView and a Windows
desktop with font smoothing lay text out:

| Margin | Full-database cards | Sheets | Overflowing | Body under 7px | Body under 6.5px |
|---|---|---|---|---|---|
| 4% | 16,655 | 1,862 | 0 | 2 | 0 |
| 2% | 16,404 | 1,835 | 0 | 4 | 0 |

(`output/pdf-export-check/margin-fullscan/summary.json`, repeated on Judith
in `output/judith-verify/margin-fullscan/summary.json` with the same 2% row.)
The SRD deck fitted in the real Android WebView at 2% has 1,883 cards on 214
sheets, none overflowing, body text 7px to 10px
(`output/pdf-export-check/webview-srd-safety-0.02.json`). So 2% saves 251
cards and 27 sheets on the full database, at the price of two more cards that
fit a quarter pixel under 7px. A margin of 0 was measured too and rejected:
16,124 cards, 12 under 7px.

Baselines for the gate at 2%: `desktop-margin-2pct-2026-11-29` and
`android-margin-2pct-2026-11-29`. After the desktop/Android pixel-parity work
(`docs/reviews/2026-11-29-pdf-export.md`) the current baselines are
`desktop-pixel-parity-2026-11-29` and `android-pixel-parity-2026-11-29`: the
same 16,404 cards with unchanged markup, a changed page head and fit script,
and 3 cards under 7px (6.5px, 6.75px, 6.75px) in the exporter's layout.

## How to reproduce

```
python tools/renderer_metrics.py measure <deck.html> <metrics.json> [--ideal]
python tools/renderer_metrics.py summary <metrics.json>
python tools/renderer_metrics.py orientation <metrics.json>
python tools/parsing_inventory.py <data root> <report.json> --catalog <catalog.json>
python tools/tag_rewrites.py <data root> <old parser_utils.py> <rewrites.json>
python tools/compare_decks.py <before.html> <after.html> <report.json> --rewrites <rewrites.json>
```

Evidence from this review is in `output/renderer-fixes/`.
