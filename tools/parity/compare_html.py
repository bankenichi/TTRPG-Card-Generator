"""Compare the deck HTML two platforms generated for the same request, sheet file by sheet file.

    python compare_html.py <desktop sheets dir> <android sheets dir> <report.json>

Sheet files are compared byte for byte. For files that differ, the head (styles and scripts) and
each card's markup are compared separately so the report says where the difference is.
"""
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

desktop, android, report_path = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])


def parts(text):
    body = re.search(r'<body>(.*?)(?=<script>|</body>)', text, re.S | re.I)
    head, tail = text[:body.start(1)], text[body.end(1):]
    cards = [c for c in re.split(r'(?=<div class="card-slot">)', body[1]) if c.lstrip().startswith('<div class="card-slot">')]
    return head, cards, tail


def title(card):
    found = re.search(r'<h1 class="title"[^>]*>\s*<span>(.*?)</span>', card, re.S)
    return ' '.join(re.sub(r'<[^>]+>', '', found[1]).split()) if found else '?'


def first_difference(a, b, width=90):
    for index, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return {'offset': index, 'desktop': a[max(0, index - 30):index + width], 'android': b[max(0, index - 30):index + width]}
    return {'offset': min(len(a), len(b)), 'desktop': a[-width:], 'android': b[-width:], 'note': 'one is a prefix of the other'}


d_files, a_files = sorted(desktop.glob('*_sheet_*.html')), sorted(android.glob('*_sheet_*.html'))
report = {'desktop_sheets': len(d_files), 'android_sheets': len(a_files), 'identical_files': 0, 'different_files': 0,
          'head_identical': None, 'tail_identical': None, 'cards_compared': 0, 'cards_different': 0, 'examples': []}
d_titles, a_titles = [], []
for d_file, a_file in zip(d_files, a_files):
    d_bytes, a_bytes = d_file.read_bytes(), a_file.read_bytes()
    d_head, d_cards, d_tail = parts(d_bytes.decode('utf-8'))
    a_head, a_cards, a_tail = parts(a_bytes.decode('utf-8'))
    d_titles += [title(c) for c in d_cards]; a_titles += [title(c) for c in a_cards]
    if d_bytes == a_bytes:
        report['identical_files'] += 1
        report['cards_compared'] += len(d_cards)
        continue
    report['different_files'] += 1
    if report['head_identical'] is None:
        report['head_identical'] = d_head == a_head
        report['tail_identical'] = d_tail == a_tail
        if d_head != a_head:
            report['head_first_difference'] = first_difference(d_head, a_head)
            report['head_diff'] = [line for line in difflib.unified_diff(d_head.splitlines(), a_head.splitlines(), 'desktop', 'android', n=0, lineterm='')
                                   if len(line) < 400][:40]
        if d_tail != a_tail:
            report['tail_first_difference'] = first_difference(d_tail, a_tail)
    for index, (d_card, a_card) in enumerate(zip(d_cards, a_cards)):
        report['cards_compared'] += 1
        if d_card != a_card:
            report['cards_different'] += 1
            if len(report['examples']) < 25:
                report['examples'].append({'file': d_file.name, 'slot': index + 1, 'desktop_title': title(d_card), 'android_title': title(a_card),
                                           **first_difference(d_card, a_card)})
    if len(d_cards) != len(a_cards):
        report.setdefault('card_count_mismatches', []).append({'file': d_file.name, 'desktop': len(d_cards), 'android': len(a_cards)})
report['desktop_cards'], report['android_cards'] = len(d_titles), len(a_titles)
report['titles_identical_in_order'] = d_titles == a_titles
if d_titles != a_titles:
    matcher = difflib.SequenceMatcher(None, d_titles, a_titles, autojunk=False)
    report['title_changes'] = [{'op': op, 'desktop': d_titles[i1:i2][:6], 'android': a_titles[j1:j2][:6], 'desktop_index': i1}
                               for op, i1, i2, j1, j2 in matcher.get_opcodes() if op != 'equal'][:40]
report['desktop_sha256'] = hashlib.sha256(b''.join(f.read_bytes() for f in d_files)).hexdigest()
report['android_sha256'] = hashlib.sha256(b''.join(f.read_bytes() for f in a_files)).hexdigest()
report_path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k not in ('examples', 'head_diff', 'title_changes')}, indent=1, ensure_ascii=False))
sys.exit(0 if report['different_files'] == 0 and len(d_files) == len(a_files) else 1)
