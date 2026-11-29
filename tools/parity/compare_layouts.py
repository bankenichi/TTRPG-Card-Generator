"""Compare each card's state after fitting, as each platform's export engine measured it.

    python compare_layouts.py <desktop layouts dir> <android layouts dir> <report.json>

Both exporters capture every sheet with the same script (pdf_layout.CAPTURE_LAYOUT) after the fit
script has run in their own browser engine: the font sizes chosen, the orientation, the card's
text and one box per line of every piece of text. Line boxes are compared exactly; equal boxes
mean equal line breaks, column breaks and positions. Card parts (1/3, 2/3, ...) are read from titles.
"""
import collections
import json
import re
import sys
from pathlib import Path

desktop, android, report_path = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
d_files, a_files = sorted(desktop.glob('sheet-*.layout.json')), sorted(android.glob('sheet-*.layout.json'))
report = {'desktop_sheets': len(d_files), 'android_sheets': len(a_files), 'cards': 0, 'cards_identical': 0,
          'font_size_differences': 0, 'orientation_differences': 0, 'text_differences': 0, 'line_count_differences': 0,
          'line_box_differences': 0, 'largest_line_box_difference_px': 0.0, 'part_count_differences': 0, 'different': []}
parts = {'desktop': collections.Counter(), 'android': collections.Counter()}
sizes = collections.Counter()
for d_file, a_file in zip(d_files, a_files):
    d_sheet, a_sheet = json.loads(d_file.read_text(encoding='utf-8')), json.loads(a_file.read_text(encoding='utf-8'))
    if len(d_sheet['cards']) != len(a_sheet['cards']):
        report['different'].append({'sheet': d_file.name, 'problem': 'card count differs'})
    for index, (d, a) in enumerate(zip(d_sheet['cards'], a_sheet['cards'])):
        report['cards'] += 1
        for side, card in (('desktop', d), ('android', a)):
            parts[side][re.sub(r'\s+\d+/\d+$', '', ' '.join(card['title'].split()))] += 1
        sizes[d['fit']['body'] if d.get('fit') else None] += 1
        problems = {}
        if d.get('fit') != a.get('fit'):
            report['font_size_differences'] += 1; problems['fit'] = [d.get('fit'), a.get('fit')]
        if d['landscape'] != a['landscape']:
            report['orientation_differences'] += 1; problems['landscape'] = [d['landscape'], a['landscape']]
        if d['text'] != a['text'] or d['title'] != a['title']:
            report['text_differences'] += 1; problems['text'] = True
        if d['bounds'] != a['bounds'] or d['elements'] != a['elements']:
            problems['boxes'] = True
        if len(d['lines']) != len(a['lines']):
            report['line_count_differences'] += 1; problems['lines'] = [len(d['lines']), len(a['lines'])]
        elif d['lines'] != a['lines']:
            worst = max(max(abs(x - y) for x, y in zip(one, two)) for one, two in zip(d['lines'], a['lines']))
            report['line_box_differences'] += 1; problems['line_boxes_px'] = round(worst, 4)
            report['largest_line_box_difference_px'] = max(report['largest_line_box_difference_px'], round(worst, 4))
        if problems:
            if len(report['different']) < 200:
                report['different'].append({'sheet': d_file.name, 'slot': index + 1, 'title': ' '.join(d['title'].split()), **problems})
        else:
            report['cards_identical'] += 1
report['part_count_differences'] = sum(1 for title in set(parts['desktop']) | set(parts['android'])
                                       if parts['desktop'][title] != parts['android'][title])
report['titles'] = len(parts['desktop'])
report['body_sizes_px'] = {str(size): count for size, count in sorted(sizes.items(), key=lambda item: (item[0] is None, item[0]))}
report_path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'different'}, indent=1))
sys.exit(0 if report['cards'] == report['cards_identical'] and len(d_files) == len(a_files) else 1)
