"""Bounded HTML previews; sheet order and card positions are never repacked."""
import json
from pathlib import Path
import re

BATCH_SHEETS = 20


def split_document(text):
    match = re.search(r'<body>(.*?)(?=<script>|</body>)', text, re.S | re.I)
    if not match:
        raise ValueError('Deck is missing printable sheet markup')
    sheets = [s for s in re.split(r'(?=<div class="page">)', match[1])
              if s.lstrip().startswith('<div class="page">')]
    return text[:match.start(1)], sheets, text[match.end(1):]


def write_batches(path, sheets_per_batch=BATCH_SHEETS, platform='desktop', text=None):
    """Package immutable rendered sheets behind a bounded continuous viewer.

    Keep the old call signature for controllers. The manifest, rather than the
    viewer document, supplies source sheets to PDF export. `text` is the deck
    when the caller has it in memory (deck_build.generate_deck(keep_document=True));
    otherwise it is read from `path`.
    """
    from workbench_ui import render_viewer
    path = Path(path)
    if text is None:
        # Line ends are kept as they are ("\n" from the engine on every platform).
        with path.open(encoding='utf-8', newline='') as source:
            text = source.read()
    head, sheets, tail = split_document(text)
    paths = [path.with_name(f'{path.stem}_sheet_{i+1:04d}.html') for i in range(len(sheets))]
    for output, sheet in zip(paths, sheets):
        with output.open('w', encoding='utf-8', newline='') as target:
            target.write(head + sheet + tail)
    manifest = {'files': [p.name for p in paths], 'sheet_count': len(sheets),
                'kind': 'Backs' if path.stem.endswith('Backs') else 'Cards', 'platform': platform}
    path.with_suffix('.manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    path.write_text(render_viewer(manifest), encoding='utf-8')
    return manifest
