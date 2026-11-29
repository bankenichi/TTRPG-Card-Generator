"""Measure fitted card layout quality for every sheet of a generated deck.

Uses the PDF exporter's own Chromium setup (816x1056 viewport, bundled fonts,
PRINT_SHEET_CSS, the deck's fit script) and its CHECK_OVERFLOW definition.

    python tools/renderer_metrics.py measure <deck.html> <out.json> [--workers N] [--ideal] [--scale F]
    python tools/renderer_metrics.py summary <out.json> [<other.json> ...]
    python tools/renderer_metrics.py orientation <out.json> [<other.json> ...]

Per card it records the fitted body font, the height available to the content,
the height each column actually uses, and whether the exporter would refuse it.
With --ideal it also reflows every explicit two-column card as browser-balanced
columns and records the largest font that would then fit.
"""
import argparse
import collections
import json
import multiprocessing
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIT = """async()=>{await document.fonts.ready;
  if(window.fitCards)await window.fitCards(); else if(typeof window.onload==='function')window.onload();}"""

MEASURE = r"""() => [...document.querySelectorAll('.card')].map(card => {
  const old = card.style.transform; card.style.transform = 'none';
  const wrapper = card.querySelector('.content-wrapper'), inner = card.querySelector('.content-inner');
  const wb = wrapper.getBoundingClientRect(), style = getComputedStyle(inner);
  const flex = style.display === 'flex' && inner.children.length === 2;
  const multicol = !flex && style.columnCount !== 'auto';
  const leaves = [...inner.querySelectorAll('p,table,tr,li,.card-nested,div')].filter(e =>
    e.tagName !== 'DIV' || e.matches('.card-nested') ||
    ![...e.children].some(child => child.matches('div,p,table,ul,ol,li')));
  const rects = leaves.filter(e => e.tagName !== 'TABLE').flatMap(e => [...e.getClientRects()]).filter(r => r.width && r.height);
  const middle = wb.left + wb.width / 2, round = n => Math.round(n * 100) / 100;
  const extent = list => list.length ? round(Math.max(...list.map(r => r.bottom)) - wb.top) : 0;
  const used = (flex || multicol)
    ? [extent(rects.filter(r => r.left < middle)), extent(rects.filter(r => r.left >= middle))]
    : [extent(rects)];
  const slack = 1.5 * (parseFloat(getComputedStyle(document.documentElement).zoom) || 1);
  const outside = r => r.left < wb.left - slack || r.right > wb.right + slack || r.top < wb.top - slack || r.bottom > wb.bottom + slack;
  const blocks = [...inner.querySelectorAll('p,table,li,.card-nested,div')].filter(e =>
    e.tagName !== 'DIV' || e.matches('.card-nested') ||
    ![...e.children].some(child => child.matches('div,p,table,ul,ol,li')));
  const overflow = blocks.some(e => outside(e.getBoundingClientRect()) || e.scrollWidth > e.clientWidth + 1) ||
    [...card.querySelectorAll('.header,.title,.meta,.card-footer')].some(e => e.scrollWidth > e.clientWidth + 1);
  const result = {title: card.querySelector('.title span').textContent.split(/\s+/).join(' ').trim(),
    landscape: card.classList.contains('landscape'), mode: flex ? 'flex2' : multicol ? 'multicol' : 'single',
    font: parseFloat(style.fontSize), avail: round(wb.height), width: round(wb.width), used, overflow,
    chars: inner.innerText.replace(/\s+/g, ' ').length, tables: inner.querySelectorAll('table').length,
    table_font: Math.min(...[...inner.querySelectorAll('td,th')].map(c => parseFloat(getComputedStyle(c).fontSize)), 999),
    title_font: parseFloat(getComputedStyle(card.querySelector('.title')).fontSize),
    meta_font: parseFloat(getComputedStyle(card.querySelector('.meta')).fontSize),
    footer_font: parseFloat(getComputedStyle(card.querySelector('.card-footer')).fontSize),
    heading_font: Math.min(...[...inner.querySelectorAll('.card-strong')].map(c => parseFloat(getComputedStyle(c).fontSize)), 999)};
  card.style.transform = old; return result;
})"""

# Reflow explicit two-column cards as browser-balanced CSS columns.
IDEALIZE = r"""() => document.querySelectorAll('.card').forEach(card => {
  const inner = card.querySelector('.content-inner');
  if (getComputedStyle(inner).display !== 'flex' || inner.children.length !== 2) return;
  const blocks = [...inner.children].flatMap(column => [...column.childNodes]);
  inner.replaceChildren(...blocks);
  inner.style.display = 'block'; inner.style.columnCount = '2'; inner.style.columnGap = '20px';
})"""

FONTS = "() => [...document.querySelectorAll('.card')].map(c => parseFloat(getComputedStyle(c.querySelector('.content-inner')).fontSize))"


def _measure_range(args):
    deck, first, last, ideal, scale, zoom = args
    import pdf_export  # noqa: F401  (selects the bundled Chromium)
    from deck_output import split_document
    from pdf_layout import CHECK_OVERFLOW, PRINT_SHEET_CSS
    from render_assets import font_css
    from playwright.sync_api import sync_playwright
    head, sheets, tail = split_document(Path(deck).read_text(encoding='utf-8'))
    fonts = font_css()
    output = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chromium', headless=True)
        page = browser.new_context(viewport={'width': 816, 'height': 1056}, device_scale_factor=scale).new_page()
        page.route('**/*', lambda route: route.fulfill(status=200, content_type='text/css', body=fonts)
                   if route.request.url.startswith('https://fonts.googleapis.com/') else route.abort())
        page.emulate_media(media='screen')
        for index in range(first, last):
            page.set_content(head + sheets[index] + tail, wait_until='load', timeout=120000)
            page.add_style_tag(content=PRINT_SHEET_CSS + ('html{zoom:%d}' % zoom if zoom > 1 else ''))
            page.evaluate(FIT)
            cards = page.evaluate(MEASURE)
            refused = page.evaluate(CHECK_OVERFLOW)
            if len(refused) != sum(card['overflow'] for card in cards):
                raise RuntimeError(f'Sheet {index + 1}: harness overflow check disagrees with the exporter')
            if ideal and any(card['mode'] == 'flex2' for card in cards):
                page.evaluate(IDEALIZE)
                page.evaluate(FIT)
                for card, font in zip(cards, page.evaluate(FONTS), strict=True):
                    if card['mode'] == 'flex2':
                        card['ideal_font'] = font
            for position, card in enumerate(cards):
                card.update(sheet=index + 1, slot=position)
            output.extend(cards)
        browser.close()
    return output


def measure(deck, out, workers, ideal, scale, zoom=1):
    from deck_output import split_document
    count = len(split_document(Path(deck).read_text(encoding='utf-8'))[1])
    step = max(1, -(-count // (workers * 4)))
    jobs = [(str(deck), start, min(start + step, count), ideal, scale, zoom) for start in range(0, count, step)]
    started = time.monotonic()
    with multiprocessing.Pool(workers) as pool:
        cards = [card for part in pool.map(_measure_range, jobs, chunksize=1) for card in part]
    Path(out).write_text(json.dumps({'deck': str(deck), 'device_scale_factor': scale, 'layout_zoom': zoom, 'sheets': count, 'cards': cards}), encoding='utf-8')
    print(f'{len(cards)} cards on {count} sheets measured in {time.monotonic() - started:.0f}s')


def item_name(title):
    return re.sub(r' \d+/\d+$', '', title)


def percentiles(values, points=(5, 25, 50, 75, 95)):
    values = sorted(values)
    if not values:
        return {}
    return {f'p{p}': round(values[min(len(values) - 1, int(len(values) * p / 100))], 3) for p in points}


def summarize(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    cards = data['cards']
    fonts = collections.Counter()
    for card in cards:
        size = card['font']
        fonts['>=10' if size >= 10 else '8-9.75' if size >= 8 else '7-7.75' if size >= 7 else
              '6-6.75' if size >= 6 else '5-5.75' if size >= 5 else '<5'] += 1
    two = [c for c in cards if len(c['used']) == 2]
    # Column imbalance: height difference relative to the height available.
    gaps = [abs(c['used'][0] - c['used'][1]) / c['avail'] for c in two]
    # Fill: the fullest column (or the single column) relative to the height available.
    fill = [max(c['used']) / c['avail'] for c in cards]
    parts = collections.defaultdict(list)
    previous = None
    for index, card in enumerate(cards):
        name = item_name(card['title'])
        if name != card['title'] and previous is not None and item_name(cards[previous[-1]]['title']) == name \
                and not card['title'].endswith(' 1/' + card['title'].rsplit('/', 1)[-1]):
            previous.append(index)
        else:
            previous = [index]
            parts[len(parts)] = previous
    multi = [group for group in parts.values() if len(group) > 1]
    last_fill = [sum(cards[g[-1]]['used']) / (len(cards[g[-1]]['used']) * cards[g[-1]]['avail']) for g in multi]
    spread = [max(cards[i]['font'] for i in g) - min(cards[i]['font'] for i in g) for g in multi]
    report = {
        'cards': len(cards), 'sheets': data['sheets'], 'items': len(parts),
        'overflowing_cards': sum(c['overflow'] for c in cards),
        'layout': dict(collections.Counter(('landscape ' if c['landscape'] else 'portrait ') + c['mode'] for c in cards)),
        'font_px': dict(sorted(fonts.items())),
        'font_px_percentiles': percentiles([c['font'] for c in cards]),
        'font_px_mean': round(statistics.mean(c['font'] for c in cards), 3),
        'smallest_px': {name: round(min([c[key] for c in cards if c.get(key, 999) < 900], default=0), 3)
                        for name, key in (('body', 'font'), ('table cells', 'table_font'), ('headings in the text', 'heading_font'),
                                          ('title', 'title_font'), ('type and source line', 'meta_font'),
                                          ('footer', 'footer_font'))},
        'largest_px': {name: round(max([c[key] for c in cards if c.get(key, 999) < 900], default=0), 3)
                       for name, key in (('body', 'font'), ('table cells', 'table_font'), ('headings in the text', 'heading_font'),
                                         ('title', 'title_font'), ('type and source line', 'meta_font'),
                                         ('footer', 'footer_font'))},
        'cards_below_6px': sum(c['font'] < 6 for c in cards),
        'cards_below_6.5px': sum(c['font'] < 6.5 for c in cards),
        'cards_below_7px': sum(c['font'] < 7 for c in cards),
        'two_column_cards': len(two),
        'column_gap_over_available': percentiles(gaps, (50, 75, 90, 95, 99)),
        'two_column_cards_gap_over_25pct': sum(g > 0.25 for g in gaps),
        'two_column_cards_gap_over_50pct': sum(g > 0.5 for g in gaps),
        'fill_percentiles': percentiles(fill),
        'cards_under_half_full_below_max_font': sum(f < 0.5 and c['font'] < 11.5 for f, c in zip(fill, cards)),
        'split_items': len(multi),
        'split_items_last_part_under_25pct_full': sum(f < 0.25 for f in last_fill),
        'split_items_last_part_under_50pct_full': sum(f < 0.5 for f in last_fill),
        'split_items_font_spread_over_1px': sum(s > 1 for s in spread),
        'split_items_font_spread_over_2px': sum(s > 2 for s in spread),
    }
    ideal = [c for c in cards if 'ideal_font' in c]
    if ideal:
        loss = [c['ideal_font'] - c['font'] for c in ideal]
        report['explicit_two_column_cards'] = len(ideal)
        report['font_lost_to_imbalance_px'] = percentiles(loss, (50, 75, 90, 95, 99))
        report['cards_losing_over_0.5px_to_imbalance'] = sum(x > 0.5 for x in loss)
        report['cards_losing_over_1px_to_imbalance'] = sum(x > 1 for x in loss)
    return report


def orientation(path):
    """Card counts and fitted sizes per orientation, and the largest landscape cards."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    cards = data['cards']
    kinds = {'portrait': [c for c in cards if not c['landscape']],
             'landscape, two columns': [c for c in cards if c['landscape'] and len(c['used']) == 2],
             'landscape, one column': [c for c in cards if c['landscape'] and len(c['used']) == 1]}
    report = {'cards': len(cards), 'sheets': data['sheets']}
    for name, group in kinds.items():
        fonts = [c['font'] for c in group]
        report[name] = {'cards': len(group), 'mean_px': round(statistics.mean(fonts), 2) if fonts else None,
                        **percentiles(fonts, (5, 25, 50, 75, 95)),
                        '7-7.75px': sum(f < 8 for f in fonts), '8-8.25px': sum(8 <= f < 8.5 for f in fonts),
                        '8.5-9.75px': sum(8.5 <= f < 10 for f in fonts), '10px or more': sum(f >= 10 for f in fonts)}
    landscape = sorted((c for c in cards if c['landscape']), key=lambda c: -c['font'])
    split = [c for c in landscape if re.search(r' \d+/\d+$', c['title'])]
    report['landscape cards at 10px or more'] = sum(c['font'] >= 10 for c in landscape)
    report['of those, parts of a split item'] = sum(c['font'] >= 10 for c in split)
    report['largest landscape cards'] = [[c['title'], c['font']] for c in landscape[:12]]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    m = sub.add_parser('measure')
    m.add_argument('deck', type=Path); m.add_argument('out', type=Path)
    m.add_argument('--workers', type=int, default=6); m.add_argument('--ideal', action='store_true')
    m.add_argument('--zoom', type=int, default=1, help='Layout zoom; the exporter lays sheets out at 8 for exact letter spacing')
    m.add_argument('--scale', type=float, default=300 / 96, help='Device scale factor; the exporter prints at 300/96')
    s = sub.add_parser('summary'); s.add_argument('reports', type=Path, nargs='+')
    o = sub.add_parser('orientation'); o.add_argument('reports', type=Path, nargs='+')
    args = parser.parse_args()
    if args.command == 'orientation':
        for path in args.reports:
            print(path); print(json.dumps(orientation(path), indent=1))
        return
    if args.command == 'measure':
        measure(args.deck, args.out, args.workers, args.ideal, args.scale, args.zoom)
    else:
        for path in args.reports:
            print(path); print(json.dumps(summarize(path), indent=1))


if __name__ == '__main__':
    main()
