"""List every {@tag ...} in the data whose printed text differs between two versions of clean_tags.

    python tools/tag_rewrites.py <data root> <old parser_utils.py> <out.json>

clean_tags is a pure function, so this table is the complete list of wording
changes a tag-rendering fix can cause. tools/compare_decks.py reads it to
recognise those changes in generated decks.
"""
import collections
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
INNER = re.compile(r'\{[@#]\w+[^{}]*\}')


def load(path):
    spec = importlib.util.spec_from_file_location('old_parser_utils', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.clean_tags


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for child in node:
            yield from strings(child)
    elif isinstance(node, dict):
        for child in node.values():
            yield from strings(child)


def main():
    data, old_path, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    from parser_utils import clean_tags as new
    old = load(old_path)
    seen = collections.Counter()
    for path in sorted(data.rglob('*.json')):
        for text in strings(json.loads(path.read_text(encoding='utf-8'))):
            if '{@' in text or '{#' in text:
                for tag in INNER.findall(text):
                    seen[tag] += 1
    by_tag = collections.defaultdict(lambda: {'tags': 0, 'uses': 0, 'case_only': 0, 'samples': []})
    pairs = {}
    for tag, uses in seen.items():
        before, after = old(tag), new(tag)
        if before == after:
            continue
        name = re.match(r'\{[@#](\w+)', tag)[1]
        entry = by_tag[name]
        entry['tags'] += 1
        entry['uses'] += uses
        entry['case_only'] += before.casefold() == after.casefold()
        if len(entry['samples']) < 12 and before.casefold() != after.casefold():
            entry['samples'].append([tag, before, after])
        pairs[re.sub(r'<[^>]+>', '', before).strip() + '\u0000' + re.sub(r'<[^>]+>', '', after).strip()] = name
    report = {'distinct_tags': len(seen), 'tag_uses': sum(seen.values()),
              'changed': dict(sorted(by_tag.items(), key=lambda item: -item[1]['uses'])), 'pairs': pairs}
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    for name, entry in report['changed'].items():
        print(f"{name:22s} {entry['tags']:6d} tags {entry['uses']:7d} uses  case-only {entry['case_only']:6d}",
              entry['samples'][:2])


if __name__ == '__main__':
    main()
