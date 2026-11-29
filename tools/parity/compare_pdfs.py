"""Rasterize two PDFs with PyMuPDF at a fixed resolution and compare them pixel by pixel.

    C:\\Python314\\python.exe -X utf8 compare_pdfs.py <desktop.pdf> <android.pdf> <out dir> [--dpi 300] [--pages 1,4,35]
        [--titles <dir of sheet html files>] [--workers 12]

No tolerance of any kind: two pages are identical only if every sample of every pixel is equal.
For a page that differs, the report names each card slot that differs, the number of differing
pixels, the largest channel difference, and the first differing region (top-most, then left-most
cluster); a crop of that region (desktop | android | difference x16) is saved for inspection.
"""
import argparse
import html
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

SLOT = (240, 336)          # card slot in sheet pixels (96 per inch)
ORIGIN = (48, 24)


def titles_of(sheet_file):
    text = Path(sheet_file).read_text(encoding='utf-8')
    found = re.findall(r'<h1 class="title"[^>]*>\s*<span>(.*?)</span>', text, re.S)
    return [' '.join(html.unescape(re.sub(r'<[^>]+>', '', t)).split()) for t in found]


def compare_page(job):
    import fitz
    from PIL import Image, ImageChops
    desktop, android, number, dpi, out, titles = job
    pages = []
    for path in (desktop, android):
        document = fitz.open(path)
        pix = document[number - 1].get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
        pages.append((pix.width, pix.height, bytes(pix.samples)))
        document.close()
    (w1, h1, a), (w2, h2, b) = pages
    result = {'page': number, 'size': [w1, h1]}
    if (w1, h1) != (w2, h2):
        result.update(identical=False, error=f'page sizes differ: {w1}x{h1} and {w2}x{h2}')
        return result
    if a == b:
        result['identical'] = True
        return result
    one, two = Image.frombytes('RGB', (w1, h1), a), Image.frombytes('RGB', (w2, h2), b)
    difference = ImageChops.difference(one, two)
    bands = difference.split()
    largest = max(band.getextrema()[1] for band in bands)
    mask = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2]).point(lambda v: 255 if v else 0)
    result.update(identical=False, differing_pixels=mask.histogram()[255], largest_channel_difference=largest,
                  bounds_px=list(mask.getbbox()), cards=[])
    scale = dpi / 96
    first = None
    for index in range(9):
        left, top = ORIGIN[0] + index % 3 * SLOT[0], ORIGIN[1] + index // 3 * SLOT[1]
        box = tuple(round(v * scale) for v in (left, top, left + SLOT[0], top + SLOT[1]))
        part = mask.crop(box)
        count = part.histogram()[255]
        if not count:
            continue
        x0, y0, x1, y1 = part.getbbox()
        # First region: the rows from the first differing row down to the first gap of 4 sheet pixels.
        rows = part.crop((0, y0, part.width, y1)).resize((1, y1 - y0), Image.BOX).tobytes()
        end, gap = 0, 0
        for offset, value in enumerate(rows):
            if value:
                end, gap = offset + 1, 0
            else:
                gap += 1
                if gap > 4 * scale:
                    break
        band = part.crop((0, y0, part.width, y0 + end)).getbbox()
        region = [box[0] + band[0], box[1] + y0 + band[1], box[0] + band[2], box[1] + y0 + band[3]]
        card = {'slot': index + 1, 'title': titles[index] if index < len(titles) else None, 'differing_pixels': count,
                'bounds_sheet_px': [round((box[0] + x0) / scale, 2), round((box[1] + y0) / scale, 2),
                                    round((box[0] + x1) / scale, 2), round((box[1] + y1) / scale, 2)],
                'first_region_sheet_px': [round(v / scale, 2) for v in region]}
        result['cards'].append(card)
        if first is None:
            first = region
    outside = result['differing_pixels'] - sum(card['differing_pixels'] for card in result['cards'])
    if outside:
        result['differing_pixels_outside_cards'] = outside
    if first is None:
        first = list(mask.getbbox())
    pad = round(6 * scale)
    crop = (max(0, first[0] - pad), max(0, first[1] - pad), min(w1, first[2] + pad), min(h1, first[3] + pad))
    pieces = [one.crop(crop), two.crop(crop), difference.crop(crop).point(lambda v: min(255, v * 16))]
    sheet = Image.new('RGB', (sum(p.width for p in pieces) + 8, pieces[0].height), 'white')
    x = 0
    for piece in pieces:
        sheet.paste(piece, (x, 0)); x += piece.width + 4
    name = f'page-{number:04d}-first-difference.png'
    sheet.save(Path(out) / name)
    result['first_region_crop'] = name
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('desktop', type=Path); parser.add_argument('android', type=Path); parser.add_argument('out', type=Path)
    parser.add_argument('--dpi', type=int, default=300); parser.add_argument('--pages'); parser.add_argument('--titles', type=Path)
    parser.add_argument('--workers', type=int, default=12)
    args = parser.parse_args()
    import fitz
    args.out.mkdir(parents=True, exist_ok=True)
    counts = [len(fitz.open(path)) for path in (args.desktop, args.android)]
    report = {'desktop': str(args.desktop), 'android': str(args.android), 'dpi': args.dpi, 'rasterizer': fitz.__doc__.split('\n')[0],
              'desktop_pages': counts[0], 'android_pages': counts[1]}
    numbers = [int(n) for n in args.pages.split(',')] if args.pages else list(range(1, min(counts) + 1))
    sheets = sorted(args.titles.glob('*_sheet_*.html')) if args.titles else []
    jobs = [(str(args.desktop), str(args.android), n, args.dpi, str(args.out), titles_of(sheets[n - 1]) if n <= len(sheets) else [])
            for n in numbers]
    with ProcessPoolExecutor(args.workers) as pool:
        pages = list(pool.map(compare_page, jobs, chunksize=2))
    different = [page for page in pages if not page['identical']]
    report.update(sheets_compared=len(pages), sheets_identical=len(pages) - len(different), sheets_different=len(different),
                  differing_pixels=sum(page.get('differing_pixels', 0) for page in different),
                  cards_different=sum(len(page.get('cards', [])) for page in different), pages=different)
    (args.out / f'pixels-{args.dpi}dpi.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'pages'}, indent=1))
    return 0 if counts[0] == counts[1] and not different else 1


if __name__ == '__main__':
    sys.exit(main())
