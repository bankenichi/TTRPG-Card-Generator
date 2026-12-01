"""One card for an item family (the four Rings of Elemental Command, a scroll's levels) without losing any
variant's text.

The variants are walked entry by entry. What every variant says alike (converging) appears once: the same
text, text that differs only by the variant's own name (said once, naming them all), and tables with the same
columns (one table with every variant's rows). What differs (diverging) appears for every variant, under its
name unless it has a name of its own: text, and tables whose columns differ. Variants laid out differently
(another number or kind of entries) are not forced together: each such set is its own card. When the family
has a card of its own (its base item), that card is kept and gains what its variants say differently.
"""
import copy
import json
import re


def _canon(entry):
    return json.dumps(entry, sort_keys=True, ensure_ascii=False)


def _kind(entry):
    """What an entry is, for laying variants side by side (a table's columns decide only whether tables join)."""
    if isinstance(entry, dict):
        return ('dict', entry.get('type'))
    return (type(entry).__name__,)


def _columns(entry):
    return tuple(str(label) for label in entry.get('colLabels') or [])


def shape(entries):
    return tuple(_kind(entry) for entry in entries)


def joined(keys):
    """'Air', 'Air or Earth', 'Air, Earth, Fire, or Water'."""
    keys = list(keys)
    if len(keys) == 1:
        return keys[0]
    return f'{keys[0]} or {keys[1]}' if len(keys) == 2 else ', '.join(keys[:-1]) + f', or {keys[-1]}'


def _name_pattern(key):
    return re.compile(r'(?<![A-Za-z0-9])' + re.escape(key) + r'(?![A-Za-z0-9])', re.IGNORECASE)


def _neutral(entry, key):
    return _name_pattern(key).sub('\x00', _canon(entry))


def _naming_all(entry, key, keys):
    """The entry with its variant's name, wherever it appears, replaced by all the names (in its case)."""
    def replace(match):
        text = match.group(0)
        if text.isupper():
            return joined(keys).upper()
        if text[:1].islower():
            return joined(keys).lower()
        return joined(keys)
    return json.loads(_name_pattern(key).sub(replace, _canon(entry)))


def _merge_column(keys, column):
    """One position of every variant's entries: (entries for the card, whether the variants differ there)."""
    first = column[0]
    if all(_canon(entry) == _canon(first) for entry in column):
        return [first], False
    if len({_neutral(entry, key) for entry, key in zip(column, keys)}) == 1:
        return [_naming_all(first, keys[0], keys)], False
    if all(isinstance(entry, dict) and entry.get('type') == 'table' for entry in column) and \
            len({_columns(entry) for entry in column}) == 1 and len({_canon({**entry, 'rows': None}) for entry in column}) == 1:
        # Converging tables: same columns, so one table holds every variant's rows (each row once).
        table, rows, seen = copy.deepcopy(first), [], set()
        for entry in column:
            for row in entry.get('rows', []):
                if _canon(row) not in seen:
                    seen.add(_canon(row)); rows.append(row)
        table['rows'] = rows
        return [table], True
    if all(isinstance(entry, dict) and entry.get('type') == first.get('type') and entry.get('name') == first.get('name')
           and isinstance(entry.get('entries'), list) for entry in column) and \
            len({shape(entry['entries']) for entry in column}) == 1:
        # The same heading over different text: one heading, its entries merged the same way.
        block = copy.deepcopy(first)
        block['entries'] = merge_entries(list(zip(keys, (entry['entries'] for entry in column))))
        return [block], True
    names = [entry.get('name') if isinstance(entry, dict) else None for entry in column]
    if all(names) and len(set(names)) == len(names):
        return list(column), True                    # each already says which variant it is ("Air Orb")
    return [{'type': 'entries', 'name': key, 'entries': [entry]} for key, entry in zip(keys, column)], True


def merge_entries(variants):
    """[(key, entries), ...] laid out alike: the entries of one card holding all of them."""
    keys = [key for key, _ in variants]
    merged = []
    for column in zip(*(entries for _, entries in variants)):
        merged.extend(_merge_column(keys, list(column))[0])
    return merged


def _sets(variants):
    """Variant keys grouped by layout, each group in key order."""
    sets = {}
    for key in sorted(variants):
        sets.setdefault(shape(variants[key].get('entries', [])), []).append(key)
    return list(sets.values())


def family_cards(variants, kind, base_name):
    """The family's cards when it has none of its own: one per set of variants laid out alike."""
    cards = []
    for keys in _sets(variants):
        if len(keys) == 1:
            cards.append(variants[keys[0]])
            continue
        columns = list(zip(*(variants[key].get('entries', []) for key in keys)))
        if not any(not _merge_column(keys, list(column))[1] for column in columns):
            cards.extend(variants[key] for key in keys)      # nothing in common: not one item's variants
            continue
        card = copy.deepcopy(variants[keys[0]])
        card['entries'] = merge_entries([(key, variants[key].get('entries', [])) for key in keys])
        names = f'{keys[0]} – {keys[-1]}' if kind == 'level' and len(keys) > 2 else joined(keys)
        card['name'] = f'{base_name} ({names})'
        combine_values(card, [variants[key] for key in keys])
        cards.append(card)
    return cards


def belongs(base, variant):
    """Is `variant` one of the family whose card is `base`? It is the base's text as a template
    ({#itemEntry ...}), or it repeats some of the base's text. A mundane base item (the plain Javelin) has no
    family: a magic item named after it (Javelin of Lightning) repeats only the weapon text it inherits."""
    if '#itemEntry' in _canon(variant.get('entries', [])):
        return True
    if base.get('_data_type') == 'baseitem':
        return False
    mine = {_canon(entry) for entry in base.get('entries', [])}
    return any(_canon(entry) in mine for entry in variant.get('entries', []))


def base_additions(base, variants):
    """What the variants say beyond their family's own card: every entry of theirs the card doesn't have word
    for word, merged as for a family without a card (alike once, different under each variant's name)."""
    have = {_canon(entry) for entry in base.get('entries', [])}
    additions = []
    for keys in _sets(variants):
        if len(keys) == 1:
            extra = [entry for entry in variants[keys[0]].get('entries', []) if _canon(entry) not in have]
            if extra:
                additions.append({'type': 'entries', 'name': keys[0], 'entries': extra})
            continue
        for column in zip(*(variants[key].get('entries', []) for key in keys)):
            # Whatever the variants say that the card doesn't say word for word, alike (once) or different (each).
            entries, _ = _merge_column(keys, list(column))
            additions.extend(entry for entry in entries if _canon(entry) not in have)
    return additions


# A price quoted from the magic item value table ("... a potion of the same rarity (200 GP)").
PRICE = re.compile(r'(\{@table (?:Magic Item Values by Rarity|Magic Item Rarities and Values)(?:;[^{}|]+)?\|[^{}|]*\|)'
                   r'(\d[\d,.]*\s+(?:cp|sp|ep|gp|pp))(?=\})', re.IGNORECASE)


def combine_values(card, variants):
    """A family's card (made from one of its items) given every item's rarity and price: the prices quoted
    in its rules (when each quotes the same number of them), the rarity badge and the price in the footer."""
    from parser_items import _format_item_value
    quoted = [PRICE.findall(_canon(variant.get('entries', []))) for variant in variants]
    if quoted[0] and all(len(prices) == len(quoted[0]) for prices in quoted):
        place = iter(range(len(quoted[0])))

        def every_price(match):
            index = next(place)
            amounts = list(dict.fromkeys(prices[index][1] for prices in quoted))
            return match.group(1) + (joined(amounts) if len(amounts) > 1 else match.group(2))
        card['entries'] = json.loads(PRICE.sub(every_price, _canon(card.get('entries', []))))
    badges = list(dict.fromkeys(variant.get('rarity_badge') for variant in variants if variant.get('rarity_badge')))
    # A card of several rarities is split diagonally between their colours (card_engine: striped).
    colours = list(dict.fromkeys(variant.get('primary_color') for variant in variants if variant.get('primary_color')))
    if len(colours) > 1:
        card['stripe_colors'] = colours
    if badges and badges != [card.get('rarity_badge')]:
        card['rarity_badge'] = ' / '.join(badges)
    values = list(dict.fromkeys(value for value in (_format_item_value(variant.get('value', '')) for variant in variants) if value))
    if values and values != [_format_item_value(card.get('value', ''))]:
        units = {value.rsplit(' ', 1)[-1] for value in values}
        card['value'] = ' / '.join(value.rsplit(' ', 1)[0] for value in values) + ' ' + units.pop() if len(units) == 1 else ' / '.join(values)


combine_bonus_family = combine_values
