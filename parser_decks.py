import json
import os
import re

# A card that shows another entry (a condition, a magic item, a reward, a hazard, a recipe) holds only a reference
# to it, a statblock: what that entry says is read from the library file beside the decks file.
REFERENCED = {
    'item': ('items.json', ('item',)),
    'condition': ('conditionsdiseases.json', ('condition', 'disease', 'status')),
    'reward': ('rewards.json', ('reward',)),
    'hazard': ('trapshazards.json', ('hazard', 'trap')),
    'trap': ('trapshazards.json', ('trap', 'hazard')),
    'recipe': ('recipes.json', ('recipe',)),
}
_FILES = {}


def clear_references():
    """Forget the library files read for referenced entries (card_engine, once a category is made)."""
    _FILES.clear()


def _entries_in(path, keys):
    if path not in _FILES:
        try:
            with open(path, encoding='utf-8') as source:
                _FILES[path] = json.load(source)
        except (OSError, ValueError):
            _FILES[path] = {}
    return [entry for key in keys for entry in _FILES[path].get(key, []) if isinstance(entry, dict)]


def _find(entries, name, source, depth=0):
    """The entry of that name (and source, when there is one); a reprint is followed to the printing that replaced it."""
    name, source = str(name).strip().lower(), str(source or '').strip().upper()
    found = next((e for e in entries if str(e.get('name', '')).lower() == name and str(e.get('source', '')).upper() == source), None)
    found = found or next((e for e in entries if str(e.get('name', '')).lower() == name), None)
    if found and found.get('reprintedAs') and depth < 3:
        ref = found['reprintedAs'][0]
        ref = ref.get('uid', '') if isinstance(ref, dict) else str(ref)
        parts = ref.split('|')
        newer = _find(entries, parts[0], parts[1] if len(parts) > 1 else '', depth + 1)
        if newer:
            return newer
    return found


def _magic_variant(data_dir, name):
    """A magic item the data builds from a generic variant rather than lists (+1 Shield from "+1 Shield", Dragon Slayer
    Longsword from "Dragon Slayer", Mithral Chain Mail from "Mithral Armor"): the variant's text, its values filled in.
    The 2024 printing (XDMG) is preferred to the 2014 one."""
    variants = _entries_in(os.path.join(data_dir, 'magicvariants.json'), ('magicvariant',))
    wanted = str(name).strip().lower()

    def fits(variant):
        base = re.sub(r'\s*\(\*\)$', '', str(variant.get('name', ''))).strip().lower()
        inherits = variant.get('inherits') or {}
        prefix, suffix = str(inherits.get('namePrefix') or '').lower(), str(inherits.get('nameSuffix') or '').lower()
        if base == wanted:
            return 2
        return 1 if prefix.strip() and wanted.startswith(prefix) and wanted.endswith(suffix) else 0
    scored = [(fits(v), str((v.get('inherits') or {}).get('source', '')).upper() == 'XDMG', v) for v in variants]
    scored = [s for s in scored if s[0]]
    if not scored:
        return None
    best = max(scored, key=lambda s: (s[0], s[1]))[2]
    inherits = best.get('inherits') or {}
    text = json.dumps(inherits.get('entries') or [], ensure_ascii=False)
    text = re.sub(r'\{=(\w+)(?:/[^}]*)?\}', lambda m: str(inherits.get(m.group(1), m.group(0))).replace('"', '\\"'), text)
    return {'entries': json.loads(text)}


def _recipe_entries(recipe):
    """A recipe as card entries: who it serves, its ingredients (amounts filled in) and its method."""
    def amounts(text, holder):
        return re.sub(r'\{=(amount\d+)(?:/[^}]*)?\}', lambda m: str(holder.get(m.group(1), '')), str(text))
    out = []
    serves = recipe.get('serves') or {}
    if serves.get('exact') or serves.get('min'):
        count = serves.get('exact') or f"{serves.get('min')}-{serves.get('max')}"
        out.append(f"Serves {count}{' ' + serves['note'] if serves.get('note') else ''}.")
    items = []
    for ingredient in recipe.get('ingredients') or []:
        if isinstance(ingredient, dict) and ingredient.get('entry'):
            items.append(amounts(ingredient['entry'], ingredient))
        elif isinstance(ingredient, dict) and ingredient.get('name'):
            items.append({'type': 'item', 'name': ingredient['name'], 'entries': [amounts(e.get('entry', e) if isinstance(e, dict) else e, e if isinstance(e, dict) else {}) for e in ingredient.get('entries', [])]})
        elif isinstance(ingredient, str):
            items.append(ingredient)
    if items:
        out.append({'type': 'entries', 'name': 'Ingredients', 'entries': [{'type': 'list', 'items': items}]})
    if recipe.get('instructions'):
        out.append({'type': 'entries', 'name': 'Method', 'entries': list(recipe['instructions'])})
    if recipe.get('noteCook'):
        out.append({'type': 'entries', 'name': "Cook's Note", 'entries': list(recipe['noteCook'])})
    return out


def resolve_references(entries, origin_file):
    """A card's entries with each statblock reference replaced by what the referenced entry says."""
    if not isinstance(entries, list) or not origin_file:
        return entries
    data_dir = os.path.dirname(os.path.abspath(origin_file))
    out = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get('type') == 'statblock' and (entry.get('tag') or entry.get('prop')) in REFERENCED:
            file, keys = REFERENCED[entry.get('tag') or entry.get('prop')]
            found = _find(_entries_in(os.path.join(data_dir, file), keys), entry.get('name', ''), entry.get('source'))
            if not found and keys[0] == 'item':
                found = _magic_variant(data_dir, entry.get('name', ''))
            if found:
                out.extend(_recipe_entries(found) if keys[0] == 'recipe' else (found.get('entries') or []))
                continue
        out.append(entry)
    return out


def enrich_deck(item, type_map=None):
    """
    Specific parsing and enrichment for Decks and Cards.
    """
    # Earthy brown theme for cards and decks
    item['primary_color'] = "#5D4037"
    item['bg_color'] = "#EFEBE9"
    item['rarity_badge'] = ""
    
    if item.get('_data_type') == 'card':
        item['entries'] = resolve_references(item.get('entries'), item.get('_origin_file'))
    d_type = str(item.get('_data_type', 'Deck')).title()
    # A card says which deck it belongs to: several decks have a Balance, a Comet or a Donjon.
    item['meta_left'] = str(item.get('set') or '').strip() if d_type == 'Card' and str(item.get('set') or '').strip() else d_type
    
    return item