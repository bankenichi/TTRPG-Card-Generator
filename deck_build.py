"""Assemble a deck's HTML from a deck request. Shared, byte for byte, by desktop and Android.

Each selected category is generated in its own pass, so each loads only the lookups it
needs and two source versions of a rule never overwrite one another. The passes' sheets
are then joined behind the first pass's head and fit script. Both platforms run this one
function on the same request, and it writes "\\n" line ends everywhere, so the same request
gives the same file on Windows and on Android.
"""
import os
import re

EMPTY_DECK = '<!DOCTYPE html><html><body><p>No cards.</p></body></html>'
ASSET_RULE = re.compile(r'\.asset-[a-f0-9]+\{[^}]*\}')


def read_text(path):
    with open(path, encoding='utf-8', newline='') as source:
        return source.read()


def write_text(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as output:
        output.write(text)


def merge_documents(documents):
    """Join the printable sheets of separately generated decks behind the first one's head and script."""
    first = documents[0]
    head_end = first.lower().find('<body>')
    if head_end < 0:
        raise RuntimeError('Deck HTML missing <body>')
    script_start = first.lower().find('<script>')
    if script_start < 0:
        raise RuntimeError('Deck HTML missing <script>')
    head, tail = first[:head_end + len('<body>')], first[script_start:]
    styles, sheets = set(), []
    for document in documents:
        styles.update(ASSET_RULE.findall(document))
        body = re.search(r'<body>(.*?)<script>', document, re.DOTALL | re.IGNORECASE)
        if body and body.group(1).strip():
            sheets.append(body.group(1).strip())
    head = head.replace('</head>', '<style>' + '\n'.join(sorted(styles)) + '</style></head>')
    return head + '\n' + '\n'.join(sheets) + '\n' + tail


def generate_deck(payload, output_html_path, generate_html, work_dir, labels=None, keep_document=False):
    """Write the deck for `payload`; returns card_count, item_count and type_counts.

    `generate_html` is card_engine.generate_html. `labels` are the installed library's source
    labels (source_labels.load_source_labels); None reads them from the default data folder.
    With `keep_document` nothing is written: the deck comes back as result['document'] (the
    controllers hand it straight to deck_output.write_batches). Each category is generated,
    labelled, made inert and merged in memory; no part goes through storage.
    """
    from safe_html import sanitize_deck
    from source_labels import label_sources

    def finished(document):
        # Source labels come from the installed library; they are escaped as they are written and
        # the one sanitizing pass that follows covers them as well. Parts are made inert before
        # they are merged (the merge splits on <script>), so the merged deck is not sanitized again.
        return sanitize_deck(label_sources(document, labels)[0])

    def done(result, document):
        if keep_document:
            result['document'] = document
        else:
            write_text(output_html_path, document)
        return result

    datasets = payload.get('datasets', []) or []
    if len(datasets) <= 1:
        result = generate_html(payload, output_html_path=output_html_path, document_only=True)
        if not result.get('card_count', 0) or 'document' not in result:
            return result
        return done(result, finished(result.pop('document')))
    documents, cards, items, type_counts = [], 0, 0, {}
    for dataset in datasets:
        part = {'datasets': [dataset], 'customAssets': payload.get('customAssets', {}),
                'selectedAssets': payload.get('selectedAssets', {})}
        result = generate_html(part, output_html_path=None, document_only=True) or {}
        count = int(result.get('card_count', 0) or 0)
        cards += count
        items += int(result.get('item_count', 0) or 0)
        for key, value in (result.get('type_counts') or {}).items():
            type_counts[key] = type_counts.get(key, 0) + int(value)
        # generate_html may return early without a deck.
        if count > 0 and result.get('document'):
            document = finished(result['document'])
            if '<body>' in document.lower():
                documents.append(document)
    if cards <= 0 or not documents:
        return done({'card_count': 0, 'item_count': 0, 'type_counts': {}}, EMPTY_DECK)
    return done({'card_count': cards, 'item_count': items, 'type_counts': type_counts}, merge_documents(documents))
