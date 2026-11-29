# PDF export on Android, identical to desktop (2026-11-29)

The user's requirement: a deck generated on Android has to be pixel identical
to the same deck generated on desktop. This is what was measured, what made
the two differ, and what was changed. Branch `renderer-fixes` in both
repositories.

## Result

The same request on both platforms: every category of the included SRD 5.2.1
library, no filters, default appearance. Desktop: a clean copy of the app with
the bundled library installed, Chromium 148.0.7778.96 on Windows. Android: the
app on the Pixel 9a emulator (Android 15, x86_64, density 2.625), its real
WebView (124.0.6367.219) and its real print path.

| Compared | Result |
|---|---|
| Deck HTML, 214 sheet files | 214 byte-identical (one SHA-256 over all of them on both sides) |
| Cards after fitting, in each platform's export engine | 1,883 of 1,883 identical: body, title, type line, footer and cell sizes, line height, columns, orientation, text, and every line box to 1/10,000 px |
| Card parts per item | identical |
| PDF pages at 300 DPI (PyMuPDF 1.28, MuPDF 1.29) | 214 of 214 identical, 0 differing pixels |
| PDF pages at 600 DPI, every page | 214 of 214 identical, 0 differing pixels |

No tolerance is used anywhere: two pages are identical only if every sample of
every pixel is equal, and two line boxes only if all four numbers are equal.
Reports: `output/pixel-parity/final/` (`html.json`, `layouts.json`,
`pixels/pixels-300dpi.json`, `pixels/pixels-600dpi.json`).

Also identical, as single sheets printed by both engines: a card-backs sheet,
and ten sheets of the full database chosen for their tables (0 differing
pixels of 8,415,000 on each).

Before any change the same comparison gave: 0 of 214 sheet files identical,
0 of 214 pages identical, 994,500,870 differing pixels; and the Android export
as it had been left did not finish at all (it stopped on sheet 4 with "1 glyph
outside every line").

## What made them differ, and what was done

Each cause was found by measurement, fixed, and the comparison run again.

1. **Android fitted cards at the phone's screen density and printed at another
   scale.** A WebView on the phone's screen lays out in device pixels: at
   density 2.625 a 1px table border is 0.76px. Printing always lays out at one
   device pixel per CSS pixel. So a card was fitted in one layout and printed
   in another. *Fix:* the export WebView now lives on a private virtual display
   of 160 dpi (`SheetPrinter.kt`), where a CSS pixel is a device pixel on every
   phone. `android_export.py` refuses a sheet that was fitted at any other
   scale. Measured: `devicePixelRatio` 2.625 on the screen, 1 on the virtual
   display; overriding the density in the view's configuration has no effect.
2. **Desktop laid sheets out eight times larger than Android.** The 8x zoom
   had been added to hide whole-pixel glyph rounding. At 8x every text baseline
   snaps to 1/8 px, at 1x to a whole pixel, so lines sat up to half a pixel
   apart. *Fix:* desktop lays out at 1x (`pdf_export.LAYOUT_ZOOM = 1`).
3. **The whole-pixel glyph rounding itself depends on a Windows setting.**
   Chromium on Windows measures text exactly only while Windows smooths screen
   fonts (`FontPlatformData::CreateSkFont`: sub-pixel positioning is tied to
   anti-aliasing, which follows `SPI_GETFONTSMOOTHING`). Device scale factor,
   zoom and `text-rendering` do not matter; more than a dozen configurations
   were measured.
   With smoothing on, which is the Windows default and what this machine has,
   letter pairs are within 0.004 pt of the font at 1x. *Fix:* the exporter
   measures a line of text when it starts. If the machine rounds glyphs it
   falls back to the 8x layout (letter spacing even to 0.04 pt) and reports
   `exact_text_metrics: false`; that PDF is not identical to Android's.
4. **Font sizes that are not quarter pixels are drawn at different sizes.**
   Chromium cuts a font size to 1/100 px; Android's text engine (FreeType) then
   cuts it to 1/64 px. A 9.88px title was 9.88px on Windows and 9.859px on
   Android. The only sizes both draw exactly are quarter pixels. *Fix:* the fit
   script rounds the title, type line, footer and table cell sizes down to a
   quarter pixel. Body sizes already were quarter pixels.
5. **Bold italic was synthesized, differently by each browser build.** The
   source label on every card is bold italic and no such face was bundled.
   *Fix:* Open Sans Bold Italic is bundled (same Google Fonts release, v44).
6. **Android moves text up a pixel at some sizes.** In Chromium for Android and
   Linux only, when a font's descent rounds down at a size, one pixel is taken
   from the ascent and given to the descent (`FontMetrics::AscentDescentWithHacks`).
   For Open Sans that happens at 7px to 8.5px and at 10.25px. *Fix:* the app's
   font stylesheet defines one Open Sans family per size ("Open Sans 9.5px")
   whose ascent and descent are fixed, with `ascent-override` and
   `descent-override`, to the whole pixels Windows computes; the fit script
   gives each element the family of its size. Measured on both engines at
   eleven sizes: without it seven sizes differ by one pixel, with it none, and
   the Windows values are unchanged.
7. **The parchment was drawn by each browser, and no two draw it alike.** The
   bundled backgrounds use an SVG noise filter. Desktop Chromium 148 and
   WebView 124 differ in 86% of one card's pixels on their default canvas and
   in 3.6% on a software canvas. *Fix:* the bundled backgrounds are drawn once
   (`tools/build_background_plates.py`) and shipped as JPEG "plates" in
   `plates/`. Both exporters hand the same file to the browser, which copies
   JPEG data into the PDF unchanged; a test checks the bytes in the PDF are the
   shipped ones. The plate is clipped to the artwork's rounded corners, so the
   card's own colour still shows outside them.
8. **Table column widths are rounded differently by different Chromium
   versions.** On 7 SRD cards the two engines disagreed by 1/64 px, which moved
   every letter in those tables. *Fix:* the fit script sets the columns itself,
   with the browser's own arithmetic (the CSS width distribution) on values
   both versions measure alike. All 588 SRD tables are set this way. Against
   what desktop Chromium 148 chose on its own, 7 cards moved, by at most
   2/64 px; the other 1,876 are unchanged.
9. **The deck files differed.** Windows wrote CRLF line ends and Android LF;
   Android added a viewport tag; the two apps joined categories with different
   code, leaving different white space on 13 cards. *Fix:* one shared module
   (`deck_build.py`) assembles the deck on both, everything is written with LF,
   and `card_engine.py` is now the same file in both apps.

Not causes, checked: fractional line heights (both engines agree), body text,
borders, icons, dividers and the watermark (pixel identical once the layout
agreed), the `orphans`/`widows` rule (kept; with it the printed glyphs sit on
the fitted lines on all 214 sheets on both platforms), and the minimum font
size setting (the export WebView uses `configureCardWebView`, as the visible
one does).

## What changed on desktop

Desktop is the reference, so every change to its output is listed.

| | Before (82fbf04) | After |
|---|---|---|
| SRD cards, sheets | 1,883, 214 | 1,883, 214 |
| Card markup | | unchanged on all 16,404 full-database cards |
| Deck file | CRLF line ends | LF line ends; two more lines in the head; a longer fit script |
| Body size | | same on 1,826 cards, one step (0.25px) larger on 52, one step smaller on 5 |
| Cards under 7px, SRD | 0 | 0 |
| Cards under 7px, full database | 4 (exact-width scan) | 3: 6.5px, 6.75px, 6.75px |
| Smallest styled text | 6.3px | 6.25px |
| Text baselines | on 1/8 px | on whole pixels, as before the 8x zoom was introduced |
| Source label | italic, emboldened by the browser | Open Sans Bold Italic |
| Parchment | drawn by Chromium on each export | the shipped bitmap; the corner edge is cut by the PDF, not painted |
| Table columns | chosen by Chromium | set by the fit script; 7 SRD cards moved, by at most 2/64 px |
| Overflowing cards, full database | 0 | 0 |

The smallest styled text is the one change that touches a stated rule ("styled
elements may go about 10% lower, about 6.3px"): quarter pixels are the only
sizes both platforms draw alike, and 6.5px would make the tables of cards at
7px wider than the planner allows for. 6.25px is 10.7% under 7px.

Crops at 600 DPI, desktop before, desktop after, Android after (1200 DPI for
the corner):

![Title and source label](2026-11-29-pdf-export/title-and-source.png)
![A rotated card](2026-11-29-pdf-export/rotated-card.png)
![A table](2026-11-29-pdf-export/table.png)
![A two-column card, Iron Golem 2/2](2026-11-29-pdf-export/two-columns.png)
![A card corner](2026-11-29-pdf-export/corner.png)

In each crop the "desktop after" and "Android after" panels are equal pixel
for pixel.

## Timings

SRD deck, 1,883 cards on 214 sheets.

| | Generate | Export | Printing | Merging | Final check | PDF size |
|---|---|---|---|---|---|---|
| Desktop before (8 workers) | 18.4 s | 57.6 s | 28.2 s | 27.8 s | 1.6 s | 14.8 MB |
| Desktop after (8 workers) | 18.8 s | 41.8 s | 27.7 s | 12.8 s | 1.4 s | 13.4 MB |
| Android emulator after | 6.8 s | 90.4 s | 77.2 s | 10.7 s | 2.5 s | 13.4 MB |

Desktop generation is measured through the app's own server and includes
writing the 214 sheet files. From the tap on Export PDF in the app to the
finished file: 104.2 s. The Android export as it was copied took 85.9 s once
it could finish, with a 23.8 MB file.

Full database on desktop: 16,404 cards, 1,835 sheets, every sheet through the
overflow, layout, glyph-position and text checks, 329.5 s (printing 240.3 s,
merging 84.4 s, final check 4.9 s), 101.1 MB. Other work was running on the
machine at the time.

## Save, Share and Print on the device

Driven on the emulator through the app's own screens:

1. All 17 categories ticked in the workbench, Generate deck: "1,883 cards,
   ready to deal. 1,488 entries, 214 sheets".
2. Export PDF: "Your PDF is ready. 214 / 214 pages. One complete PDF, 13.4 MB."
3. Save complete PDF opens the system file screen with the name
   `Custom_Deck_Cards.pdf`; the file saved to Downloads is 13,421,894 bytes and
   has the SHA-256 of the PDF compared above (8e2c609c...11a8).
4. Share PDF opens the system share sheet with the file.
5. Print opens the system print screen: Letter, 214 pages.

![Deck ready](2026-11-29-pdf-export/android-1-deck-ready.png)
![PDF ready](2026-11-29-pdf-export/android-3-pdf-ready.png)
![Save](2026-11-29-pdf-export/android-4-save.png)
![Share](2026-11-29-pdf-export/android-6-share.png)
![Print](2026-11-29-pdf-export/android-7-print.png)

## The glyph-position rule

`pdf_pages.verify_positions` checks that printed glyphs start inside the line
boxes of the fitted HTML. The committed rule expected every glyph to be placed
on its own, which is how Chromium writes text when it rounds glyphs to whole
pixels. With exact text measurement both browsers write a run of text as one
string. The rule now is: a text object's first string must be placed; strings
that follow in the same object ride on it. Run on every SRD sheet of both
platforms: the committed rule refuses 136 of 214 sheets on desktop and the
same 136 on Android; the new rule accepts 214 of 214 on both. It is needed on
both platforms and is kept.

## Tests

| Suite | Result |
|---|---|
| Desktop, `python -m unittest` | 231 tests, OK |
| Android host, `unittest discover -s tests` | 109 tests, OK |
| Android instrumented, whole suite on the emulator | 14 run, 11 pass, 3 fail |
| Shared files, `tools/shared_files.py --check <android repo>` | 128 identical |
| Preservation gate, desktop and Android | pass against the new baselines |

The three instrumented failures are older audits and do not touch the export:
`ExampleInstrumentedTest` expects the app's former package name, and
`CatalogCountParityTest` and `FullCatalogParityTest` need the full database
and its playtest files on the device, where only the SRD library is installed.
They were not run before this work; the causes are read from their assertions.

`PdfExportTest` had three failures. Two were in the tests (a media box compared
as text, and a card-backs PDF of another test counted as a card PDF). The
third, the work folder not being empty after the app closed, no longer occurs;
all five tests pass, and so does the SRD export test (`-e srd true`).

New: `test_platform_parity.py` (line ends, shared deck assembly, font
families and their metrics, plates, the fallback for rounded glyphs),
`test_shared_files.py` in both repositories, `SheetPrinterScaleTest.kt`.

Gate baselines, because the page head and fit script changed:
`desktop-pixel-parity-2026-11-29` and `android-pixel-parity-2026-11-29`. Both
have 16,404 cards, 10,183 items and 1,835 sheets, and every card's markup
equals the `*-margin-2pct-2026-11-29` baseline. The gate harness gives the
Android code no source-label data, so its two captures differ in the source
label of 15,927 cards and in nothing else; in the app, with a library
installed, the labels are applied (the SRD comparison above).

## How it stays that way

- 128 files are shared by both apps and listed with their hashes in
  `shared_files.json`: the engine, the planner, the font metrics, the parsers,
  deck assembly, the export scripts and checks, the fonts, the artwork, the
  plates and the workbench. Each repository's tests check its own copy.
  `tools/shared_files.py --copy <android repo>` carries a change across.
- `tools/build_background_plates.py --check` (run by the tests) fails if a
  bundled background changes without its plate.
- The parity check itself is in `tools/parity/`:

```
# desktop: clean app copy, bundled library, the request, the export
python-env\python.exe -s -X utf8 tools\parity\desktop_run.py <instance dir> <out>\desktop
# Android: generate and export in the app, keep the fitted layouts
adb shell am instrument -w -e class ttrpg.card.generator.PdfExportTest#wholeSrdLibraryExports ^
    -e srd true -e evidence true ttrpg.card.generator.test/androidx.test.runner.AndroidJUnitRunner
. tools\parity\android.ps1; Get-AndroidRun <out>\android
# compare
python tools\parity\compare_html.py <out>\desktop\sheets <out>\android\sheets <out>\html.json
python tools\parity\compare_layouts.py <out>\desktop\layouts <out>\android\layouts <out>\layouts.json
python tools\parity\compare_pdfs.py <out>\desktop\cards.pdf <out>\android\cards.pdf <out>\pixels --dpi 300
python tools\parity\sheet_parity.py <one sheet.html> <out>      # one sheet on both engines, in seconds
```

## Limits

What was proven is one pair: desktop Chromium 148 on Windows with font
smoothing on, and WebView 124 on an x86_64 emulator. Not measured:

- **Other WebView versions and ARM phones.** Every cause found was a layout
  decision, and each is now fixed by the page (sizes, metrics, columns,
  bitmaps) rather than left to the engine; the PDF holds text and vector
  shapes, which the reader rasterizes. A newer WebView or an ARM phone should
  therefore give the same PDF, but none was run.
- **A Windows desktop with font smoothing off.** It cannot produce the
  identical PDF (cause 3); it says so in the export result.
- **The user's own filtered SVG backgrounds**, and bundled artwork replaced in
  the icons folder, are still drawn by the exporting browser and differ
  between platforms as the parchment did.
- **Characters outside Open Sans** would be drawn with each platform's own
  fallback font. The SRD deck has none (92 distinct characters, all in the
  four faces); the full database was not checked on the device.
- **The full database on the device.** Ten sheets were compared (identical).
  On desktop the fit script sets the columns of 5,432 of its 5,433 tables; the
  one it leaves to the browser (Manual of Golems) was identical on both.
- **On-screen previews.** A preview is laid out at the screen's density (2.625
  on the emulator, 1 to 1.5 on a desktop monitor) and can fit a card one step
  differently from the export. Only generated decks and exported PDFs are
  identical.
