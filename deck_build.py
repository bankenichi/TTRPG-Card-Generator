"""Assemble a deck's HTML from a deck request. Shared, byte for byte, by desktop and Android.

Each selected category is generated in its own pass, so each loads only the lookups it
needs and two source versions of a rule never overwrite one another. The passes' sheets
are then joined behind the first pass's head and fit script. Both platforms run this one
function on the same request, and it writes "\\n" line ends everywhere, so the same request
gives the same file on Windows and on Android.
"""
import os
import re

from deck_output import find_tag, share_document_art

EMPTY_DECK = '<!DOCTYPE html><html><body><p>No cards.</p></body></html>'
ASSET_RULE = re.compile(r'\.asset-[a-f0-9]+\{[^}]*\}')


def read_text(path):
    with open(path, encoding='utf-8', newline='') as source:
        return source.read()


def write_text(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as output:
        output.write(text)


PAGE = '<div class="page">'


def merge_documents(documents, progress=None):
    """Join the printable sheets of separately generated decks behind the first one's head and script.
    `progress(index)` hears of each document merged."""
    first = documents[0]
    head_end = find_tag(first, '<body>')
    if head_end < 0:
        raise RuntimeError('Deck HTML missing <body>')
    script_start = find_tag(first, '<script>')
    if script_start < 0:
        raise RuntimeError('Deck HTML missing <script>')
    head, tail = first[:head_end + len('<body>')], first[script_start:]
    styles, sheets = set(), []
    for index, document in enumerate(documents):
        styles.update(ASSET_RULE.findall(document))
        start = find_tag(document, '<body>')
        end = find_tag(document, '<script>', start + len('<body>')) if start >= 0 else -1
        body = document[start + len('<body>'):end].strip() if end >= 0 else ''
        if body:
            sheets.append(body)
        if progress is not None:
            progress(index)
    head = head.replace('</head>', '<style>' + '\n'.join(sorted(styles)) + '</style></head>')
    return head + '\n' + '\n'.join(sheets) + '\n' + tail


def _finished(done, total):
    """A task's cards finished (rendered, labelled, made inert), for the countdown (generate_progress)."""
    import card_engine
    if card_engine.PROGRESS is not None:
        card_engine.PROGRESS(done, total, 'finish')


def generate_part(part, generate_html, labels=None):
    """One category of a deck: (its counts, its labelled and inert document or None)."""
    from safe_html import sanitize_deck
    from source_labels import label_sources
    result = generate_html(part, output_html_path=None, document_only=True) or {}
    document = result.pop('document', None)
    # generate_html may return early without a deck.
    if int(result.get('card_count', 0) or 0) <= 0 or not document:
        return result, None
    document = label_sources(document, labels)[0]
    _finished(1, 3)
    document = sanitize_deck(document)
    _finished(2, 3)
    return result, (share_document_art(document) if '<body>' in document.lower() else None)


def generate_slice(part, generate_html, labels, items_slice, prepared=None):
    """Slice k of n of one category ((k, n)): its counts and its cards, rendered, labelled and inert.
    A large category is generated in slices by several processes (Android) and put back together
    with join_slices into exactly what generate_part makes of it. `prepared`, given, is the slice's
    items already prepared (card_engine.slice_items), read and grouped once for every slice."""
    from safe_html import sanitize_card_html
    from source_labels import label_sources
    extra = {} if prepared is None else {'prepared': prepared}
    result = generate_html(part, output_html_path=None, document_only=True, items_slice=tuple(items_slice), **extra) or {}
    slots, cards = result.pop('card_slots', []), []
    for number, card in enumerate(slots, 1):
        cards.append(sanitize_card_html(label_sources(card, labels)[0]))
        if number % 50 == 0:
            _finished(number, len(slots))
    return result, cards


def join_slices(outcomes, progress=None):
    """generate_part's (counts, document or None) for a category from its slices' outcomes, in order.
    `progress(pages)` hears of its sheets as they are put together."""
    from card_engine import assemble_document
    cards = [card for _, piece in outcomes for card in piece]
    if not cards:
        return {'card_count': 0}, None
    first = outcomes[0][0]
    groups = {}
    for result, _ in outcomes:
        for key, value in (result.get('group_counts') or {}).items():
            groups[key] = groups.get(key, 0) + int(value)
    result = {'card_count': len(cards), 'item_count': first.get('item_count', 0), 'type_counts': first.get('type_counts', {}),
              'group_counts': groups}
    return result, share_document_art(assemble_document(cards), progress)


def generate_deck(payload, output_html_path, generate_html, work_dir, labels=None, keep_document=False, run_parts=None):
    """Write the deck for `payload`; returns card_count, item_count and type_counts.

    `generate_html` is card_engine.generate_html. `labels` are the installed library's source
    labels (source_labels.load_source_labels); None reads them from the default data folder.
    With `keep_document` nothing is written: the deck comes back as result['document'] (the
    controllers hand it straight to deck_output.write_batches). Each category is generated,
    labelled, made inert and merged in memory; no part goes through storage. `run_parts`, given,
    generates the categories instead ([(counts, document or None), ...] in order, as generate_part).
    """
    # Source labels come from the installed library; they are escaped as they are written and the one
    # sanitizing pass that follows covers them as well. Parts are made inert before they are merged (the
    # merge splits on <script>), so the merged deck is not sanitized again.
    def done(result, document):
        if keep_document:
            result['document'] = document
        else:
            write_text(output_html_path, document)
        return result

    import generate_progress as progress
    datasets = payload.get('datasets', []) or []
    parts = [{'datasets': [dataset], 'customAssets': payload.get('customAssets', {}),
              'selectedAssets': payload.get('selectedAssets', {})} for dataset in datasets]
    # How far it has got is reported for the workbench's countdown (generate_progress); a deck asked
    # for while another is being generated is refused there.
    names = [str(dataset.get('name') or 'Cards') for dataset in datasets]
    progress.begin({index: progress.cost(part, work_dir) for index, part in enumerate(parts)} or {0: 1.0})
    # The controllers end it once the sheets are written (deck_output.write_batches reports them); a failure here ends it.
    try:
        if len(datasets) <= 1:
            with progress.task(0):
                result, document = generate_part(parts[0] if parts else payload, generate_html, labels)
            progress.tasks_done()
            if document is None:
                return result
            result['categories'] = categories([(result, document)], names)
            return done(result, document)
        # Every category is generated on its own, so they can be generated anywhere (run_parts: in other
        # processes, Android, which reports its own tasks) and still merge into the same deck, in order.
        if run_parts:
            outcomes = run_parts(parts)
        else:
            outcomes = []
            for index, part in enumerate(parts):
                with progress.task(index):
                    outcomes.append(generate_part(part, generate_html, labels))
        progress.tasks_done()
        return _merged(outcomes, done, names)
    except BaseException:
        progress.end()
        raise


def _merged(outcomes, done, names):
    documents, cards, items, type_counts = [], 0, 0, {}
    for result, document in outcomes:
        cards += int(result.get('card_count', 0) or 0)
        items += int(result.get('item_count', 0) or 0)
        for key, value in (result.get('type_counts') or {}).items():
            type_counts[key] = type_counts.get(key, 0) + int(value)
        if document is not None:
            documents.append(document)
    if cards <= 0 or not documents:
        return done({'card_count': 0, 'item_count': 0, 'type_counts': {}}, EMPTY_DECK)
    # Putting the deck together, counted in pages (a run that joined slices began this stage already).
    import generate_progress as progress
    pages = [document.count(PAGE) for document in documents]
    progress.stage('assembling', sum(pages))
    merged = merge_documents(documents, lambda index: progress.advance(pages[index]))
    return done({'card_count': cards, 'item_count': items, 'type_counts': type_counts,
                 'categories': categories(outcomes, names)}, merged)


# The order a deck's summary lists rarities in (any other group of an item is listed after them).
RARITIES = ('Mundane', 'Common', 'Uncommon', 'Rare', 'Very Rare', 'Legendary', 'Artifact', 'Varies', 'Unknown (Magic)', 'Unknown')


def ordered_groups(groups):
    """[[name, cards], ...]: rarities and spell levels in their own order, anything else most cards first."""
    def rank(pair):
        name, count = pair
        if name in RARITIES:
            return 0, RARITIES.index(name), ''
        if name == 'Cantrip':
            return 1, 0, ''
        level = re.fullmatch(r'Level (\d+)', name)
        if level:
            return 1, int(level[1]), ''
        return 2, -count, name
    return [[name, count] for name, count in sorted(groups.items(), key=rank)]


def categories(outcomes, names):
    """What the workbench lists of a deck: each category with cards, its first sheet, its sheets and its groups.
    Every category starts a sheet of its own, so its sheets are the pages of its own document."""
    listed, sheet = [], 1
    for name, (result, document) in zip(names, outcomes):
        cards = int(result.get('card_count', 0) or 0)
        if document is None or cards <= 0:
            continue
        sheets = document.count(PAGE)
        listed.append({'name': name, 'cards': cards, 'entries': int(result.get('item_count', 0) or 0),
                       'first_sheet': sheet, 'sheets': sheets, 'groups': ordered_groups(result.get('group_counts') or {})})
        sheet += sheets
    return listed
