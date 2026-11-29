"""Account for every difference between two generated decks, item by item.

    python tools/compare_decks.py <before.html> <after.html> <report.json> [--strict]

Cards are grouped into items by their part numbers. Item order must be the
same in both decks. For each item the rules text of all its cards is joined
and compared word by word; table header rows (which repeat when a table is
divided) and table captions are compared separately. Every textual difference
must match a named, intended change or it is reported as unexplained. With
--strict no change of wording is accepted at all: use it to compare two builds
that should differ in layout only.
"""
import collections
import difflib
import hashlib
import html
import json
import re
import sys
from pathlib import Path

TITLE = re.compile(r'<h1 class="title"[^>]*>\s*<span>(.*?)</span>', re.S)
PART = re.compile(r'^(.*) (\d+)/(\d+)$')
CAPTION = re.compile(r'<div class="card-nested" style="margin-top: 6px;">(.*?)</div>', re.S)
THEAD = re.compile(r'<thead>.*?</thead>', re.S)
ABILITY = r'(?:Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)'
LABEL = r'(?:(?:First |Second |Third |Fourth |Fifth )?Failure:|Success:|Failure or Success:|Trigger:|Response:|Hit or Miss:|Miss:|Failure by \d+ or More:)'

# (name, what the old deck printed, what the new deck prints). Either side may be empty.
RULES = [
    ('2024 attack roll label ({@atkr})', r'(?:m|r|m,r|r,m)', r'(?:Melee|Ranged|Melee or Ranged|Ranged or Melee) Attack Roll:'),
    ('2024 saving throw label ({@actSave})', r'(?:str|dex|con|int|wis|cha)', ABILITY + r' Saving Throw:'),
    ('2024 saving throw label ({@actSave})', r'(?:str|dex|con|int|wis|cha)(?: DC \d+,?)?', ABILITY + r' Saving Throw:(?: DC \d+,?)?'),
    ('2024 outcome label ({@actSaveFail} and similar)', r'\d*', LABEL),
    ('2024 outcome label ({@actSaveFail} and similar)', r'd', r'Response:'),
    ('spell save DC named ({@dcYourSpellSave})', r'', r'your spell save DC,?'),
    ('spell attack modifier named ({@hitYourSpellAttack})', r'', r'your spell attack modifier,?'),
    ('lair XP no longer invents a lair CR', r'or \d+ in lair', r''),
    ('summoned creature proficiency bonus (pbNote)', r'\+\d+\)', r'.*\)'),
    ('missing challenge rating prints a dash', r'None \(XP 0; PB \+2\)', '—'),
    ('missing challenge rating prints a dash', r'CR None', 'CR —'),
    ('percent chance ({@chance})', r'', r'percent'),
    ('skill bonus ({@skillCheck})', r'[a-z ]+ \d+,?', r'\+\d+,?'),
    ('recharge without a range ({@recharge})', r'\(?Recharge\)?:?', r'\(?Recharge 6\)?:?'),
    ('2024 outcome label ({@actSaveFail} and similar)', r'd(?:str|dex|con|int|wis|cha)', r'Response: ' + ABILITY + r' Saving Throw:'),
    ('missing challenge rating prints a dash', r'None', '—'),
]
# Insertions with nothing removed: text the old renderer dropped.
ADDED = [
    ('table caption printed', 'caption'),
]


def squash(markup):
    return html.unescape(re.sub(r'<[^>]+>', ' ', markup))


def words(markup):
    # "Hit:12" and "Hit: 12" are the same words.
    text = re.sub(r'(Hit:|Miss:)(?=\S)', r'\1 ', squash(markup))
    # The old splitter could leave a space before punctuation ("Prone .").
    return re.sub(r'\s+(?=[,.;:)\]])', '', text).split()


def read(path):
    text = Path(path).read_text(encoding='utf-8')
    cards = []
    for block in text.split('<div class="card-slot">')[1:]:
        block = block[:block.rfind('</div>', 0, block.find('<script>') if '<script>' in block else len(block)) + 6]
        title = TITLE.search(block)[1]
        start, end = block.index('<div class="content-wrapper">'), block.index('<div class="card-footer">')
        body = block[start:end]
        part = PART.match(html.unescape(title))
        cards.append({'title': html.unescape(title), 'name': part[1] if part else html.unescape(title),
                      'part': int(part[2]) if part else 1, 'parts': int(part[3]) if part else 1,
                      'sha': hashlib.sha256(block.encode('utf-8')).hexdigest(),
                      'landscape': 'class="card landscape"' in block,
                      'captions': [' '.join(squash(c).split()) for c in CAPTION.findall(body)],
                      'heads': [' '.join(squash(h).split()) for h in THEAD.findall(body)],
                      'body': words(CAPTION.sub(' ', THEAD.sub(' ', body))),
                      'frame': ' '.join(squash(block[:start].replace(title, '')).split()) + ' | '
                               + ' '.join(squash(block[end:]).split())})
        cards[-1]['frame'] = ' '.join(squash(TITLE.sub('', block[:start], count=1)).split()) + ' | ' + ' '.join(squash(block[end:]).split())
    items, current = [], None
    for card in cards:
        if current is None or card['part'] == 1 or card['name'] != current['name'] or card['part'] != len(current['cards']) + 1:
            current = {'name': card['name'], 'cards': []}
            items.append(current)
        current['cards'].append(card)
    return cards, items


STRICT = '--strict' in sys.argv
# Output of tools/tag_rewrites.py: every tag whose printed text was changed on purpose.
EDGE = '()[]{}.,;:!?"' + "'" + '“”‘’'
REWRITES = {}
if '--rewrites' in sys.argv:
    for pair, tag in json.loads(Path(sys.argv[sys.argv.index('--rewrites') + 1]).read_text(encoding='utf-8'))['pairs'].items():
        REWRITES[tuple(' '.join(side.split()).strip(EDGE).casefold() for side in pair.split('\u0000'))] = tag


def explain(removed, added, captions):
    removed, added = ' '.join(removed), ' '.join(added)
    if STRICT:
        return None
    if removed.casefold() == added.casefold():
        return 'name capitalisation (Smith\'s Tools, Zone of Truth)'
    for name, old, new in RULES:
        if re.fullmatch(old, removed) and re.fullmatch(new, added):
            return name
        if re.fullmatch(old, removed.strip(EDGE)) and re.fullmatch(new, added.strip(EDGE)):
            return name
    tag = REWRITES.get((removed.strip(EDGE).casefold(), added.strip(EDGE).casefold()))
    if tag:
        return 'tag prints its display text or name ({@%s})' % tag
    if not removed and added in captions:
        return 'table caption printed'
    for phrase, name in (('your spell save DC', 'spell save DC named ({@dcYourSpellSave})'),
                         ('your spell attack modifier', 'spell attack modifier named ({@hitYourSpellAttack})'),
                         ('percent', 'percent chance ({@chance})')):
        if removed and added in (removed[:-1] + ' ' + phrase + removed[-1], removed + ' ' + phrase):
            return name
    return None


DROPPED = 'text the old renderer dropped (list sub-items, option names, table cells, attributions)'


def explain_run(a, b, i1, i2, j1, j2, captions, depth=0):
    """Reasons for replacing a[i1:i2] with b[j1:j2], or None if any part is unexplained."""
    reason = explain(a[i1:i2], b[j1:j2], captions)
    if reason:
        return {reason}
    if not STRICT:
        # A reworded name shares words with the old one, so the edit may cover
        # only part of it: look for a known rewrite with some context added.
        for left in range(0, 7):
            for right in range(0, 5):
                if left + right and i1 - left >= 0 and j1 - left >= 0:
                    tag = REWRITES.get((' '.join(a[i1 - left:i2 + right]).strip(EDGE).casefold(),
                                        ' '.join(b[j1 - left:j2 + right]).strip(EDGE).casefold()))
                    if tag:
                        return {'tag prints its display text or name ({@%s})' % tag}
        if i1 == i2 and j2 > j1:
            added = ' '.join(b[j1:j2]).casefold()
            if j2 - j1 < 5 or added not in ' '.join(a).casefold():
                return {DROPPED}
    if depth < 2 and (i2 - i1) + (j2 - j1) <= 40:
        for k in range(i1, i2 + 1):
            for m in range(j1, j2 + 1):
                if (k, m) in ((i1, j1), (i2, j2)):
                    continue
                head = explain_run(a, b, i1, k, j1, m, captions, depth + 1) if (k > i1 or m > j1) else set()
                if head is None:
                    continue
                tail = explain_run(a, b, k, i2, m, j2, captions, depth + 1) if (k < i2 or m < j2) else set()
                if tail is not None:
                    return head | tail
    return None


def main():
    before_cards, before = read(sys.argv[1])
    after_cards, after = read(sys.argv[2])
    report = {'before': {'cards': len(before_cards), 'items': len(before)},
              'after': {'cards': len(after_cards), 'items': len(after)}}
    if [item['name'] for item in before] != [item['name'] for item in after]:
        names_a, names_b = [i['name'] for i in before], [i['name'] for i in after]
        first = next((n for n, (x, y) in enumerate(zip(names_a, names_b)) if x != y), min(len(names_a), len(names_b)))
        raise SystemExit(f'Item order differs at item {first}: {names_a[first:first + 3]} / {names_b[first:first + 3]}')
    report['item_order_unchanged'] = True
    old_hashes = collections.Counter(card['sha'] for card in before_cards)
    report['byte_identical_cards'] = sum(1 for card in after_cards if old_hashes[card['sha']])
    text_changes, layout, unexplained, frames = collections.Counter(), collections.Counter(), [], collections.Counter()
    samples = {}
    part_delta = collections.Counter()
    for old, new in zip(before, after):
        a = [w for card in old['cards'] for w in card['body']]
        b = [w for card in new['cards'] for w in card['body']]
        captions = {c for card in new['cards'] for c in card['captions']}
        reasons = set()
        if a != b and [w.casefold() for w in a] == [w.casefold() for w in b] and not STRICT:
            reasons.add("name capitalisation (Smith's Tools, Zone of Truth)")
        elif a != b:
            folded = (a, b) if STRICT else ([w.casefold() for w in a], [w.casefold() for w in b])
            if not STRICT:
                reasons.update(["name capitalisation (Smith's Tools, Zone of Truth)"] if any(
                    x != y for x, y in zip(sorted(a), sorted(b))) and sorted(folded[0]) == sorted(folded[1]) else [])
            changes = [op for op in difflib.SequenceMatcher(None, folded[0], folded[1], autojunk=False).get_opcodes()
                       if op[0] != 'equal']
            # A reworded name may share words with the old one: judge nearby edits together first.
            groups = []
            for op in changes:
                if groups and op[1] - groups[-1][-1][2] <= 3:
                    groups[-1].append(op)
                else:
                    groups.append([op])
            for group in groups:
                i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
                found = explain_run(a, b, i1, i2, j1, j2, captions)
                if found is None and len(group) > 1:
                    parts = [explain_run(a, b, op[1], op[2], op[3], op[4], captions) for op in group]
                    found = set().union(*parts) if all(part is not None for part in parts) else None
                if found is not None:
                    reasons.update(found)
                    for reason in found:
                        samples.setdefault(reason, {'item': old['name'], 'old': ' '.join(a[max(0, i1 - 3):i2 + 3]),
                                                    'new': ' '.join(b[max(0, j1 - 3):j2 + 3])})
                else:
                    unexplained.append({'item': old['name'], 'old': ' '.join(a[max(0, i1 - 4):i2 + 4]),
                                        'new': ' '.join(b[max(0, j1 - 4):j2 + 4]),
                                        'removed': ' '.join(a[i1:i2]), 'added': ' '.join(b[j1:j2])})
                    reasons.add('UNEXPLAINED')
        old_caps = collections.Counter(c for card in old['cards'] for c in card['captions'])
        new_caps = collections.Counter(c for card in new['cards'] for c in card['captions'])
        if set(new_caps) - set(old_caps):
            reasons.add('table caption printed')
        if any(count > 1 for count in new_caps.values()) and not any(count > 1 for count in old_caps.values()):
            unexplained.append({'item': old['name'], 'old': '', 'new': '', 'removed': '',
                                'added': 'caption repeated: ' + str([c for c, n in new_caps.items() if n > 1])})
            reasons.add('UNEXPLAINED')
        old_heads = {h for card in old['cards'] for h in card['heads']}
        new_heads = {h for card in new['cards'] for h in card['heads']}
        if {h.casefold() for h in old_heads} != {h.casefold() for h in new_heads}:
            unexplained.append({'item': old['name'], 'old': str(sorted(old_heads))[:200], 'new': str(sorted(new_heads))[:200],
                                'removed': 'table headers differ', 'added': ''})
            reasons.add('UNEXPLAINED')
        if old['cards'][0]['frame'] != new['cards'][0]['frame']:
            fa, fb = old['cards'][0]['frame'].split(), new['cards'][0]['frame'].split()
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, fa, fb, autojunk=False).get_opcodes():
                if tag != 'equal':
                    reason = explain(fa[i1:i2], fb[j1:j2], set())
                    frames[reason or 'UNEXPLAINED frame: ' + ' '.join(fa[i1:i2]) + ' -> ' + ' '.join(fb[j1:j2])] += 1
        for reason in reasons:
            text_changes[reason] += 1
        delta = len(new['cards']) - len(old['cards'])
        part_delta[delta] += 1
        same_cards = [c['sha'] for c in old['cards']] == [c['sha'] for c in new['cards']]
        if same_cards:
            kind = 'unchanged'
        elif delta:
            kind = 'split over more cards for the readable size' if delta > 0 else 'fits fewer cards'
        elif old['cards'][0]['landscape'] != new['cards'][0]['landscape']:
            kind = 'orientation changed, same card count'
        else:
            kind = 'same cards, new column markup or wording'
        layout[kind + (' + wording fixes' if reasons and not same_cards else '')] += 1
    report.update(items_by_change=dict(layout.most_common()),
                  items_by_card_count_change={str(k): v for k, v in sorted(part_delta.items())},
                  items_with_text_change_by_reason=dict(text_changes.most_common()),
                  header_and_footer_changes=dict(frames.most_common()),
                  samples=samples, unexplained_count=len(unexplained), unexplained=unexplained[:200])
    Path(sys.argv[3]).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('samples', 'unexplained')}, ensure_ascii=False, indent=1))
    reasons = collections.Counter((u['removed'][:60], u['added'][:60]) for u in unexplained)
    for (removed, added), count in reasons.most_common(40):
        print(count, repr(removed), '->', repr(added))


if __name__ == '__main__':
    main()
