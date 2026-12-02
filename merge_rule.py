"""Which printings of a name the deck prints (card_engine.load_dataset_entries).

A library prints many names more than once: a 2014 book and its 2024 reprint, an adventure's refit of a monster, a
setting's own version of a race or a language. The deck prints one card for the version that leads and folds every
version with nothing of its own into it; a version that is unique (mechanics or lore the leading version lacks) gets
a card of its own beside it. No names are listed: everything is read from the library itself.

The versions of one name (one kind, one class, one deck), newest leading:
- A version 5etools marks as reprinted (reprintedAs) is gone; so is a plain copy of one.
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
