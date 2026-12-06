"""Bounded HTML previews; sheet order and card positions are never repacked."""
import html
import json
from pathlib import Path
import re
import threading

BATCH_SHEETS = 20

# Every card carries its artwork (icon, divider, watermark and background, some 23 KB) and most cards
# of a sheet carry the same artwork. A sheet file holds each piece once: a <template data-art> at the
# top of the page, and on the cards a <template data-use> where a drawing was, or a token
# (\ue000name\ue001) where a background address was in the card's style. ART_SCRIPT, run first by the
# deck's own script (so before anything measures, fits or draws the page), puts every piece back and
# removes the templates: the page is then exactly the page the engine wrote.
_ART_OPENINGS = ('<svg class="icon-art"', '<svg class="divider-art"', '<svg class="watermark"')
_CARD_OPEN, _STYLE_OPEN = '<div class="card ', '" style="'
_PAGE = '<div class="page">'
ART_SCRIPT = (
    "(()=>{for(const page of document.querySelectorAll('.page')){const art={};"
    "for(const t of page.querySelectorAll(':scope>template[data-art]')){art[t.dataset.art]=t;t.remove();}"
    "for(const use of page.querySelectorAll('template[data-use]'))use.replaceWith(document.importNode(art[use.dataset.use].content,true));"
    "for(const card of page.querySelectorAll('[style*=\"\\ue000\"]'))card.setAttribute('style',"
    "card.getAttribute('style').replace(/\\ue000(\\w+)\\ue001/g,(_,name)=>\"url('\"+art[name].dataset.uri+\"')\"));}})();")


def share_art(sheet):
    """The sheet with each repeated drawing and background address written once (see ART_SCRIPT).

    One pass of plain string searches (this runs on every sheet, on a phone too): only the places found
    here are rewritten, a drawing where the engine put one (an <svg> of its own art classes with nothing
    nested) and a background address inside a card's own style attribute."""
    if not sheet.startswith(_PAGE):
        return sheet
    find = sheet.find
    places = []                        # (start, end, key): key is the drawing's text or the address
    drawings, addresses = {}, {}
    position = 0
    while (start := find('<svg class="', position)) >= 0:
        end = find('</svg>', start)
        if end < 0:
            break
        end += 6
        if sheet.startswith(_ART_OPENINGS, start) and sheet.count('<svg', start + 4, end) == 0:
            text = sheet[start:end]
            drawings[text] = drawings.get(text, 0) + 1
            places.append((start, end, text))
            position = end
        else:
            position = start + 4
    position = 0
    while (start := find(_CARD_OPEN, position)) >= 0:
        quote = find('"', start + len(_CARD_OPEN))
        if quote < 0:
            break
        position = quote + 1
        if not sheet.startswith(_STYLE_OPEN, quote):
            continue
        style_end = find('"', quote + len(_STYLE_OPEN))
        if style_end < 0:
            break
        at = quote + len(_STYLE_OPEN)
        while (at := find("url('data:", at, style_end)) >= 0:
            close = find("')", at, style_end)
            if close < 0:
                break
            uri = sheet[at + 5:close]
            if '<' not in uri and '>' not in uri and "'" not in uri:
                addresses[uri] = addresses.get(uri, 0) + 1
                places.append((at, close + 2, uri))
            at = close + 2
        position = style_end + 1
    names = {text: f'a{n}' for n, text in enumerate(t for t, count in drawings.items() if count > 1)}
    names.update({uri: f'u{n}' for n, uri in enumerate(u for u, count in addresses.items() if count > 1)})
    if not names:
        return sheet
    out, position = [_PAGE], len(_PAGE)
    out += [f'<template data-art="{name}">{text}</template>' for text, name in names.items() if name[0] == 'a']
    out += [f'<template data-art="{name}" data-uri="{uri}"></template>' for uri, name in names.items() if name[0] == 'u']
    for start, end, key in sorted(places):
        name = names.get(key)
        if name is None:
            continue
        out.append(sheet[position:start])
        out.append(f'<template data-use="{name}"></template>' if name[0] == 'a' else f'\ue000{name}\ue001')
        position = end
    out.append(sheet[position:])
    return ''.join(out)


def share_document_art(document, progress=None):
    """A whole deck with share_art applied to every sheet and ART_SCRIPT in its script, every other byte kept.
    `progress(pages)` hears of the sheets done, 20 at a time.

    Done to each category as it is made (deck_build), so a deck never holds every card's own copy of the
    artwork: a full library is some 400 MB of HTML that way, more than a phone's export can keep in memory."""
    lowered_body = document.find('<body>')
    if lowered_body < 0:
        return document
    start = lowered_body + len('<body>')
    end = document.find('<script>', start)
    if end < 0:
        end = document.find('</body>', start)
    if end < 0:
        return document
    body, out, position, done = document[start:end], [], 0, 0
    while (page := body.find(_PAGE, position)) >= 0:
        following = body.find(_PAGE, page + len(_PAGE))
        stop = following if following >= 0 else len(body)
        out.append(body[position:page]); out.append(share_art(body[page:stop]))
        position = stop
        done += 1
        if progress is not None and done % 20 == 0:
            progress(20)
    out.append(body[position:])
    if progress is not None and done % 20:
        progress(done % 20)
    return document[:start] + ''.join(out) + with_art_script(document[end:])


def with_art_script(tail):
    """The deck's tail with ART_SCRIPT first in its script, or in a script of its own (a sheet of card backs
    has none)."""
    if ART_SCRIPT in tail:
        return tail
    if '<script>' in tail:
        return tail.replace('<script>', '<script>' + ART_SCRIPT, 1)
    return '<script>' + ART_SCRIPT + '</script>' + tail


_TITLE = '<h1 class="title"'
_SLOT = '<div class="card-slot">'
_ART = re.compile(r'<(svg|template|style|script)\b.*?</\1>', re.S | re.I)
_TAG = re.compile(r'<[^>]*>')
_SEARCH_CACHE = {}
_SEARCH_LOCK = threading.Lock()


def sheet_cards(sheet):
    """Each card of a sheet, in order, as (title, everything it says): what the viewer's search looks through."""
    cards, slots = [], sheet.split(_SLOT)[1:]
    for slot in slots:
        start = slot.find(_TITLE)
        title = ''
        if start >= 0:
            opening = slot.find('<span>', start)
            close = slot.find('</span>', opening)
            if opening >= 0 and close >= 0:
                title = ' '.join(html.unescape(_TAG.sub('', slot[opening + 6:close])).split())
        text = ' '.join(html.unescape(_TAG.sub(' ', _ART.sub(' ', slot))).split())
        cards.append((title, text))
    return cards


def search_deck(folder, kind, query):
    """[[sheet, slot], ...] (from 0) of the cards whose title or text holds every word of `query`, in deck order.

    Like a PDF viewer's search: nothing is prepared while the deck is made. The first search reads the deck's sheet
    files and keeps each card's text (a full library's is some 12 MB) until the deck changes."""
    words = query.lower().split()
    manifest_path = Path(folder, f'Custom_Deck_{"Backs" if kind == "Backs" else "Cards"}.manifest.json')
    if not manifest_path.is_file():
        return []
    # An empty query only gets the text ready (the viewer asks for it when its search box is first used).
    with _SEARCH_LOCK:
        stamp = manifest_path.stat().st_mtime_ns
        cached = _SEARCH_CACHE.get(manifest_path)
        if cached is None or cached[0] != stamp:
            _SEARCH_CACHE.clear()
            rows = []
            for s, name in enumerate(json.loads(manifest_path.read_text(encoding='utf-8')).get('files', [])):
                sheet = Path(folder, Path(name).name)
                if not sheet.is_file():
                    continue
                # One sheet per file: its cards are all between <body> and the script (plain finds; a regex is
                # four times the whole search on a full library).
                page = sheet.read_text(encoding='utf-8')
                body = page.find('<body>')
                end = page.find('<script>', body)
                rows += [(s, k, (title + ' | ' + text).lower())
                         for k, (title, text) in enumerate(sheet_cards(page[body:end if end >= 0 else len(page)]))]
            cached = _SEARCH_CACHE[manifest_path] = (stamp, rows)
    return [[sheet, slot] for sheet, slot, text in cached[1] if all(word in text for word in words)] if words else []


def find_tag(text, tag, start=0):
    """Where `tag` (lower case) first is in `text` from `start`, in any case: a plain search, as the engine writes its
    tags in lower case (a regular expression over a whole deck is seconds of work on a phone)."""
    at = text.find(tag, start)
    if at < 0:
        found = re.compile(re.escape(tag), re.IGNORECASE).search(text, start)
        at = found.start() if found else -1
    return at


def split_document(text):
    """(head, [sheet, ...], tail): the deck's body cut before each sheet, up to its script (or the body's end)."""
    body = find_tag(text, '<body>')
    if body < 0:
        raise ValueError('Deck is missing printable sheet markup')
    start = body + len('<body>')
    ends = [at for at in (find_tag(text, '<script>', start), find_tag(text, '</body>', start)) if at >= 0]
    if not ends:
        raise ValueError('Deck is missing printable sheet markup')
    end = min(ends)
    sheets = [_PAGE + piece for piece in text[start:end].split(_PAGE)[1:]]
    return text[:start], sheets, text[end:]


def write_batches(path, sheets_per_batch=BATCH_SHEETS, platform='desktop', text=None, progress=None):
    """Package immutable rendered sheets behind a bounded continuous viewer.

    Keep the old call signature for controllers. The manifest, rather than the
    viewer document, supplies source sheets to PDF export. `text` is the deck
    when the caller has it in memory (deck_build.generate_deck(keep_document=True));
    otherwise it is read from `path`. `progress(done, total)` hears of each sheet written (the countdown).
    """
    from workbench_ui import render_viewer
    path = Path(path)
    if text is None:
        # Line ends are kept as they are ("\n" from the engine on every platform).
        with path.open(encoding='utf-8', newline='') as source:
            text = source.read()
    head, sheets, tail = split_document(text)
    # A deck from deck_build has its art shared already (share_document_art); any other is shared here.
    share = (lambda sheet: sheet) if ART_SCRIPT in tail else share_art
    tail = with_art_script(tail)
    paths = [path.with_name(f'{path.stem}_sheet_{i+1:04d}.html') for i in range(len(sheets))]
    if progress is not None:
        progress(0, len(sheets))
    for number, (output, sheet) in enumerate(zip(paths, sheets), 1):
        with output.open('w', encoding='utf-8', newline='') as target:
            target.write(head + share(sheet) + tail)
        if progress is not None and (number % 20 == 0 or number == len(sheets)):
            progress(number, len(sheets))
    # 'deck': this deck's own token, new each time it is written: the viewer keeps fitted sheets by it (ui/sheet_cache.js),
    # so a sheet of an older deck under the same file name is never shown for a new one.
    import uuid
    manifest = {'files': [p.name for p in paths], 'sheet_count': len(sheets),
                'kind': 'Backs' if path.stem.endswith('Backs') else 'Cards', 'platform': platform, 'deck': uuid.uuid4().hex}
    # The viewer finds cards by their text through the app's server (search_deck).
    manifest['search'] = manifest['kind'] == 'Cards'
    path.with_suffix('.manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    path.write_text(render_viewer(manifest), encoding='utf-8')
    return manifest
