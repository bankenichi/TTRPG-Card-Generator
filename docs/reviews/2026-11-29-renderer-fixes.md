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
- `{@book}` still prints its chapter and section inline ("Trade, Chapter 7
  (Trade)"). It looked deliberate and was left alone.
- A class's progression table is a separate item with the same title as the
  class text, so a deck can hold "Alchemist" and "Alchemist 1/4".
- Race and subrace merging can repeat a table (Dragonborn variants).
- Seven cards keep a stray space or empty placeholder that comes from the
  parsers or the data (Chromatic Rose, Path of the Zealot, Tiefling).
- Embedded stat blocks and images are left out by design.
- Generating the full database takes about 40 to 60 seconds, up from 30.

## How to reproduce

```
python tools/renderer_metrics.py measure <deck.html> <metrics.json> [--ideal]
python tools/renderer_metrics.py summary <metrics.json>
python tools/parsing_inventory.py <data root> <report.json> --catalog <catalog.json>
python tools/tag_rewrites.py <data root> <old parser_utils.py> <rewrites.json>
python tools/compare_decks.py <before.html> <after.html> <report.json> --rewrites <rewrites.json>
```

Evidence from this review is in `output/renderer-fixes/`.
