"""Which printings of a name the deck prints (card_engine.load_dataset_entries).

A library prints many names more than once: a 2014 book and its 2024 reprint, an adventure's refit of a monster, a
setting's own version of a race or a language. The deck prints one card for the version that leads and folds every
version with nothing of its own into it; a version that is unique (mechanics or lore the leading version lacks) gets
a card of its own beside it. No names are listed: everything is read from the library itself.

The versions of one name (one kind, one class, one deck), newest leading:
- A version the data marks as reprinted (reprintedAs) is gone; so is a plain copy of one.
- A version from a 2024 core book leads, then the newest printing (books.json and adventures.json date each book).
  A setting book's own version (one that neither copies nor is the reprint of another) leads only where no general
  book prints the name: World of Warcraft's Goblin stands beside the MPMM Goblin, never in its place.
- Superseded, folded into the leading version: the same text, a plain copy, the reprint a link points at, a 2014 core
  book, or a source outside the book and adventure index (the Plane Shift PDFs, promos).
- A monster of another creature type is another creature (Demogorgon: HftT's monstrosity, MPMM's demon lord).
- Two general printings: the newer is a refit of the older, unless they are plainly different things (most of the
  older one's words are its own: the trinket tables of different adventures).
- A setting's version: a card of its own when it is unique, by mechanics (spells, skills, actions, senses, speeds,
  resistances, proficiencies, a monster's numbers...) or by lore (40% of its words its own). The WoW Elf's Azeroth
  lineages grant spells no 2024 lineage does; the WoW Gnome's lineage is the 2024 Rock Gnome's, and folds in.
Without a book index (a library without books.json) the best source by priority is printed, as before.
"""
import difflib
import json
import os
import re

CORE_2014 = {'PHB', 'DMG', 'MM'}
CORE_2024 = {'XPHB', 'XDMG', 'XMM'}
UNIQUE_LORE = 0.4            # a setting's version with this share of its words its own has lore of its own
DIFFERENT = 0.6              # two general printings this different are different things, not a refit
# Conventions the 2024 rules dropped, which set no version apart: racial ability score increases, granted languages.
NOT_MECHANICS = ('ability', 'languageProficiencies', 'age', 'traitTags', 'heightAndWeight', 'fluff', 'page', 'source',
                 'otherSources', 'reprintedAs', 'srd', 'srd52', 'basicRules', 'basicRules2024', 'hasFluff',
                 'hasFluffImages', 'soundClip', '_versions', '_copy', 'name')
MECHANIC_TAGS = ('spell', 'skill', 'action', 'condition', 'sense', 'damage', 'dice', 'hit', 'dc', 'status', 'feat',
                 'item', 'creature', 'scaledice', 'scaledamage', 'chance', 'd20')
STRUCTURED = ('speed', 'darkvision', 'blindsight', 'tremorsense', 'truesight', 'resist', 'immune', 'conditionImmune',
              'vulnerable', 'skillProficiencies', 'toolProficiencies', 'weaponProficiencies', 'armorProficiencies',
              'feats', 'size', 'creatureTypes', 'level', 'school', 'range', 'duration', 'components', 'rarity',
              'bonusWeapon', 'bonusAc', 'bonusSpellAttack', 'bonusSavingThrow', 'reqAttune', 'ac', 'hp', 'cr', 'type')
PROSE = ('entries', 'action', 'bonus', 'reaction', 'trait', 'legendary', 'mythic', 'variant', 'spellcasting',
         'actionHeader', 'legendaryHeader', 'mythicHeader', 'lineage', 'typicalSpeakers', 'script', 'dialects',
         'entriesHigherLevel')
_INDEXES = {}


def book_index(dataset_file):
    """{SOURCE: (group, published)} of the library a dataset file belongs to (its books.json and adventures.json,
    found beside it or a folder or two up); {} when the library has none."""
    folder = os.path.dirname(os.path.abspath(dataset_file))
    for _ in range(3):
        if os.path.isfile(os.path.join(folder, 'books.json')):
            break
        folder = os.path.dirname(folder)
    else:
        return {}
    if folder not in _INDEXES:
        index = {}
        for name, key in (('books.json', 'book'), ('adventures.json', 'adventure')):
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as source:
                    for entry in json.load(source).get(key, []):
                        index[str(entry.get('id', '')).upper()] = (str(entry.get('group') or ''), str(entry.get('published') or ''))
            except (OSError, ValueError):
                pass
        _INDEXES[folder] = index
    return _INDEXES[folder]


def _words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def own_text(entry):
    """A version's own prose (its entries, actions, traits and the like), tags reduced to their words."""
    from parser_utils import clean_tags
    out = []

    def walk(value):
        if isinstance(value, str):
            out.append(clean_tags(value))
        elif isinstance(value, list):
            for each in value:
                walk(each)
        elif isinstance(value, dict):
            if isinstance(value.get('name'), str):
                out.append(clean_tags(value['name']))
            for key in ('entries', 'entry', 'items', 'rows', 'headerEntries', 'footerEntries'):
                if key in value:
                    walk(value[key])
    for prop in PROSE:
        if prop in entry:
            walk(entry[prop])
    return '\n'.join(out)


def unique_share(text, kept_text):
    """The share of a version's words outside the runs of words it has in common with the kept version."""
    a, b = _words(kept_text), _words(text)
    if not b:
        return 0.0
    common = sum(block.size for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return 1 - common / len(b)


def mechanics(entry):
    """What a version lets a player or DM do, as a set: the rules its text tags, the spells it grants (across every
    choice it offers), and its structured rules fields."""
    found = set()
    text = json.dumps({k: v for k, v in entry.items() if k not in NOT_MECHANICS and not str(k).startswith('_')},
                      ensure_ascii=False)
    for tag, name in re.findall(r'\{@(\w+) ([^|}]+)', text):
        if tag in MECHANIC_TAGS:
            found.add((tag, name.strip().lower()))

    def spells(value):
        if isinstance(value, str):
            found.add(('spell', value.split('|')[0].split('#')[0].strip().lower()))
        elif isinstance(value, list):
            for each in value:
                spells(each)
        elif isinstance(value, dict):
            for key, each in value.items():
                if key != 'ability':
                    spells(each)
    spells(entry.get('additionalSpells', []))
    for key in STRUCTURED:
        if entry.get(key) not in (None, [], {}):
            found.add((key, json.dumps(entry[key], sort_keys=True).lower()))
    return found


def _creature_type(entry):
    kind = entry.get('type')
    return (kind.get('type') if isinstance(kind, dict) else kind) if kind else None


def _copy_of(raw):
    copy = raw.get('_copy')
    return copy if isinstance(copy, dict) else None


def _plain_copy_of(raw):
    copy = _copy_of(raw)
    return (str(copy.get('name', '')).lower(), str(copy.get('source', '')).upper()) if copy and not copy.get('_mod') else None


def printed(versions, index):
    """The versions of one name to print, the leading one first; versions: [(priority, norm, raw, resolved)].
    The ones after the first are marked _variant (their source), so the deck keeps them apart."""
    if len(versions) == 1:
        return [versions[0][1]]
    if versions[0][2].get('_data_type') in ('deity', 'deities'):
        card = consolidate_deity(versions, index)
        if card is not None:
            return [card]
    if not index or versions[0][2].get('_data_type') in ('deity', 'deities'):
        # As before: the first of the best priority. (Deities are consolidated by parser_deities.)
        best = versions[0]
        for version in versions[1:]:
            if version[0] < best[0]:
                best = version
        return [best[1]]

    def source_of(raw):
        return str(raw.get('source', '')).upper()

    def indexed(source):
        return source in index

    def setting(source):
        return index.get(source, ('', ''))[0].startswith('setting')

    reprinted = {(str(raw.get('name', '')).lower(), source_of(raw)) for _, _, raw, _ in versions if raw.get('reprintedAs')}
    targets = set()
    for _, _, raw, _ in versions:
        for ref in raw.get('reprintedAs') or []:
            ref = ref.get('uid', '') if isinstance(ref, dict) else str(ref)
            if '|' in ref:
                targets.add(ref.split('|')[-1].strip().upper())

    def refit(raw):
        return _plain_copy_of(raw) is not None or source_of(raw) in targets

    current = [v for v in versions if not v[2].get('reprintedAs') and _plain_copy_of(v[2]) not in reprinted]
    if not current:
        current = list(versions)

    def rank(version):
        raw = version[2]
        source = source_of(raw)
        own_setting = setting(source) and not refit(raw)
        mod_copy = bool(_copy_of(raw) and _copy_of(raw).get('_mod'))
        copies = _plain_copy_of(raw) is not None and any(          # a plain copy never leads over its original
            _plain_copy_of(raw) == (str(other[2].get('name', '')).lower(), source_of(other[2])) for other in current if other is not version)
        return (indexed(source) and source not in CORE_2014, not copies, not own_setting, not mod_copy, source in CORE_2024,
                index.get(source, ('', ''))[1], -version[0])

    clusters = []                                          # [(head, text)], each a card
    for version in sorted(current, key=rank, reverse=True):
        _, norm, raw, resolved = version
        source = source_of(raw)
        text = own_text(resolved)
        joined = False
        for number, (head, head_text) in enumerate(clusters):
            head_raw, head_res = head[2], head[3]
            if number and source_of(head_raw) != source and text != head_text:
                continue                     # a version joins the leading card or stands alone, never another's
            if text == head_text or refit(raw) or not indexed(source) or source in CORE_2014:
                joined = True
            elif raw.get('_data_type') == 'monster' and _creature_type(resolved) and _creature_type(head_res) \
                    and _creature_type(resolved) != _creature_type(head_res):
                joined = False
            elif raw.get('reskinOf'):
                joined = False
            elif not setting(source) and not setting(source_of(head_raw)):
                joined = unique_share(text, head_text) < DIFFERENT
            else:
                joined = not (mechanics(resolved) - mechanics(head_res)) and unique_share(text, head_text) < UNIQUE_LORE
            if joined:
                break
            if number == 0:
                continue
        if not joined:
            clusters.append((version, text))
    out = []
    for number, (head, _) in enumerate(clusters):
        norm = head[1]
        if number:
            norm['_variant'] = source_of(head[2])
        out.append(norm)
    return out


# ---------------------------------------------------------------------------
# Deities: one card per deity, every book's version consolidated into it.
# ---------------------------------------------------------------------------
# The data's two names for one pantheon (the newest book's name is kept), and the 2014 PHB's grab-bag of nonhuman
# gods, which newer books split into the race pantheons.
PANTHEON_ALIASES = {'forgotten realms': 'Faerûnian', 'gnomish': 'Gnome'}
UMBRELLA_PANTHEONS = {'nonhuman'}
DEITY_FIELDS = ('title', 'alignment', 'domains', 'symbol', 'province', 'altNames', 'category', 'worshipers', 'plane')
SPLIT_FIELDS = {'title', 'domains', 'province', 'altNames', 'worshipers'}       # a symbol is a phrase, commas and all
SINGLE_FIELDS = {'alignment', 'plane'}        # one value per setting: a different older one is a contradiction
ALIKE = 0.8                  # lore paragraphs this alike say the same


def _alike(a, b):
    a, b = _words(a), _words(b)
    return bool(a) and bool(b) and difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= ALIKE


def _units(entries):
    """A deity's lore as units to compare: its paragraphs and named sections (an unnamed block is opened up)."""
    from parser_utils import clean_tags
    out = []
    for entry in entries if isinstance(entries, list) else [entries]:
        if isinstance(entry, dict) and not entry.get('name') and isinstance(entry.get('entries'), list):
            out += _units(entry['entries'])
        elif isinstance(entry, str):
            out.append((entry, clean_tags(entry)))
        elif isinstance(entry, dict):
            out.append((entry, clean_tags(json.dumps(entry, ensure_ascii=False))))
    return out


def _field_values(version, key):
    from parser_utils import clean_tags
    value = version.get(key)
    if value in (None, '', []):
        return []
    if key == 'alignment':
        return ['/'.join(map(str, value)) if isinstance(value, list) else str(value)]
    out = []
    for item in value if isinstance(value, list) else [value]:
        text = clean_tags(item) if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        out += [part.strip() for part in text.split(',')] if key in SPLIT_FIELDS else [text.strip()]
    return [v for v in out if v]


def consolidate_deity(versions, index):
    """One card for a deity from every book's version (versions: [(priority, norm, raw, resolved)]); None for one.
    - Settings: a version's pantheon, the data's aliases named (PANTHEON_ALIASES; the PHB's Nonhuman gods count as the
      deity's own race pantheon). A 2014 core book's version yields to a newer one of the same setting.
    - Fields (title, symbol, domains...): a value every version gives is plain; any other is marked with its setting
      (when the deity has several) and book: "the Storm Lord (Exandria, EGW p.23)".
    - Lore: what the books tell alike comes first (the newest wording); each book's own lore follows in a section named
      for its setting and book. Lore told by one book of the deity's one setting is its lore, without a heading."""
    best = versions[0]
    for version in versions[1:]:
        if version[0] < best[0]:
            best = version

    def source_of(raw):
        return str(raw.get('source', '')).upper()

    def published(version):
        return (index or {}).get(source_of(version[2]), ('', ''))[1]

    def setting_name(pantheon):
        return PANTHEON_ALIASES.get(str(pantheon or '').strip().lower(), str(pantheon or 'Unknown').strip())

    # Every version keeps what it alone says (an older book's lore too); only a contradiction goes to the newer book.
    current = [v for v in versions if not v[2].get('reprintedAs')] or list(versions)
    current.sort(key=published, reverse=True)                              # newest first
    if len(current) < 2:
        return None

    def umbrella(version):
        return str(version[3].get('pantheon', '')).strip().lower() in UMBRELLA_PANTHEONS

    def values_of(version):
        return {value.lower() for key in DEITY_FIELDS for value in _field_values(version[3], key)}

    umbrella_settings = {}
    for version in current:
        if umbrella(version):
            # The PHB's Nonhuman gods belong to the race pantheon of the version they share the most with
            # (Moradin's "Hammer and anvil" is the Dwarven pantheon's).
            others = [o for o in current if not umbrella(o)]
            if others:
                best_match = max(others, key=lambda o: (len(values_of(o) & values_of(version)), published(o)))
                umbrella_settings[id(version)] = setting_name(best_match[3].get('pantheon'))

    def setting(version):
        return umbrella_settings.get(id(version)) or setting_name(version[3].get('pantheon'))
    settings = []
    for version in current:
        if setting(version) not in settings:
            settings.append(setting(version))
    many = len(settings) > 1

    def ref(version):
        page = version[3].get('page')
        return f"{version[2].get('source', '')} p.{page}" if page else str(version[2].get('source', ''))

    def where(found):
        if many:
            by_setting = {}
            for version in found:
                by_setting.setdefault(setting(version), []).append(ref(version))
            return '; '.join(f"{name}, {', '.join(refs)}" for name, refs in by_setting.items())
        return ', '.join(ref(version) for version in found)

    card = dict(best[1])
    if not many:
        card['pantheon'] = settings[0]                # one setting: its name (Faerûnian, not the PHB's Forgotten Realms)
    for key in DEITY_FIELDS:
        card.pop(key, None)
        seen = {}                                     # value -> [newest wording, versions giving it]
        newest_in_setting = {}
        for version in current:                       # newest first
            if key in SINGLE_FIELDS:
                # One value per setting: a different value in an older book of the same setting contradicts it.
                if setting(version) in newest_in_setting:
                    continue
                if _field_values(version[3], key):
                    newest_in_setting[setting(version)] = version
            for value in _field_values(version[3], key):
                # A value that only rewords another (at least 80% alike) is that value, in the newest wording.
                same = next((k for k, held in seen.items() if k == value.lower() or _alike(value, held[0])), None)
                found = seen.setdefault(same or value.lower(), [value, []])[1]
                if not any(f is version for f in found):
                    found.append(version)
        if not seen:
            continue
        # Marked where the books giving this field disagree: a value all of them give is plain. A deity of several
        # settings marks a value only some settings give, even where the others are silent: it is theirs alone.
        giving = list(current) if many else (list(newest_in_setting.values()) if key in SINGLE_FIELDS
                                             else [v for v in current if _field_values(v[3], key)])
        def everyones(found):                         # every setting (or, in one setting, every book giving it) says so
            return {setting(v) for v in found} == set(settings) if many else len(found) == len(giving)
        shown = [value if everyones(found) else f"{value} ({where(found)})" for value, found in seen.values()]
        marked = not all(everyones(found) for _, found in seen.values())
        card[key] = ['; '.join(shown) if marked or key == 'alignment' else ', '.join(shown)]

    units = []                                        # (version, entry, text): newest book first, one wording each
    for version in current:
        for entry, text in _units(version[3].get('entries', [])):
            if not any(u[0] is version and _alike(text, u[2]) for u in units):
                units.append((version, entry, text))
    shared, own = [], []
    for unit in units:
        if any(u[0] is not unit[0] and _alike(unit[2], u[2]) for u in units):
            if not any(_alike(unit[2], s[2]) for s in shared):
                shared.append(unit)
        else:
            own.append(unit)
    entries = [unit[1] for unit in shared]
    books = []
    for unit in own:
        if not any(b is unit[0] for b in books):
            books.append(unit[0])
    if not shared and len(books) == 1 and not many:
        entries += [unit[1] for unit in own]
    else:
        for version in books:
            label = f"{setting(version)} ({ref(version)})" if many else ref(version)
            entries.append({'type': 'entries', 'name': label, 'entries': [u[1] for u in own if u[0] is version]})
    card['entries'] = entries
    card['_consolidated'] = True
    return card
