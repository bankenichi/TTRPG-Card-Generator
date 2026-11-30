"""Writes fonts/fontdata.json: what pdf_draw.js and pdf_writer.py need of each bundled font file.

Run it (with fontTools installed) whenever a file in fonts/ changes; the apps themselves never parse fonts.
For each .ttf: its PostScript name, units per em, character -> glyph map, every glyph's advance, the
standard ligatures HarfBuzz forms ('liga', as Chromium applies them), the numbers of its PDF font
descriptor, and the file's SHA-256 (tests/test_pdf_writer.py checks it still matches the file).
"""
import hashlib
import json
from pathlib import Path

from fontTools.ttLib import TTFont

FONTS = Path(__file__).resolve().parent.parent / 'fonts'


def describe(path):
    tt = TTFont(path)
    order = tt.getGlyphOrder()
    index = {name: i for i, name in enumerate(order)}
    cmap = tt.getBestCmap()
    first_code = {}
    for code, name in sorted(cmap.items()):
        first_code.setdefault(name, code)
    ligatures = {}
    if 'GSUB' in tt:
        gsub = tt['GSUB'].table
        for record in gsub.FeatureList.FeatureRecord:
            if record.FeatureTag != 'liga':
                continue
            for lookup in record.Feature.LookupListIndex:
                for table in gsub.LookupList.Lookup[lookup].SubTable:
                    table = getattr(table, 'ExtSubTable', table)
                    for first, items in getattr(table, 'ligatures', {}).items():
                        for ligature in items:
                            codes = [first_code.get(name) for name in (first, *ligature.Component)]
                            if all(codes):
                                ligatures[''.join(map(chr, codes))] = index[ligature.LigGlyph]
    head, hhea, os2, post = tt['head'], tt['hhea'], tt['OS/2'], tt['post']
    scale = 1000 / head.unitsPerEm
    italic = post.italicAngle != 0
    return {
        'name': tt['name'].getDebugName(6),
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'upem': head.unitsPerEm,
        'cmap': {str(code): index[name] for code, name in cmap.items()},
        'widths': [tt['hmtx'][name][0] for name in order],
        'ligatures': ligatures,
        'descriptor': {
            'flags': 32 | (64 if italic else 0),
            'bbox': [round(v * scale) for v in (head.xMin, head.yMin, head.xMax, head.yMax)],
            'italic_angle': post.italicAngle,
            'ascent': round(hhea.ascent * scale), 'descent': round(hhea.descent * scale),
            'cap_height': round(getattr(os2, 'sCapHeight', hhea.ascent) * scale),
            'stem_v': 80,
        },
    }


if __name__ == '__main__':
    data = {path.name: describe(path) for path in sorted(FONTS.glob('*.ttf'))}
    (FONTS / 'fontdata.json').write_text(json.dumps(data, separators=(',', ':'), sort_keys=False), encoding='utf-8', newline='\n')
    print({name: (entry['name'], len(entry['cmap']), entry['ligatures']) for name, entry in data.items()})
