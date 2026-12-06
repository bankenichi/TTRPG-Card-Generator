"""Fits fit_guess.json: the weights of the fit's first-guess model (fit_guess.js), on the whole installed library.

    python tools/fit_guess_model.py            # survey the library and write fit_guess.json
    python tools/fit_guess_model.py --check    # survey it and report how well the current fit_guess.json guesses
    ... --every N                              # survey every Nth page of 8 sheets only (a sample: faster)

Every card is fitted as the exporters fit it (8 sheets a page), then laid out at every size the fit can choose, the
way its search sees it (table columns released, a turned card upright). At each size fit_guess.js reports its
height and room terms for the card (describe = true); the card measures the height its text takes and the room it
has. The height weights are fitted per orientation over all sizes, the room weights per orientation and size, by
least squares. The report counts how often the guess names the size the search settles on, how often it is within
one size, and the layouts the search would take from it (the search tries the size above the guess first).

Re-run it when the card templates, the fonts or the fit change (it needs Playwright and the bundled Chromium).
"""
import json
import os
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))
GROUP = 8
HOOK = "                jobs.forEach(job => { if (job.isLandscape) job.card.style.removeProperty('transform'); });"
SURVEY = r"""() => {
  const {jobs, sizes, release} = window.__guessSurvey;
  const rows = jobs.map(job => ({answer: job.step, ...window.fitGuess(job.card, sizes, true), at: []}));
  for (const job of jobs) { job.tables.forEach(release); if (job.isLandscape) job.card.style.setProperty('transform', 'none', 'important'); }
  for (let i = 0; i < sizes.length; i++) {
    jobs.forEach(job => job.applySize(sizes[i]));
    jobs.forEach((job, n) => { const m = job.measure(); rows[n].at.push([m.fits ? 1 : 0, m.need, m.have]); });
  }
  return {sizes, rows};
}"""


def survey():
    import card_engine
    from deck_output import split_document
    from pdf_export import _answer_fonts
    from pdf_layout import FIT_CARDS, PRINT_SHEET_CSS
    from playwright.sync_api import sync_playwright
    catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
    deck = card_engine.generate_html({'datasets': [{'name': name, 'file': entry['file'], 'filters': {}} for name, entry in catalog.items()],
                                      'customAssets': {}, 'selectedAssets': {}}, document_only=True)['document']
    head, sheets, tail = split_document(deck)
    if HOOK not in tail:
        raise SystemExit('The fit script changed: update HOOK in this tool to where its jobs are complete.')
    tail = tail.replace(HOOK, HOOK + '\n                window.__guessSurvey = {jobs, sizes: VALID_SIZES, release: releaseColumns};', 1)
    cards, sizes = [], None
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chromium', headless=True)
        page = browser.new_context(viewport={'width': 816, 'height': 1056}, device_scale_factor=1).new_page()
        page.route('**/*', _answer_fonts)
        every = int(sys.argv[sys.argv.index('--every') + 1]) if '--every' in sys.argv else 1
        for first in range(0, len(sheets), GROUP * every):
            page.set_content(head + ''.join(sheets[first:first + GROUP]) + tail, wait_until='load', timeout=120000)
            page.add_style_tag(content=PRINT_SHEET_CSS)
            page.evaluate(FIT_CARDS)
            result = page.evaluate(SURVEY)
            sizes = result['sizes']; cards += result['rows']
            print(f'\r{min(first + GROUP, len(sheets))} of {len(sheets)} sheets', end='', flush=True)
        browser.close()
    print()
    return sizes, cards


def solve(rows, targets):
    """Least squares by the normal equations (no numpy in the app's Python)."""
    n = len(rows[0]); a = [[0.0] * n for _ in range(n)]; b = [0.0] * n
    for x, y in zip(rows, targets):
        for i in range(n):
            b[i] += x[i] * y
            for j in range(n): a[i][j] += x[i] * x[j]
    for i in range(n): a[i][i] += 1e-6 * (a[i][i] or 1)
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col])); a[col], a[pivot] = a[pivot], a[col]; b[col], b[pivot] = b[pivot], b[col]
        for r in range(n):
            if r != col and a[r][col]:
                k = a[r][col] / a[col][col]
                for j in range(col, n): a[r][j] -= k * a[col][j]
                b[r] -= k * b[col]
    return [b[i] / a[i][i] for i in range(n)]


def guess(card, model, count):
    need, rooms = model['need'][str(card['landscape']).lower()], model['room'][str(card['landscape']).lower()]
    def fits(i):
        terms, room_terms = card['terms'][i]
        return sum(t * w for t, w in zip(terms, need)) <= sum(t * w for t, w in zip(room_terms, rooms[i]))
    low, high = -1, count - 1
    while high - low > 1:
        mid = (low + high) >> 1
        if fits(mid): high = mid
        else: low = mid
    return high


def layouts(card, start, sizes):
    """The fit's search from `start` (card_engine): sizes tried, plus one when it did not end on the size it found."""
    count = len(sizes); minimum = sizes[-1]
    line_height = lambda size: 1.1 + (size - minimum) / (11.5 - minimum) * 0.25
    low, high, probe, tries = -1, count, start, 0
    while True:
        fits, need, have = card['at'][probe]; tries += 1
        if fits: high = probe
        else: low = probe
        if high - low <= 1: return tries + (probe != min(high, count - 1))
        if tries > 3 or not need > 0:
            probe = (low + high) >> 1; continue
        size = sizes[probe]
        fit = low + 1
        while fit < high and need * (sizes[fit] / size) ** 2 * line_height(sizes[fit]) / line_height(size) > have: fit += 1
        probe = fit - 1 if fit - 1 > low else fit


def report(sizes, cards, model):
    count = len(sizes)
    errors = [guess(c, model, count) - min(c['answer'], count - 1) for c in cards]
    steps = [layouts(c, max(0, guess(c, model, count) - 1), sizes) for c in cards]
    print(f'{len(cards)} cards: the guess names the size found for {statistics.mean(e == 0 for e in errors):.1%}, '
          f'is within one size for {statistics.mean(abs(e) <= 1 for e in errors):.1%}; the search takes {statistics.mean(steps):.2f} layouts a card')


def main():
    path = ROOT / 'fit_guess.json'
    sizes, cards = survey()
    model = json.loads(path.read_text(encoding='utf-8'))
    if '--check' in sys.argv:
        report(sizes, cards, model); return
    for orientation in (False, True):
        group = [c for c in cards if c['landscape'] == orientation]
        key = str(orientation).lower()
        model['need'][key] = [round(v, 5) for v in solve([c['terms'][i][0] for c in group for i in range(0, len(sizes), 2)],
                                                         [c['at'][i][1] for c in group for i in range(0, len(sizes), 2)])]
        model['room'][key] = [[round(v, 4) for v in solve([c['terms'][i][1] for c in group], [c['at'][i][2] for c in group])] for i in range(len(sizes))]
    path.write_text(json.dumps(model, separators=(',', ':')), encoding='utf-8', newline='\n')
    report(sizes, cards, model)


if __name__ == '__main__':
    main()
