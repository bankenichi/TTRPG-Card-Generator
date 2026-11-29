"""Inventory what the parsing layer does with every entry type and {@tag}.

    python tools/parsing_inventory.py <data root> <out.json> [--catalog <workbench-catalog.json>]

Runs every catalogued dataset through the engine exactly as a deck would, then
for each item that becomes a card:

* counts every entry `type` and every `{@tag}` in its entries;
* checks that each piece of source text reaches the card: a string that the
  rendered card does not contain is reported as dropped, with the chain of
  entry types that led to it;
* reports markup that leaks into the card (braces, `@tag`, Python dict text).
"""
import argparse
import collections
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TAG = re.compile(r'\{[@#](\w+)')
TEXT_KEYS = ('entries', 'entry', 'items', 'rows', 'colLabels', 'name', 'caption', 'text', 'by', 'from',
             'headerEntries', 'footerEntries', 'tables', 'row', 'attributes', 'href', 'title', 'blocks')


def squash(text):
    return re.sub(r'[\s ]+', '', re.sub(r'<[^>]+>', '', text)).casefold()


def walk(node, path, out):
    """Yield (path of types, key, string) for every string an entry carries."""
    if isinstance(node, str):
        out.append((path, node))
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        return
    elif isinstance(node, list):
        for child in node:
            walk(child, path, out)
    elif isinstance(node, dict):
        kind = node.get('type', 'object' if 'entries' not in node else 'entries')
        here = path + (kind,)
        for key in TEXT_KEYS:
            if key in node and key not in ('href',):
                value = node[key]
                if key in ('name', 'caption', 'by', 'from', 'title') and isinstance(value, str):
                    out.append((here + ('.' + key,), value))
                elif key not in ('name', 'caption', 'by', 'from', 'title'):
                    walk(value, here + ('.' + key,) if key not in ('entries', 'items') else here, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('data', type=Path); parser.add_argument('out', type=Path)
    parser.add_argument('--catalog', type=Path, default=ROOT / 'datasets.json')
    args = parser.parse_args()
    data = args.data.resolve()
    import card_engine as engine
    from parser_utils import clean_tags

    def remap(value):
        if isinstance(value, list):
            return [remap(v) for v in value]
        for prefix in ('generators/data/', 'generators/rpg_data/'):
            if value.startswith(prefix):
                return str(data / value[len(prefix):])
        return value

    requests = []
    for name, entry in json.loads(args.catalog.read_text(encoding='utf8')).items():
        for key in ('file', 'playtestFile'):
            files = remap(entry.get(key)) if entry.get(key) else None
            if not files:
                continue
            files = files if isinstance(files, list) else [files]
            if all(Path(f).is_file() for f in files):
                requests.append((name, files))

    types, tags, tag_samples = collections.Counter(), collections.Counter(), {}
    dropped, dropped_samples = collections.Counter(), {}
    leaks, leak_samples = collections.Counter(), {}
    seen = {'items': 0, 'strings': 0}
    current = {}
    original = engine.card_layout.plan_item

    def spy(item, entries, footer_rows, readable=None):
        raw = item.get('entries', [])
        rendered = ''.join(engine.parse_entry_to_html(entry) for entry in entries)
        plain = squash(rendered)
        strings = []
        walk(raw, (), strings)
        seen['items'] += 1

        def count_types(node):
            if isinstance(node, list):
                for child in node:
                    count_types(child)
            elif isinstance(node, dict):
                types[node.get('type', '(none)')] += 1
                for value in node.values():
                    count_types(value)
        count_types(raw)
        for path, text in strings:
            seen['strings'] += 1
            for tag in TAG.findall(text):
                tags[tag] += 1
                tag_samples.setdefault(tag, text[:160])
            cleaned = squash(clean_tags(text))
            if cleaned and cleaned not in plain:
                key = ' > '.join(path)
                dropped[key] += 1
                dropped_samples.setdefault(key, [current['name'], item.get('name'), text[:200]])
        visible = re.sub(r'<[^>]+>', '', rendered)
        for label, pattern in (('brace', r'[{}]'), ('at-tag', r'@\w+'), ('python dict', r"\{'|': '|\[\{|None\b"),
                               ('empty parentheses', r'\(\s*\)'), ('double space before punctuation', r'\s[,.;:](?=\s|$)')):
            found = re.search(pattern, visible)
            if found:
                leaks[label] += 1
                leak_samples.setdefault(label, [])
                if len(leak_samples[label]) < 8:
                    leak_samples[label].append([current['name'], item.get('name'), visible[max(0, found.start() - 80):found.end() + 60]])
        return original(item, entries, footer_rows, readable)

    engine.card_layout.plan_item = spy
    output = os.path.join(tempfile.gettempdir(), 'parsing-inventory.html')
    for name, files in requests:
        current['name'] = name
        engine.generate_html({'datasets': [{'file': files, 'filters': {}}]}, output)
    report = {'data': str(data), 'items': seen['items'], 'strings': seen['strings'],
              'entry_types': dict(types.most_common()),
              'tags': {tag: {'count': count, 'sample': tag_samples[tag], 'renders_as': clean_tags(tag_samples[tag])}
                       for tag, count in tags.most_common()},
              'dropped_text': {key: {'count': count, 'sample': dropped_samples[key]} for key, count in dropped.most_common()},
              'leaks': {key: {'count': count, 'samples': leak_samples[key]} for key, count in leaks.most_common()}}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf8')
    print(json.dumps({'items': report['items'], 'strings': report['strings'], 'entry_types': len(types), 'tags': len(tags),
                      'dropped_strings': sum(dropped.values()), 'leaks': dict(leaks)}, indent=1))


if __name__ == '__main__':
    main()
