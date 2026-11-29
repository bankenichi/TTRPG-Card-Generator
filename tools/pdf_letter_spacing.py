"""Measure letter spacing in an exported PDF against the font's design advances.

    python tools/pdf_letter_spacing.py <deck.pdf> [--pages N] [--worst K]

For every pair of neighbouring letters inside a word, the distance between
their origins in the PDF is compared with the first letter's advance width in
the bundled Open Sans face at that size. Zero means the letters sit exactly
where the font's designer put them; kerning pairs account for small outliers.
Development tool: needs PyMuPDF.
"""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import font_metrics


def face(name, flags):
    name = name.lower()
    if 'bold' in name or flags & 16:
        return font_metrics.BOLD
    if 'italic' in name or flags & 2:
        return font_metrics.ITALIC
    return font_metrics.REGULAR


def measure(path, pages=None, worst=0):
    import fitz
    errors, examples = [], []
    document = fitz.open(path)
    for number in range(min(len(document), pages or len(document))):
        for block in document[number].get_text('rawdict')['blocks']:
            for line in block.get('lines', []):
                dx, dy = line['dir']
                for span in line['spans']:
                    table, size, chars = face(span['font'], span['flags']), span['size'], span['chars']
                    for first, second in zip(chars, chars[1:]):
                        a, b = first['c'], second['c']
                        if a.isspace() or b.isspace() or a not in table:
                            continue
                        step = (second['origin'][0] - first['origin'][0]) * dx + (second['origin'][1] - first['origin'][1]) * dy
                        error = step - table[a] * size / font_metrics.UNITS_PER_EM
                        if abs(error) > size:  # a line break or a jump, not a letter pair
                            continue
                        errors.append(error)
                        if worst:
                            examples.append((abs(error), round(error, 3), a + b, round(size, 2), number + 1))
    errors.sort()
    if not errors:
        return {'pairs': 0}

    def at(share):
        return round(errors[min(len(errors) - 1, int(len(errors) * share))], 3)
    report = {'pdf': str(path), 'pages': min(len(document), pages or len(document)), 'pairs': len(errors),
              'error_pt': {'p1': at(0.01), 'p5': at(0.05), 'p50': at(0.5), 'p95': at(0.95), 'p99': at(0.99)},
              'mean_absolute_error_pt': round(sum(map(abs, errors)) / len(errors), 4),
              'root_mean_square_pt': round(math.sqrt(sum(e * e for e in errors) / len(errors)), 4),
              'pairs_off_by_over_0.2pt': round(sum(abs(e) > 0.2 for e in errors) / len(errors), 4)}
    if worst:
        report['worst'] = [list(e[1:]) for e in sorted(examples, reverse=True)[:worst]]
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--pages', type=int)
    parser.add_argument('--worst', type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(measure(args.pdf, args.pages, args.worst), indent=1))
