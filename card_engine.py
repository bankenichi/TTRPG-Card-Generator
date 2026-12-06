import json
import os
import re
import base64
import copy

# Import our separated Domain Parsers
from parser_bastions import enrich_bastion
from parser_actions import enrich_action
from parser_items import enrich_item_data
from parser_conditions import enrich_condition
from parser_decks import enrich_deck
from parser_deities import enrich_deity
from parser_psionics import enrich_psionic
from parser_vehicles import enrich_vehicle
from parser_feats import enrich_feat
from parser_races import enrich_race
from parser_spells import enrich_spell
from parser_classes import enrich_class, enrich_subclass
from parser_optionalfeatures import enrich_optional_feature
from parser_skills import enrich_skill
from parser_backgrounds import enrich_background
from parser_monsters import enrich_monster
from sources import get_source_priority
from icons import (
    resolve_card_icon_name, 
    resolve_watermark_name, 
    resolve_background_name, 
    resolve_card_back_name, 
    resolve_back_emblem_name,
    resolve_divider_name
)
from parser_languages import enrich_language
import card_layout
from parser_utils import (
    clean_tags,
    SOURCE_PRIORITY_OVERRIDES,
    PRE_FILTER_HOOKS,
    NORMALIZE_TYPE_HOOKS,
    FOOTER_RENDERERS,
)
from data_paths import resolve_dataset_path

# ---------------------------------------------------------------------------
# ASSET LOADERS
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CWD = os.getcwd()
possible_dirs = [os.path.join(SCRIPT_DIR, "icons"), os.path.join(CWD, "icons")]
ICON_DIR = next((d for d in possible_dirs if os.path.isdir(d)), possible_dirs[0])

_svg_data_uri_cache = {}

def load_svg_as_data_uri(filename, force_stretch=False):
    cache_key = (filename, force_stretch)
    if cache_key in _svg_data_uri_cache:
        return _svg_data_uri_cache[cache_key]
    filepath = os.path.join(ICON_DIR, filename)
    if not os.path.exists(filepath): 
        _svg_data_uri_cache[cache_key] = ""
        return ""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            svg_str = f.read()
            if force_stretch and 'preserveAspectRatio' not in svg_str:
                svg_str = re.sub(r'<svg ', '<svg preserveAspectRatio="none" ', svg_str, count=1)
            encoded = base64.b64encode(svg_str.encode("utf-8")).decode("utf-8")
            result = f"data:image/svg+xml;base64,{encoded}"
            _svg_data_uri_cache[cache_key] = result
            return result
    except Exception:
        _svg_data_uri_cache[cache_key] = ""
        return ""

# Icons, dividers and watermarks were CSS masks: the SVG only decides where the card's colour shows,
# by its transparency. A WebView or Chromium prints every mask as a soft-mask group, which costs a
# third of a sheet's print time. Bundled artwork made only of plain shapes is drawn inline instead,
# every colour it uses turned into the card's colour (under a mask every colour counts the same) and
# every opacity kept, so it covers the same pixels. Anything else (uploaded images, gradients, text,
# references) stays a mask. Only the tags and attributes below are ever emitted, all in safe_html's list.
INLINE_SVG_TAGS = frozenset({'svg', 'g', 'path', 'circle', 'ellipse', 'rect', 'line', 'polygon', 'polyline'})
INLINE_SVG_ATTRIBUTES = frozenset({
    'xmlns', 'viewbox', 'preserveaspectratio', 'width', 'height', 'fill', 'stroke', 'stroke-width',
    'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit', 'opacity', 'fill-opacity', 'stroke-opacity',
    'fill-rule', 'd', 'cx', 'cy', 'r', 'rx', 'ry', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'points', 'transform'})
_SVG_TAG = re.compile(r'<(/?)([A-Za-z][\w:-]*)((?:\s+[\w:-]+\s*=\s*"[^"]*")*)\s*(/?)>')
_SVG_ATTRIBUTE = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')
_SVG_PLAIN_COLOUR = re.compile(r'(?:black|white|#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?|[a-z]+)$')
_inline_svg_cache = {}


def inline_svg(filename, css_class):
    """The bundled SVG as inline markup drawn in the card's colour, or '' when it has to stay a mask."""
    key = (filename, css_class)
    if key not in _inline_svg_cache:
        try:
            with open(os.path.join(ICON_DIR, filename), encoding='utf-8') as source:
                _inline_svg_cache[key] = _drawn_svg(source.read(), css_class)
        except (OSError, ValueError):
            _inline_svg_cache[key] = ''
    return _inline_svg_cache[key]


def uploaded_inline_svg(uri, css_class):
    """An uploaded SVG (a data URI) drawn inline like the bundled art, or '' (it stays a mask)."""
    if uri not in _inline_svg_cache:
        drawn = ''
        prefix = 'data:image/svg+xml;base64,'
        if isinstance(uri, str) and uri.startswith(prefix):
            try:
                drawn = _drawn_svg(base64.b64decode(uri[len(prefix):], validate=True).decode('utf-8'), '__CLASS__')
            except (ValueError, UnicodeDecodeError):
                drawn = ''
        _inline_svg_cache[uri] = drawn
    return _inline_svg_cache[uri].replace('__CLASS__', css_class, 1)


def _drawn_svg(text, css_class):
    text = re.sub(r'<\?xml.*?\?>|<!--.*?-->', '', text, flags=re.S).strip()
    out, position, depth, root = [], 0, 0, None
    for tag in _SVG_TAG.finditer(text):
        if text[position:tag.start()].strip():
            return ''                                   # text content: not plain shapes
        position = tag.end()
        closing, name, attributes, empty = tag.group(1), tag.group(2).lower(), tag.group(3), tag.group(4)
        if name not in INLINE_SVG_TAGS or (root is None and name != 'svg') or (root is not None and depth == 0):
            return ''
        if closing:
            depth -= 1; out.append(f'</{name}>'); continue
        values = {}
        for attribute, value in _SVG_ATTRIBUTE.findall(attributes):
            attribute = attribute.lower()
            if attribute not in INLINE_SVG_ATTRIBUTES or '&' in value or '<' in value:
                return ''
            if attribute in ('fill', 'stroke'):
                if value.strip().lower() not in ('none', 'currentcolor'):
                    if not _SVG_PLAIN_COLOUR.match(value.strip().lower()):
                        return ''                       # gradients, rgba(), url(...): not one plain colour
                    value = 'currentColor'
            values[attribute] = value
        if root is None:
            root = values
            box = values.get('viewbox')
            width, height = values.pop('width', None), values.pop('height', None)
            try:
                if box is None:
                    box = f'0 0 {float(width):g} {float(height):g}'
                numbers = [float(number) for number in box.replace(',', ' ').split()]
                if len(numbers) != 4 or numbers[2] <= 0 or numbers[3] <= 0:
                    return ''
                if width and height and abs(numbers[2] / numbers[3] - float(width) / float(height)) > 1e-9:
                    return ''                           # drawn and masked art would be sized differently
            except (TypeError, ValueError):
                return ''
            values['viewbox'] = box
            values.setdefault('fill', 'currentColor')   # SVG fills in black unless told otherwise
            values.pop('xmlns', None)
            values = {'class': css_class, 'aria-hidden': 'true', 'width': '100%', 'height': '100%',
                      'viewBox': values.pop('viewbox'), **values}
        rendered = ''.join(f' {attribute}="{value}"' for attribute, value in values.items())
        out.append(f'<{name}{rendered}{" /" if empty else ""}>')
        if not empty:
            depth += 1
    if text[position:].strip() or depth != 0 or root is None:
        return ''
    return ''.join(out)


def get_dataset_items(filename):
    filename = resolve_dataset_path(filename)
    if not os.path.exists(filename): return []
    with open(filename, 'r', encoding='utf-8') as f:
        raw = json.load(f)
        
    items = []
    
    if isinstance(raw, dict) and all(isinstance(v, str) and str(v).endswith('.json') for v in raw.values()):
        base_dir = os.path.dirname(filename)
        for relative_path in raw.values():
            items.extend(get_dataset_items(os.path.join(base_dir, relative_path)))
        return items

    if isinstance(raw, dict):
        valid_root_keys = [
            'item', 'items', 'itemGroup', 'magicvariant', 'baseitem', 'itemType', 'itemProperty', 'itemTypeAdditionalEntries', 'itemEntry',
            'action', 'actions', 'spell', 'spells', 'bastion', 'bastions', 'facility',
            'condition', 'conditions', 'disease', 'diseases', 'status', 'vehicle', 'vehicles', 'vehicleUpgrade',
            'deity', 'deities', 'language', 'languages', 'psionic', 'psionics',
            'maneuver', 'maneuvers', 'metamagic', 'deck', 'decks', 'card', 'cards', 'feat', 'race', 'subrace',
            'class', 'subclass', 'classFeature', 'subclassFeature', 'skill', 'skills',
            'optionalfeature', 'optionalfeatures', 'background', 'backgrounds',
            'monster', 'legendaryGroup', 'monsterTemplate'
        ]
        matched = False
        for key in valid_root_keys:
            if key in raw and isinstance(raw[key], list):
                for it in raw[key]:
                    if isinstance(it, dict): it['_data_type'] = key
                items.extend(raw[key])
                matched = True
        
        if not matched:
            items.append(raw)
    elif isinstance(raw, list):
        items.extend(raw)
    return items

def resolve_copy(item, raw_dict, depth=0):
    if depth > 5 or not isinstance(item, dict) or '_copy' not in item:
        return item
    
    copy_meta = item['_copy']
    if not isinstance(copy_meta, dict):
        cname = str(copy_meta).lower().strip()
        csource = ""
        cabbr = ""
    else:
        cname = copy_meta.get('name', '').lower().strip()
        csource = copy_meta.get('source', '').lower().strip()
        cabbr = copy_meta.get('abbreviation', '').upper().strip()
    
    target = None
    if cname:
        # The copied entry is of the copy's own kind (and a subclass, of the class it names) when one is known.
        kind = item.get('_data_type')
        copied_class = str(copy_meta.get('className', '')).lower().strip() if isinstance(copy_meta, dict) else ''
        if kind == 'subclass' and copied_class:
            copied_class_source = str(copy_meta.get('classSource', '')).lower().strip()
            if copied_class_source:
                target = raw_dict.get((cname, csource, kind, copied_class, copied_class_source))
            target = target or raw_dict.get((cname, csource, kind, copied_class))
        if not target and kind:
            target = raw_dict.get((cname, csource, kind))
        target = target or raw_dict.get((cname, csource)) or raw_dict.get(cname)
    if not target and cabbr:
        for v in raw_dict.values():
            if not isinstance(v, dict): continue
            if v.get('abbreviation', '').upper().strip() == cabbr and (not csource or v.get('source', '').lower().strip() == csource):
                target = v
                break
    
    if not target:
        return item
        
    resolved_target = copy.deepcopy(resolve_copy(target, raw_dict, depth + 1))
    
    _mod = copy_meta.get('_mod', {}) if isinstance(copy_meta, dict) else {}
    if 'entries' in _mod and 'entries' in resolved_target:
        mod_entries = _mod['entries']
        if isinstance(mod_entries, dict):
            if mod_entries.get('mode') == 'appendArr':
                items_to_append = mod_entries.get('items', [])
                if not isinstance(items_to_append, list):
                    items_to_append = [items_to_append]
                resolved_target['entries'].extend(items_to_append)
            elif mod_entries.get('mode') == 'replaceArr':
                replace_target = mod_entries.get('replace')
                idx = None
                
                if isinstance(replace_target, dict):
                    idx = replace_target.get('index')
                elif isinstance(replace_target, str):
                    for i, e in enumerate(resolved_target['entries']):
                        if isinstance(e, dict) and e.get('name') == replace_target:
                            idx = i
                            break
                        elif isinstance(e, str) and e == replace_target:
                            idx = i
                            break
                            
                items_to_replace = mod_entries.get('items', [])
                if not isinstance(items_to_replace, list):
                    items_to_replace = [items_to_replace]
                    
                if isinstance(idx, int) and 0 <= idx < len(resolved_target['entries']):
                    resolved_target['entries'] = resolved_target['entries'][:idx] + items_to_replace + resolved_target['entries'][idx+1:]
                    
    for k, v in item.items():
        if k != '_copy':
            resolved_target[k] = copy.deepcopy(v)
            
    return resolved_target

def extract_entries(item, raw_dict, depth=0, item_entry_dict=None):
    if depth > 5: return [] 
    entries = item.get('entries') or item.get('text') or item.get('desc') or item.get('description')
    additional = item.get('additionalEntries')
    
    if not entries:
        entries = []
        if not entries and 'inherits' in item and isinstance(item['inherits'], dict):
            inh = item['inherits']
            if 'entries' in inh:
                raw_entries_str = json.dumps(inh['entries'])
                for k, v in list(inh.items()) + list(item.items()):
                    if isinstance(v, (str, int)):
                        raw_entries_str = raw_entries_str.replace(f"{{={k}}}", str(v))
                entries = json.loads(raw_entries_str)
            else:
                iname = inh.get('name', '').lower().strip()
                iabbr = inh.get('abbreviation', '').upper().strip()
                isource = inh.get('source', '').lower().strip()
                target = None
                if iname:
                    target = raw_dict.get((iname, isource)) or raw_dict.get(iname)
                if not target and iabbr:
                    for v in raw_dict.values():
                        if not isinstance(v, dict): continue
                        if v.get('abbreviation', '').upper().strip() == iabbr and (not isource or v.get('source', '').lower().strip() == isource):
                            target = v
                            break
                if target:
                    entries = copy.deepcopy(extract_entries(target, raw_dict, depth + 1, item_entry_dict))
                    
    if isinstance(entries, str): entries = [entries]
    elif isinstance(entries, dict): entries = [entries]
    elif not entries: entries = []
    else: entries = list(entries)
    
    if item_entry_dict:
        resolved = []
        for e in entries:
            if isinstance(e, str) and '#itemEntry' in e:
                template_entries = resolve_item_entry_str(e, item_entry_dict, item)
                if template_entries:
                    resolved.extend(template_entries if isinstance(template_entries, list) else [template_entries])
            else:
                resolved.append(e)
        entries = resolved
    
    if additional:
        if isinstance(additional, list): entries.extend(additional)
        else: entries.append(additional)
        
    return entries

def get_inherited_val(item, key, default=None):
    if key in item:
        return item[key]
    if 'inherits' in item and isinstance(item['inherits'], dict):
        return item['inherits'].get(key, default)
    return default

def _normalize_type(item):
    dtype = item.get('_data_type', '')
    hook = NORMALIZE_TYPE_HOOKS.get(dtype)
    if hook:
        return hook(item)
    return item.get('type', '')

def normalize_item(item, raw_dict, item_entry_dict=None):
    if not isinstance(item, dict): return None
    entries = extract_entries(item, raw_dict, item_entry_dict=item_entry_dict)
    
    src = get_inherited_val(item, 'source', '')
    page = get_inherited_val(item, 'page', '')
    name = item.get('name') or item.get('title') or item.get('id') or 'UNKNOWN'
    name = name.replace('(*)', '').replace('( *)', '').strip()
    rarity = str(get_inherited_val(item, 'rarity', ''))
    
    value = get_inherited_val(item, 'value')
    if value is None:
        value = get_inherited_val(item, 'cost')
        
    result = copy.deepcopy(item)
    result.update({
        'name': name,
        'source': str(src).upper().strip(),
        'page': page,
        'category': item.get('category') or item.get('type') or item.get('group') or item.get('facilityType') or '',
        'vehicleType': item.get('vehicleType', ''),
        'type': _normalize_type(item),
        'rarity': rarity.strip(),
        'value': value,
        '_data_type': item.get('_data_type', ''),
        'entries': entries
    })
    return result

# ---------------------------------------------------------------------------
# CONDENSER ENGINE UTILS
# ---------------------------------------------------------------------------

from parser_items import (
    extract_bonus_name,
    extract_variant_name,
    replace_bonus_text,
    entry_is_placeholder,
    resolve_item_entry_str,
)

def route_and_enrich(item, base_data_list, type_map, prop_map, raw_dict, all_raw):
    dtype = item.get('_data_type', '')
    if dtype in ('facility', 'bastion', 'bastions'): return enrich_bastion(item, type_map)
    elif dtype in ('action', 'actions'): return enrich_action(item, type_map)
    elif dtype in ('condition', 'conditions', 'disease', 'diseases', 'status'): return enrich_condition(item, type_map)
    elif dtype in ('deck', 'decks', 'card', 'cards'): return enrich_deck(item, type_map)
    elif dtype in ('deity', 'deities'): return enrich_deity(item, type_map)
    elif dtype in ('psionic', 'psionics'): return enrich_psionic(item, type_map)
    elif dtype in ('vehicle', 'vehicles', 'vehicleUpgrade'): return enrich_vehicle(item, type_map)
    elif dtype in ('feat', 'feats'): return enrich_feat(item, type_map)
    elif dtype in ('race', 'races', 'subrace', 'subraces'): return enrich_race(item, type_map, all_raw)
    elif dtype in ('spell', 'spells'): return enrich_spell(item, type_map)
    elif dtype == 'class': return enrich_class(item, type_map, all_raw)
    elif dtype == 'subclass': return enrich_subclass(item, type_map, all_raw)
    elif dtype in ('skill', 'skills'): return enrich_skill(item, type_map)
    elif dtype in ('optionalfeature', 'optionalfeatures'): return enrich_optional_feature(item, type_map)
    elif dtype in ('language', 'languages'): return enrich_language(item, type_map)
    elif dtype in ('background', 'backgrounds'): return enrich_background(item, type_map)
    elif dtype == 'monster': return enrich_monster(item, type_map, all_raw)
    else: return enrich_item_data(item, base_data_list, type_map, prop_map, raw_dict)

# ---------------------------------------------------------------------------
# CELL UNPACKER & SPATIAL CALCULATORS
# ---------------------------------------------------------------------------
def get_cell_text(cell):
    if isinstance(cell, list):
        return " ".join(get_cell_text(c) for c in cell)
        
    if isinstance(cell, dict):
        if cell.get('type') == 'cell':
            parts = []
            if 'roll' in cell:
                roll = cell['roll']
                if isinstance(roll, dict):
                    pad = roll.get('pad', False)
                    if 'min' in roll and 'max' in roll: parts.append(f"{roll['min']:02d}-{roll['max']:02d}" if pad else f"{roll['min']}-{roll['max']}")
                    elif 'exact' in roll: parts.append(f"{roll['exact']:02d}" if pad else f"{roll['exact']}")
            if 'entry' in cell: parts.append(clean_tags(str(cell['entry'])))
            return " ".join(p for p in parts if p).strip()
            
        if cell.get('type') == 'dice':
            rolls = cell.get('toRoll', [])
            if rolls:
                r = rolls[0]
                return f"{r.get('number', 1)}d{r.get('faces', 6)}"
        if cell.get('type') == 'bonus':
            return f"+{cell.get('value', 0)}"
        if cell.get('type') == 'bonusSpeed':
            return f"+{cell['value']} ft." if cell.get('value') else "\u2014"
        if 'special' in cell:
            return clean_tags(str(cell['special']))
        if 'roll' in cell and isinstance(cell['roll'], dict):
            r = cell['roll']
            if 'exact' in r: return str(r['exact'])
            if 'min' in r and 'max' in r: return f"{r['min']}-{r['max']}"
        if 'entry' in cell: 
            return clean_tags(str(cell['entry']))

    return clean_tags(str(cell))


def table_rows(entry):
    """Each row of a table entry as its list of cells."""
    return [row if isinstance(row, list) else row.get('row', []) if isinstance(row, dict) else [row]
            for row in entry.get('rows', [])]


def column_styles(entry):
    """A table's column classes. The source marks narrow columns col-2, a sixth of the table. One whose every
    cell is short, as a die roll's is, is made auto-w: as wide as its contents, the rest of the row going to
    the text. Any other is sized by the browser like an unmarked column: a fixed sixth wrapped a long header
    such as "1d100 (13-Card Deck)" onto three lines beside a short column that took all the room."""
    styles = [str(style or '') for style in entry.get('colStyles', [])]
    labels, rows = entry.get('colLabels', []), table_rows(entry)
    for index, style in enumerate(styles):
        classes = style.split()
        if 'col-2' not in classes:
            continue
        texts = ([clean_tags(str(labels[index]))] if index < len(labels) else []) + [
            get_cell_text(row[index]) for row in rows if index < len(row)]
        short = all(len(text) < 10 for text in texts)
        styles[index] = ' '.join(name for name in ('auto-w' if name == 'col-2' and short else name for name in classes)
                                 if name != 'col-2')
    return styles

# Entries that name an option whose rules are printed elsewhere, and the key
# holding that name. (An embedded 'statblock' or 'image' is left out: the stat
# block is a card of its own, and cards carry no pictures.)
REFERENCE_TYPES = {'refOptionalfeature': 'optionalfeature', 'refClassFeature': 'classFeature',
                   'refSubclassFeature': 'subclassFeature', 'refFeat': 'feat'}
_ABILITY_NAMES = {'str': 'Strength', 'dex': 'Dexterity', 'con': 'Constitution', 'int': 'Intelligence',
                  'wis': 'Wisdom', 'cha': 'Charisma', 'spellcasting': 'spellcasting ability'}


def _ability_formula(entry):
    """abilityDc / abilityAttackMod entries carry a formula, not text."""
    abilities = ' or '.join(_ABILITY_NAMES.get(str(a).lower(), str(a)) for a in entry.get('attributes', []))
    modifier = f"your {abilities} modifier" if abilities else "your ability modifier"
    if entry.get('type') == 'abilityDc':
        return {'type': 'item', 'name': f"{entry.get('name', '')} save DC".strip(),
                'entry': f"8 + your Proficiency Bonus + {modifier}"}
    return {'type': 'item', 'name': f"{entry.get('name', '')} attack modifier".strip(),
            'entry': f"your Proficiency Bonus + {modifier}"}


def flatten_entries(entries, list_depth=0):
    flat = []
    if isinstance(entries, list):
        for e in entries: flat.extend(flatten_entries(e, list_depth))
    elif isinstance(entries, dict):
        if entries.get('type') == 'list' and 'items' in entries:
            if entries.get('name'): flat.append({'type': 'nested_header', 'name': entries['name']})
            for it in entries['items']:
                if isinstance(it, str): flat.append({'type': 'bulleted_string', 'entry': it, 'depth': list_depth})
                elif isinstance(it, dict):
                    if it.get('type') in ('item', 'itemSub', 'itemSpell'):
                        if it.get('name'): flat.append({'type': 'bulleted_header', 'name': it.get('name'), 'depth': list_depth})
                        if 'entry' in it: flat.extend(flatten_entries([it['entry']], list_depth + 1))
                        if 'entries' in it: flat.extend(flatten_entries(it['entries'], list_depth + 1))
                    else:
                        flat.extend(flatten_entries([it], list_depth + 1))
                else: flat.append({'type': 'bulleted_string', 'entry': str(it), 'depth': list_depth})
        elif entries.get('type') == 'tableGroup':
            flat.extend(flatten_entries(entries.get('tables', []), list_depth))
        elif entries.get('type') in ('abilityDc', 'abilityAttackMod'):
            flat.append(_ability_formula(entries))
        elif entries.get('type') in REFERENCE_TYPES:
            # The referenced rules have their own card; keep the option's name.
            name = str(entries.get(REFERENCE_TYPES[entries['type']], '')).split('|')[0].strip()
            if name: flat.append({'type': 'bulleted_string', 'entry': name, 'depth': list_depth})
        elif 'entries' in entries and isinstance(entries['entries'], list):
            if 'name' in entries: flat.append({'type': 'nested_header', 'name': entries['name']})
            flat.extend(flatten_entries(entries['entries'], list_depth))
            if entries.get('type') == 'quote' and entries.get('by'):
                source = f", {entries['from']}" if entries.get('from') else ''
                flat.extend(flatten_entries([f"\u2014 {entries['by']}{source}"], list_depth))
        else:
            flat.append(entries)
    else:
        if list_depth > 0: flat.append({'type': 'indented_string', 'entry': str(entries), 'depth': list_depth})
        else: flat.append(entries)
    return flat

RUN_IN_HEADINGS = True


def join_run_in_headings(flat_entries):
    """Let a heading lead into the paragraph that follows it, on the same line.

    Printed stat blocks set a trait's name and its rules as one paragraph. A
    heading followed by anything else (a table, a list, another heading) keeps
    its own line.
    """
    if not RUN_IN_HEADINGS:
        return flat_entries
    joined, index = [], 0
    while index < len(flat_entries):
        entry = flat_entries[index]
        following = flat_entries[index + 1] if index + 1 < len(flat_entries) else None
        if (isinstance(entry, dict) and entry.get('type') == 'nested_header' and clean_tags(entry.get('name', ''))
                and isinstance(following, str) and clean_tags(following)):
            joined.append({'type': 'run_in', 'name': entry['name'], 'entry': following})
            index += 2
        else:
            joined.append(entry)
            index += 1
    return joined


def get_table_metrics(flat_entries):
    max_cols, max_chars, max_cell, has_table = 0, 0, 0, False
    for entry in flat_entries:
        if isinstance(entry, dict) and entry.get('type') == 'table':
            has_table = True
            labels = entry.get('colLabels', [])
            cols = len(labels)
            t_chars = sum(len(clean_tags(str(l))) for l in labels)
            for row in entry.get('rows', []):
                rc = row if isinstance(row, list) else row.get('row', []) if isinstance(row, dict) else [row]
                cols = max(cols, len(rc))
                for cell in rc:
                    c_str = get_cell_text(cell)
                    max_cell = max(max_cell, len(c_str))
                    t_chars += len(c_str)
            max_cols, max_chars = max(max_cols, cols), max(max_chars, t_chars)
    return max_cols, max_chars, max_cell, has_table

def parse_entry_to_html(entry):
    html = ""
    if isinstance(entry, str): 
        cleaned = clean_tags(entry)
        if cleaned: html += f'<p>{cleaned}</p>'
    elif isinstance(entry, dict):
        if entry.get('type') == 'nested_header':
            html += f'<div class="card-nested"><strong class="card-strong">{clean_tags(entry.get("name", ""))}:</strong></div>'
        elif entry.get('type') == 'run_in':
            html += f'<p><strong class="card-strong">{clean_tags(entry.get("name", ""))}:</strong> {clean_tags(entry.get("entry", ""))}</p>'
        elif entry.get('type') == 'bulleted_string':
            depth = entry.get('depth', 0)
            margin = depth * 1.2
            html += f'<div style="margin: 0 0 0.4em {margin}em; display: flex;"><span style="margin-right: 0.4em;">•</span><div>{clean_tags(entry.get("entry", ""))}</div></div>'
        elif entry.get('type') == 'bulleted_header':
            depth = entry.get('depth', 0)
            margin = depth * 1.2
            name_raw = clean_tags(entry.get("name", "")).strip()
            while name_raw.endswith(':'): name_raw = name_raw[:-1].strip()
            html += f'<div style="margin: 0.4em 0 0.2em {margin}em; display: flex; break-after: avoid;"><span style="margin-right: 0.4em;">•</span><div><strong class="card-strong">{name_raw}:</strong></div></div>'
        elif entry.get('type') == 'indented_string':
            depth = entry.get('depth', 0)
            margin = 0.8 + (depth * 1.2)
            html += f'<div style="margin: 0 0 0.4em {margin}em;">{clean_tags(entry.get("entry", ""))}</div>'
        elif entry.get('type') in ('item', 'itemSub', 'itemSpell'):
            name_raw = clean_tags(entry.get('name', '')).strip()
            while name_raw.endswith(':'): name_raw = name_raw[:-1].strip()
            name_str = f'<strong class="card-strong">{name_raw}:</strong> ' if name_raw else ''
            e_html = ""
            if 'entry' in entry: e_html = clean_tags(entry['entry']) if isinstance(entry['entry'], str) else parse_entry_to_html(entry['entry'])
            elif 'entries' in entry:
                for e in entry['entries']: e_html += parse_entry_to_html(e) if isinstance(e, dict) else f'<span>{clean_tags(e)} </span>'
            if name_str or e_html: html += f'<p>{name_str}{e_html}</p>'
        elif entry.get('type') == 'table':
            name_raw = clean_tags(entry.get('name') or entry.get('caption') or '').strip()
            if name_raw:
                html += f'<div class="card-nested" style="margin-top: 6px;"><strong class="card-strong">{name_raw}</strong></div>'
            compact = ' compact' if entry.get('_compact') else ''
            html += f'<div class="card-table-block"><table class="card-table{compact}">'
            cols = entry.get('colLabels', [])
            col_styles = column_styles(entry)
            if cols:
                th_html = ""
                for i, c in enumerate(cols):
                    style_class = f' class="{col_styles[i]}"' if i < len(col_styles) and col_styles[i] else ''
                    nowrap = ' style="white-space:nowrap"' if len(clean_tags(str(c))) < 10 else ''
                    th_html += f'<th{style_class}{nowrap}>{clean_tags(str(c))}</th>'
                html += f"<thead><tr>{th_html}</tr></thead>"
            html += "<tbody>"
            for rc in table_rows(entry):
                html += "<tr>"
                for i, cell in enumerate(rc):
                    style_class = f' class="{col_styles[i]}"' if i < len(col_styles) and col_styles[i] else ''
                    cell_text = get_cell_text(cell)
                    nowrap = ' style="white-space:nowrap"' if len(cell_text) < 10 else ''
                    html += f'<td{style_class}{nowrap}>{cell_text}</td>'
                html += "</tr>"
            html += "</tbody></table></div>"
        elif entry.get('type') == 'list':
            html += '<ul class="card-list">'
            for it in entry.get('items', []):
                if isinstance(it, str): html += f'<li>{clean_tags(it)}</li>'
                else: html += f'<li>{parse_entry_to_html(it)}</li>'
            html += '</ul>'
        elif 'entries' in entry:
            name = clean_tags(entry.get('name', '')).upper()
            if name: html += f'<div class="card-nested"><strong class="card-strong">{name}:</strong> '
            for e in entry['entries']: html += parse_entry_to_html(e) if isinstance(e, dict) else f'<span>{clean_tags(e)} </span>'
            if name: html += '</div>'
    elif isinstance(entry, list):
        for e in entry: html += parse_entry_to_html(e)
    return html

def footer_texts(item):
    """The card footer's four texts: custom left/right, then cost and weight."""
    renderer = FOOTER_RENDERERS.get(item.get('_data_type', '')) or FOOTER_RENDERERS.get('_items')
    cost, weight = renderer(item) if renderer else ('', '')
    return (clean_tags(item.get('custom_footer_left', '')), clean_tags(item.get('custom_footer_right', '')),
            cost, weight)


def footer_rows(item):
    """Footer rows as the planner measures them: (texts, bottom margin in px)."""
    custom_left, custom_right, cost, weight = footer_texts(item)
    rows = []
    if custom_left or custom_right:
        rows.append(((custom_left, custom_right), 0.0))
    if cost or weight:
        rows.append(((str(cost), str(weight)), 0.0))
    return rows


class DatasetState:
    """What loading datasets gathers for enrichment: base items, type and property names, raw lookups."""
    def __init__(self):
        self.base_data_list = []
        self.raw_dict = {}
        self.type_map = {}
        self.prop_map = {}
        self.item_entry_dict = {}
        self.all_raw_global = []


def entry_key(item):
    """The name an entry is known by when the best source of each is kept. A subclass is known by its class's name
    too, and a class is never the same entry as a subclass: World of Warcraft's Demon Hunter has a subclass named
    Demon Hunter, and its Hunter one named Hunter, as the 2024 Ranger has. Any other entry, by its name. A version
    printed beside the leading one (merge_rule: unique by mechanics or lore) is known by its source too."""
    key = _entry_name(item)
    return f"{key}|variant|{item['_variant']}" if item.get('_variant') else key


def _entry_name(item):
    name = str(item.get('name', '')).lower().strip()
    kind = item.get('_data_type')
    if kind == 'subclass':
        return f"{name}|subclass|{str(item.get('className', '')).lower().strip()}"
    if kind == 'card':
        # A deck's card belongs to its deck: Balance is a card of the Deck of Many Things, of the Deck of Many More
        # Things and of the Deck of Several Things, and each deck needs its own.
        return f"{name}|card|{str(item.get('set', '')).lower().strip()}"
    if kind == 'class':
        # A reskin (World of Warcraft's Druid of the 2024 Druid) is a class of its own beside the one it reskins.
        if item.get('reskinOf'):
            return f"{name}|class|{str(item.get('source', '')).lower().strip()}"
        return f"{name}|class"
    return name


def load_dataset_entries(ds_info, state):
    """(primary file, normalized entries) of one dataset request: the best source of each name, unfiltered.

    generate_html builds its cards from these, and catalog_options lists filter values from them,
    so a filter option shown in the workbench always matches entries the deck would contain.
    """
    dataset_files = ds_info['file'] if isinstance(ds_info['file'], list) else [ds_info['file']]
    dataset_files = [resolve_dataset_path(f) for f in dataset_files]
    primary_file = dataset_files[0]

    raw_items = []
    for dataset_filename in dataset_files:
        raw_items.extend(get_dataset_items(dataset_filename))

    base_file = os.path.join(os.path.dirname(os.path.abspath(primary_file)), 'items-base.json')
    base_items = get_dataset_items(base_file) if os.path.exists(base_file) else []
    state.base_data_list.extend(base_items)

    magic_file = os.path.join(os.path.dirname(os.path.abspath(primary_file)), 'magicvariants.json')
    magic_items = get_dataset_items(magic_file) if os.path.exists(magic_file) else []

    all_raw = raw_items + base_items + magic_items
    state.all_raw_global.extend(all_raw)

    supplemental_data = {}
    for raw in all_raw:
        if isinstance(raw, dict) and not raw.get('_data_type'):
            for src_key, items_dict in raw.items():
                if isinstance(items_dict, dict):
                    for item_name, item_props in items_dict.items():
                        if isinstance(item_props, dict):
                            i_key = item_name.lower().strip()
                            if i_key not in supplemental_data:
                                supplemental_data[i_key] = {}
                            for k, v in item_props.items():
                                if isinstance(v, list):
                                    supplemental_data[i_key].setdefault(k, []).extend(v)
                                else:
                                    supplemental_data[i_key][k] = v

    for base in base_items:
        if not isinstance(base, dict): continue
        if base.get('_data_type') == 'itemType':
            abbr = base.get('abbreviation', '').split('|')[0].strip().upper()
            name = base.get('name', '').strip()
            if abbr and name: state.type_map[abbr] = name
        elif base.get('_data_type') == 'itemProperty':
            abbr = base.get('abbreviation', '').split('|')[0].strip().upper()
            name = base.get('name', '').strip()
            if not name and base.get('entries') and isinstance(base['entries'], list) and len(base['entries']) > 0:
                first_entry = base['entries'][0]
                if isinstance(first_entry, dict) and first_entry.get('name'):
                    name = first_entry.get('name')
            if abbr and name: state.prop_map[abbr] = name

    for base in base_items:
        if not isinstance(base, dict): continue
        if base.get('_data_type') == 'itemEntry' and 'entriesTemplate' in base:
            n = base.get('name', '').lower().strip()
            s = str(base.get('source', '')).lower().strip()
            if n:
                state.item_entry_dict[(n, s)] = base
                state.item_entry_dict[n] = base

    for item in all_raw:
        if not isinstance(item, dict): continue
        if 'name' in item:
            n, s = item['name'].lower().strip(), str(item.get('source', '')).lower().strip()
            state.raw_dict[(n, s)] = item; state.raw_dict[n] = item
            # And by kind (a subclass, by its class too), for _copy: the 2024 Ranger has a subclass and a subclass
            # feature both named Beast Master, and World of Warcraft's Hunter copies the subclass.
            kind = item.get('_data_type')
            if kind:
                state.raw_dict[(n, s, kind)] = item
                if kind == 'subclass':
                    class_name = str(item.get('className', '')).lower().strip()
                    state.raw_dict[(n, s, kind, class_name)] = item
                    # And by the class's source: a book prints a subclass for the 2014 class and a copy of it for the 2024
                    # one (Echo Knight), and the copy must find the original, not itself.
                    state.raw_dict[(n, s, kind, class_name, str(item.get('classSource', '')).lower().strip())] = item

    is_items_dataset = 'items' in os.path.basename(primary_file).lower()
    primary_raw_items = get_dataset_items(primary_file)
    items_to_process = all_raw if is_items_dataset else primary_raw_items

    from parser_utils import META_ONLY_DTYPES
    meta_types = META_ONLY_DTYPES

    versions = {}               # entry_key -> [(priority, normalized, raw, resolved)], in the order first met
    for item in items_to_process:
        if not isinstance(item, dict): continue
        if item.get('_data_type') in meta_types: continue
        # A subrace without a name only marks its race as printed whole (Half-Orc in the PHB): not a card of its own.
        if item.get('_data_type') == 'subrace' and not str(item.get('name') or '').strip(): continue

        resolved_item = resolve_copy(item, state.raw_dict)
        norm_item = normalize_item(resolved_item, state.raw_dict, state.item_entry_dict)
        if not norm_item: continue

        src = norm_item['source']
        name_key = entry_key(norm_item)
        dtype = norm_item.get('_data_type', '')
        current_priority = get_source_priority(src)

        priority_hook = SOURCE_PRIORITY_OVERRIDES.get(dtype)
        if priority_hook:
            override = priority_hook(src)
            if override is not None:
                current_priority = override

        pre_filter_hook = PRE_FILTER_HOOKS.get(dtype)
        if pre_filter_hook:
            pre_filter_hook(norm_item, primary_file, all_raw)

        versions.setdefault(name_key, []).append((current_priority, norm_item, item, resolved_item))
    # Which versions of each name are printed: the leading one, and any unique beside it (merge_rule).
    import merge_rule
    index = merge_rule.book_index(primary_file)
    return primary_file, [norm for found in versions.values() for norm in merge_rule.printed(found, index)]


def filter_values(norm_item, f_key):
    """The values of an entry that a filter on f_key compares (case-insensitively), as strings."""
    if f_key == 'rarity':
        item_val = str(norm_item.get('rarity', '')).lower().strip()
        return [item_val if item_val in {'common', 'uncommon', 'rare', 'very rare', 'legendary', 'artifact'} else 'none']
    if f_key == 'attunement':
        req = norm_item.get('reqAttune')
        if req is None and isinstance(norm_item.get('inherits'), dict):
            req = norm_item['inherits'].get('reqAttune')
        return ['yes' if req else 'no']
    if f_key == 'name':
        return [str(n) for n in (norm_item.get('filter_class_name') or [norm_item.get('name', '')])]
    item_val = norm_item.get(f_key)
    return [str(v) for v in item_val] if isinstance(item_val, list) else [str(item_val)]


def entry_passes(norm_item, filters):
    """True when, for every filter with allowed values, one of the entry's values is allowed."""
    for f_key, allowed in filters.items():
        if not allowed:
            continue
        allowed_upper = {str(v).upper() for v in allowed}
        if not any(value.upper() in allowed_upper for value in filter_values(norm_item, f_key)):
            return False
    return True


CARDS_PER_PAGE = 9


def page_markup(card_slots):
    """The rendered cards on Letter sheets, nine to a sheet, as generate_html lays them out."""
    markup = []
    for i in range(0, len(card_slots), CARDS_PER_PAGE):
        markup.append('<div class="page">')
        markup.extend(card_slots[i:i + CARDS_PER_PAGE])
        markup.append('</div>')
    return markup


def assemble_document(card_slots):
    """The deck generate_html makes, from its rendered cards (the slices of one category, in order)."""
    return "\n".join([_deck_head(), *page_markup(card_slots), _deck_script()])


def _deck_head():
    head = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head><meta charset="UTF-8"><title>Custom TTRPG Deck</title>
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Open+Sans:ital,wght@0,400;0,700;1,400;1,700&display=swap');
            * {{ box-sizing: border-box; }}
            body {{ font-family: 'Open Sans', sans-serif; background-color: #2b2b2b; margin: 0; padding: 20px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
            @media print {{ body {{ background-color: white; padding: 0; }} @page {{ size: letter; margin: 0; }} }}
            .page {{ width: 8.5in; height: 11in; display: grid; grid-template-columns: repeat(3, 2.5in); grid-template-rows: repeat(3, 3.5in); margin: 0 auto; padding: 0.25in 0.5in; page-break-after: always; background-color: white; }}
            .card-slot {{ width: 2.5in; height: 3.5in; display: flex; align-items: center; justify-content: center; position: relative; }}
            .card {{ position: relative; border-style: solid; border-width: 3px; border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; flex-shrink: 0; border-color: var(--primary); background-color: var(--bg); }}
            /* The background is drawn larger than the card's inside, about its centre, so that its frame line sits 2px
               inside the trim; what falls beyond the trim is clipped. A plate (pdf_layout) is cut to the inside already. */
            .card::before {{ content: ""; position: absolute; top: calc(-1 * var(--grow-y)); left: calc(-1 * var(--grow-x)); right: calc(-1 * var(--grow-x)); bottom: calc(-1 * var(--grow-y)); background-image: var(--bg-uri); background-size: 100% 100%; background-repeat: no-repeat; background-position: center; z-index: 0; }}
            .card::after {{ content: ""; position: absolute; top: 50%; left: 50%; width: 75%; height: 75%; transform: translate(-50%, -50%); background-color: var(--primary); mask-image: var(--watermark-uri); -webkit-mask-image: var(--watermark-uri); mask-size: contain; -webkit-mask-size: contain; mask-repeat: no-repeat; -webkit-mask-repeat: no-repeat; mask-position: center; -webkit-mask-position: center; z-index: 0; opacity: 0.25; pointer-events: none; }}
            .portrait {{ width: 2.5in; height: 3.5in; padding: __PORTRAIT_PADDING__; display: flex; flex-direction: column; --grow-x: __PORTRAIT_GROW_X__; --grow-y: __PORTRAIT_GROW_Y__; }}
            .landscape {{ width: 3.5in; height: 2.5in; transform: rotate(-90deg); padding: __LANDSCAPE_PADDING__; display: flex; flex-direction: column; --grow-x: __LANDSCAPE_GROW_X__; --grow-y: __LANDSCAPE_GROW_Y__; }}
            .header, .header-divider, .content-wrapper {{ position: relative; z-index: 1; width: 100%; }}
            /* The header and footer keep inside the background's corner brackets. The icon spans both rows of the header:
               the title (row 1) and the divider under it (row 2, which grows with the icon), so the text starts below
               whichever of the two reaches lower. */
            .header {{ display: grid; grid-template-columns: auto minmax(0, 1fr); grid-template-rows: auto 1fr; align-items: start; column-gap: 12px; padding: 0; }}
            .portrait .header {{ margin: __PORTRAIT_HEADER_MARGIN__; width: auto; }}
            .landscape .header {{ margin: __LANDSCAPE_HEADER_MARGIN__; width: auto; }}
            .header > .icon {{ grid-column: 1; grid-row: 1 / span 2; }}
            .header > .title-box {{ grid-column: 2; grid-row: 1; }}
            .content-wrapper {{ flex-grow: 1; overflow: hidden; display: flex; flex-direction: column; padding: 0; min-height: 0; }}
            .icon {{ width: 34px; height: 34px; flex-shrink: 0; background-color: var(--primary); mask-image: var(--icon-uri); -webkit-mask-image: var(--icon-uri); mask-size: contain; -webkit-mask-size: contain; mask-repeat: no-repeat; -webkit-mask-repeat: no-repeat; mask-position: center; -webkit-mask-position: center; }}
            .title-box {{ flex-grow: 1; min-width: 0; display: flex; flex-direction: column; }}
            .title {{ font-size: 12px; font-weight: bold; text-transform: uppercase; margin: 0; line-height: 1.1; color: var(--primary); word-wrap: break-word; }}
            .meta {{ display: flex; justify-content: space-between; font-size: 8px; font-weight: bold; margin-top: 4px; color: var(--primary); }}
            .meta span {{ min-width: 0; overflow-wrap: anywhere; }}
            .content-inner {{ width: 100%; min-width: 0; height: max-content; overflow-wrap: anywhere; word-wrap: break-word; padding-bottom: 2px; }}
            .content-inner p {{ margin: 0 0 0.4em 0; color: #111111; break-inside: auto; overflow-wrap: anywhere; }}
            .card-list {{ margin: 0 0 0.4em 0; padding-left: 1.2em; color: #111111; }}
            .card-nested {{ margin: 0 0 0.4em 0; color: #111111; break-after: avoid; }}
            .content-inner > :first-child {{ margin-top: 0 !important; }}  /* a card's first heading starts at the top */
            .card-strong {{ color: var(--primary); }}
            
            .card-table-block {{ display: block; width: 100%; max-width: 100%; break-inside: avoid; }}
            .card-table {{ border-color: var(--primary); color: #111111; width: 100%; table-layout: auto; border-collapse: collapse; margin-bottom: 0.4em; }}
            .card-table th, .card-table td {{ border-color: var(--primary); border: 1px solid; padding: 2px 4px 1px; line-height: __CELL_LINE__; text-align: left; font-size: var(--cell-size, 0.9em) !important; font-family: var(--cell-font, inherit); min-width: 0; max-width: 100%; word-wrap: break-word; white-space: normal; vertical-align: top; }}
            .card-table th {{ color: var(--primary); background-color: rgba(0,0,0,0.05); }}
            .card-table.compact th, .card-table.compact td {{ padding-top: 1px; padding-bottom: 1px; }}
            .card-table tr {{ break-inside: avoid; page-break-inside: avoid; }}
            .card-table thead {{ display: table-row-group; break-after: avoid; }}
            .card-table tbody tr:nth-child(even) {{ background-color: color-mix(in srgb, var(--primary) 10%, transparent); }}
            
            .auto-w {{ width: 1%; white-space: nowrap !important; }}  /* the fit script's setColumns knows these two widths */
            .text-center {{ text-align: center !important; }}
            .text-right {{ text-align: right !important; }}
            .text-left {{ text-align: left !important; }}
            .border-0 {{ border: none !important; }}
            .col-2 {{ width: 16.666% !important; }}
            
            /* Under the title, across the header, but clear of the icon beside it. */
            .header > .header-divider {{ grid-column: 1 / -1; grid-row: 2; justify-self: center; width: min(2in, calc(100% - 2 * (var(--icon-size, 34px) + 3px))); }}
            .header-divider {{ display: block; width: min(2in, 100%); max-width: 2in !important; height: 10px !important; flex-shrink: 0; margin: 1px auto 6px; background-color: var(--primary); mask-image: var(--divider-uri); -webkit-mask-image: var(--divider-uri); mask-size: 100% 100%; -webkit-mask-size: 100% 100%; mask-repeat: no-repeat; -webkit-mask-repeat: no-repeat; mask-position: center; -webkit-mask-position: center; }}
            .icon.drawn, .header-divider.drawn {{ background-color: transparent; mask-image: none; -webkit-mask-image: none; }}
            .icon.drawn > svg, .header-divider.drawn > svg {{ display: block; width: 100%; height: 100%; color: var(--primary); }}
            .card.drawn-watermark::after {{ content: none; }}
            .card > svg.watermark {{ position: absolute; top: 50%; left: 50%; width: 75%; height: 75%; transform: translate(-50%, -50%); color: var(--primary); z-index: 0; opacity: 0.25; pointer-events: none; }}
            .card.stripe-copy {{ position: absolute; margin: 0; pointer-events: none; z-index: 2; }}
            .card-footer {{ display: flex; flex-direction: column; margin-top: auto; padding-top: 2px; line-height: __FOOTER_LINE__; color: var(--primary); font-size: 8px; font-weight: bold; z-index: 1; border-top: 1px solid transparent; }}
            .portrait .card-footer {{ margin: auto __PORTRAIT_FOOTER_SIDE__ __PORTRAIT_FOOTER_BOTTOM__; }}
            .landscape .card-footer {{ margin: auto __LANDSCAPE_FOOTER_SIDE__ __LANDSCAPE_FOOTER_BOTTOM__; }}
            /* An enlarged price symbol does not make its line taller. */
            .card-footer [style*="font-size: 1.4em"] {{ line-height: 0; }}
        </style>
    </head><body>"""
    px = lambda value: f'{value:g}px'
    for layout in ('portrait', 'landscape'):
        name, (vertical, horizontal), nest = layout.upper(), card_layout.PADDING[layout], card_layout.NEST[layout]
        grow_y, grow_x = card_layout.BACKGROUND_GROW[layout]
        for key, value in (('PADDING', f'{px(vertical)} {px(horizontal)}'), ('GROW_X', px(grow_x)), ('GROW_Y', px(grow_y)),
                           ('HEADER_MARGIN', f"{px(nest['top'])} {px(nest['header_side'])} 0"),
                           ('FOOTER_SIDE', px(nest['footer_side'])), ('FOOTER_BOTTOM', px(nest['bottom']))):
            head = head.replace(f'__{name}_{key}__', value)
    return head.replace('__FOOTER_LINE__', f'{card_layout.FOOTER_LINE:g}').replace('__CELL_LINE__', f'{card_layout.CELL_LINE:g}')


def _deck_script():
    return """
        <script>
            window.onload = async function() {
                const MAX_BODY_SIZE = __MAX_BODY_SIZE__;
                const VALID_SIZES = [11.5, 11.25, 11.0, 10.75, 10.5, 10.25, 10.0, 9.75, 9.5, 9.25, 9.0, 8.75, 8.5, 8.25, 8.0, 7.75, 7.5, 7.25, 7.0, 6.75, 6.5, 6.25, 6.0, 5.75, 5.5, 5.25, 5.0, 4.75, 4.5].filter(size => size <= MAX_BODY_SIZE);
                const MIN_SIZE = VALID_SIZES[VALID_SIZES.length - 1]; 
                // Every font size is a whole number of quarter pixels, rounded down. They are the only
                // sizes that Windows and Android draw alike: Chromium cuts a font size to 1/100 px and
                // Android's text engine then cuts it to 1/64 px (9.88px is drawn at 9.875px there), which
                // moved letters apart between the two platforms. Rounding down keeps the title, the type
                // line, the footer and table cells within the room they had.
                const snap = (size) => Math.floor(size * 4 + 1e-6) / 4;
                // Each size has its own Open Sans family whose line metrics are fixed for that size
                // (the app's font stylesheet defines them; see render_assets.font_css), so Android
                // puts every baseline where Windows does. A browser that shows the deck with Google's
                // own stylesheet has no such families and uses plain Open Sans.
                const face = (size) => "'Open Sans " + size + "px', 'Open Sans', sans-serif";
                await Promise.all([...document.fonts].filter(item => /Open Sans [0-9]/.test(item.family)).map(item => item.load().catch(() => null)));
                // Table columns. The browser works their widths out in fractions and then rounds, and
                // Chromium versions round differently: the desktop exporter's and an older Android
                // WebView disagree by 1/64 px on some tables, which moves every letter in them. So the
                // columns are set here, by the arithmetic the browser uses (the CSS width distribution)
                // on what every version measures alike: the table's width, each column's width with
                // nothing wrapped, the width of its widest wrapped line, and the padding and borders
                // around it. (A column's narrowest width is not asked of the browser, because versions
                // round that differently too.) Each width is
                // rounded down to 1/64 px and the last column that takes up slack gets the rest, as in
                // the desktop exporter's Chromium, whose tables this leaves as they were. A table whose
                // widths the arithmetic does not reproduce, or that does not come out as set, is left
                // to the browser.
                const sum = (values) => values.reduce((total, value) => total + value, 0);
                const lines = document.createRange();
                const textWidth = (cell) => {
                    let left = Infinity, right = -Infinity;
                    lines.selectNodeContents(cell);
                    for (const box of lines.getClientRects()) if (box.width) { left = Math.min(left, box.left); right = Math.max(right, box.right); }
                    return right > left ? right - left : 0;
                };
                // Per column: the first cell that spans only it, that cell's width, and the widest text in such cells.
                // withText: also the widest wrapped line in each column (only the min-content measurement uses it).
                const measureColumns = (table, withText = false) => {
                    const first = [], cells = [], text = [];
                    for (const row of table.rows) { let index = 0; for (const cell of row.cells) {
                        if (cell.colSpan === 1) { if (!first[index]) { first[index] = cell; cells[index] = cell.getBoundingClientRect().width; } if (withText) text[index] = Math.max(text[index] || 0, textWidth(cell)); }
                        index += cell.colSpan; } }
                    const count = Math.max(0, ...[...table.rows].map(row => sum([...row.cells].map(cell => cell.colSpan))));
                    for (let index = 0; index < count; index++) if (!first[index]) return null;
                    return count ? {first, cells, text} : null;
                };
                // What a cell is wider than its content by: its padding and its share of the borders.
                const ruler = document.createElement('div');
                // One ruler in each column's first cell, all at once: an empty block changes no column or row, so each
                // reads what it would alone, and the table is laid out once for all of them instead of once a column.
                const around = (cells) => {
                    const rulers = cells.map(cell => cell.appendChild(ruler.cloneNode()));
                    const widths = cells.map((cell, index) => cell.getBoundingClientRect().width - rulers[index].getBoundingClientRect().width);
                    rulers.forEach(placed => placed.remove());
                    return widths;
                };
                const share = (total, low, high, percent) => {
                    const wanted = low.map((value, index) => percent[index] ? Math.max(value, percent[index] / 100 * total) : value);
                    if (total <= sum(low)) return low.slice();
                    if (total <= sum(wanted)) return low.map((value, index) => value + (wanted[index] - value) * (total - sum(low)) / (sum(wanted) - sum(low)));
                    const top = high.map((value, index) => percent[index] ? wanted[index] : value);
                    if (total <= sum(top)) return wanted.map((value, index) => value + (top[index] - value) * (total - sum(wanted)) / (sum(top) - sum(wanted)));
                    const flexible = sum(high.filter((value, index) => !percent[index])), excess = total - sum(top);
                    return top.map((value, index) => value + (flexible ? (percent[index] ? 0 : excess * high[index] / flexible) : excess * percent[index] / sum(percent)));
                };
                const releaseColumns = (table) => { table.querySelectorAll(':scope > colgroup.fitted-columns').forEach(group => group.remove()); table.style.removeProperty('table-layout'); };
                const setColumns = (table) => {
                    releaseColumns(table);
                    const natural = measureColumns(table), kept = table.style.width;
                    if (!natural) return;
                    const extra = around(natural.first);
                    table.style.width = 'max-content'; const unwrapped = measureColumns(table);
                    table.style.width = 'min-content'; const wrapped = measureColumns(table, true);
                    table.style.width = kept;
                    const widths = columnWidths(table, natural, extra, unwrapped, wrapped);
                    if (!widths) return;
                    placeColumns(table, widths);
                    if (measureColumns(table).cells.some((value, index) => Math.abs(value - widths[index]) > 0.001)) releaseColumns(table);
                };
                const columnWidths = (table, natural, extra, unwrapped, wrapped) => {
                    const high = unwrapped.cells, low = wrapped.text.map((value, index) => value + extra[index]);
                    // The widths the stylesheet gives the .auto-w and .col-2 cells, in percent.
                    const percent = high.map(() => 0);
                    for (const row of table.rows) { let index = 0; for (const cell of row.cells) {
                        if (cell.colSpan === 1) { if (cell.matches('.auto-w')) percent[index] = Math.max(percent[index], 1); if (cell.matches('.col-2')) percent[index] = Math.max(percent[index], 16.666); }
                        index += cell.colSpan; } }
                    const total = sum(natural.cells), widths = share(total, low, high, percent).map(value => Math.floor(value * 64 + 1e-9) / 64);
                    const last = percent.lastIndexOf(0) < 0 ? widths.length - 1 : percent.lastIndexOf(0);
                    widths[last] = 0; widths[last] = total - sum(widths);
                    // The browser's own widths are these to within its rounding; anything further off is a table this arithmetic does not describe.
                    if (widths.some((value, index) => Math.abs(value - natural.cells[index]) > 3 / 64)) return null;
                    return widths;
                };
                const placeColumns = (table, widths) => {
                    const group = document.createElement('colgroup'); group.className = 'fitted-columns';
                    for (const value of widths) { const column = document.createElement('col'); column.style.width = value + 'px'; group.append(column); }
                    table.prepend(group); table.style.tableLayout = 'fixed';
                };
                // Only where one CSS pixel is one device pixel, as in both PDF exporters: elsewhere the browser rounds to other fractions.
                const exactPixels = window.devicePixelRatio === 1 && (parseFloat(getComputedStyle(document.documentElement).zoom) || 1) === 1;
                // Each card is fitted on its own terms, but every card of the page takes each step at once: all are
                // given their next size, then all are measured, so the page is laid out once a step instead of once a
                // card a step. A card keeps to its own box, so none measures differently for the others changing too.
                const jobs = [];
                document.querySelectorAll('.card').forEach(card => {
                    const wrapper = card.querySelector('.content-wrapper'), inner = card.querySelector('.content-inner'), header = card.querySelector('.header'), divider = card.querySelector('.header-divider'), title = card.querySelector('.title'), meta = card.querySelector('.meta'), icon = card.querySelector('.icon'), footer = card.querySelector('.card-footer');
                    if (!wrapper || !inner) return;
                    const enlarged = [...card.querySelectorAll('.card-footer [style*="font-size: 1.4em"]')];
                    const isLandscape = card.classList.contains('landscape');
                    // A landscape card is measured upright. A transform moves a box without laying anything
                    // out again, so the card stays upright for the whole fit and is turned back at the end.
                    if (isLandscape) card.style.setProperty('transform', 'none', 'important');
                    const isOverflowing = () => {
                        let overflows = inner.scrollHeight > wrapper.clientHeight || inner.scrollWidth > wrapper.clientWidth;
                        if (!overflows) {
                            const wRect = wrapper.getBoundingClientRect(), tables = inner.querySelectorAll('.card-table-block');
                            for (let i = 0; i < tables.length; i++) {
                                const tRect = tables[i].getBoundingClientRect();
                                if (tRect.bottom > wRect.bottom + 1.5 || tables[i].scrollWidth > tables[i].clientWidth + 1.5) { overflows = true; break; }
                            }
                        }
                        return overflows;
                    };
                    const applySize = (size) => {
                        const ratio = (size - MIN_SIZE) / (11.5 - MIN_SIZE);
                        const small = snap(Math.max(size * 0.70, 6.3));
                        inner.style.setProperty('font-size', size + 'px', 'important');
                        inner.style.setProperty('font-family', face(size));
                        inner.style.setProperty('--cell-size', snap(size * 0.9) + 'px');
                        inner.style.setProperty('--cell-font', face(snap(size * 0.9)));
                        inner.style.setProperty('line-height', (1.1 + ratio * 0.25).toFixed(2), 'important');
                        if (footer) { footer.style.setProperty('font-size', small + 'px', 'important'); footer.style.setProperty('font-family', face(small)); enlarged.forEach(mark => { mark.style.setProperty('font-size', snap(small * 1.4) + 'px'); mark.style.setProperty('font-family', face(snap(small * 1.4))); }); }
                        if (title) { title.style.setProperty('font-size', snap(Math.max(size * 1.04, 7)) + 'px', 'important'); title.style.setProperty('font-family', face(snap(Math.max(size * 1.04, 7)))); title.style.setProperty('line-height', (0.95 + ratio * 0.15).toFixed(2), 'important'); }
                        if (meta) { meta.style.setProperty('font-size', small + 'px', 'important'); meta.style.setProperty('font-family', face(small)); meta.style.setProperty('margin-top', (ratio * 4).toFixed(1) + 'px', 'important'); }
                        if (icon) { icon.style.setProperty('width', Math.max(size * 2.9, 12) + 'px', 'important'); icon.style.setProperty('height', Math.max(size * 2.9, 12) + 'px', 'important'); }
                        // The divider keeps clear of the icon beside it (--icon-size), 1px under the title.
                        if (header) { header.style.setProperty('column-gap', Math.max(size * 1.0, 2) + 'px', 'important'); header.style.setProperty('--icon-size', Math.max(size * 2.9, 12) + 'px'); }
                        if (divider) { divider.style.setProperty('height', (3 + ratio * 7).toFixed(1) + 'px', 'important'); divider.style.setProperty('margin', '__DIVIDER_GAP__px auto ' + (0.5 + ratio * 5.5).toFixed(1) + 'px', 'important'); }
                    };
                    const tables = exactPixels ? [...inner.querySelectorAll('table.card-table')] : [];
                    tables.forEach(releaseColumns);
                    jobs.push({card, isLandscape, isOverflowing, applySize, tables,
                        // Whether the card fits, how tall its text is and how much room there is (the text box is as tall as its text).
                        measure: () => ({fits: !isOverflowing(), need: inner.scrollHeight, have: wrapper.clientHeight})});
                });
                const count = VALID_SIZES.length;
                const lineHeight = (size) => 1.1 + (size - MIN_SIZE) / (11.5 - MIN_SIZE) * 0.25;
                // The largest size that fits. Larger text never fits where smaller text overflowed, so any search
                // that brackets the change from overflowing to fitting finds the size a walk down from the largest
                // would; only the sizes tried differ. Each try says how tall the text came out, and text grows with
                // the square of its size and with its line height, so the next size tried is the largest expected to
                // fit, within what the tries so far bracket. After four tries the bracket is halved instead. 2.8
                // layouts a card, where halving alone took 3.8 and a walk 7. A generator: it yields each index to
                // try, is sent how the card measured there, and returns the index found (count: none fits).
                function* search(guess) {
                    let low = -1, high = count, probe = guess, tries = 0;   // VALID_SIZES[low] overflows, VALID_SIZES[high] fits
                    for (;;) {
                        const result = yield probe; tries++;
                        if (result.fits) high = probe; else low = probe;
                        if (high - low <= 1) return high;
                        if (tries > 3 || !(result.need > 0)) { probe = (low + high) >> 1; continue; }
                        const size = VALID_SIZES[probe], grown = (index) => result.need * (VALID_SIZES[index] / size) ** 2 * lineHeight(VALID_SIZES[index]) / lineHeight(size);
                        // The largest size expected to fit; the size above it, expected to overflow, is tried first, so the
                        // search usually ends on the size it settles on and the card need not be laid out at it again.
                        let fit = low + 1;
                        while (fit < high && grown(fit) > result.have) fit++;
                        probe = fit - 1 > low ? fit - 1 : fit;
                    }
                }
                const fitAll = (group, guess) => {
                    let active = group.map(job => { const steps = search(guess(job)); return {job, steps, next: steps.next()}; });
                    while (active.length) {
                        active.forEach(entry => entry.job.applySize(VALID_SIZES[entry.next.value]));
                        active.forEach(entry => { entry.next = entry.steps.next(entry.job.measure()); if (entry.next.done) entry.job.step = entry.next.value; });
                        active = active.filter(entry => !entry.next.done);
                    }
                };
                // Where each search starts. The exporters supply window.fitGuess (pdf_layout.FIT_CARDS): the size a card's
                // text is expected to settle on; the search starts one size above it, the size expected to overflow, so a
                // good guess costs two layouts. Without it, the page's first card of each orientation is fitted alone, from
                // the largest size (or from where the other orientation's first card settled), and the rest start where it
                // settled: such cards are much alike.
                if (typeof window.fitGuess === 'function') {
                    fitAll(jobs, job => Math.max(0, Math.min(count - 1, window.fitGuess(job.card, VALID_SIZES) - 1)));
                } else {
                    const settled = {};
                    for (const job of jobs) if (!(job.isLandscape in settled)) { fitAll([job], () => settled.false ?? settled.true ?? 0); settled[job.isLandscape] = Math.min(job.step, count - 1); job.first = true; }
                    fitAll(jobs.filter(job => !job.first), job => settled[job.isLandscape]);
                }
                // Every card at its size, then every table's columns as setColumns sets them, each measurement taken for all tables in one layout.
                jobs.forEach(job => job.applySize(VALID_SIZES[Math.min(job.step, count - 1)]));
                const states = jobs.flatMap(job => job.tables).map(table => ({table, natural: measureColumns(table), kept: table.style.width})).filter(state => state.natural);
                const rulers = states.map(state => state.natural.first.map(cell => cell.appendChild(ruler.cloneNode())));
                states.forEach((state, index) => { state.extra = state.natural.first.map((cell, column) => cell.getBoundingClientRect().width - rulers[index][column].getBoundingClientRect().width); });
                rulers.flat().forEach(placed => placed.remove());
                states.forEach(state => { state.table.style.width = 'max-content'; }); states.forEach(state => { state.unwrapped = measureColumns(state.table); });
                states.forEach(state => { state.table.style.width = 'min-content'; }); states.forEach(state => { state.wrapped = measureColumns(state.table, true); });
                const placed = [];
                states.forEach(state => { state.table.style.width = state.kept; const widths = columnWidths(state.table, state.natural, state.extra, state.unwrapped, state.wrapped); if (widths) placed.push([state.table, widths]); });
                placed.forEach(([table, widths]) => placeColumns(table, widths));
                placed.forEach(([table, widths]) => { if (measureColumns(table).cells.some((value, index) => Math.abs(value - widths[index]) > 0.001)) releaseColumns(table); });
                // Set columns are the browser's own to within 1/64 px. Should that ever push a card over, smaller sizes are tried with their columns set.
                for (const job of jobs) {
                    let step = job.step;
                    while (job.tables.length && job.isOverflowing() && ++step < count) { job.tables.forEach(releaseColumns); job.applySize(VALID_SIZES[step]); job.tables.forEach(setColumns); }
                }
                jobs.forEach(job => { if (job.isLandscape) job.card.style.removeProperty('transform'); });
                // A card split between rarities (--stripe-colours): a copy of it per further rarity, in that colour, stacked on it, and
                // each clipped to its diagonal band (where x/w + y/h falls in its share of 0..2), so everything in the rarity's colour
                // changes colour where a band does. The copies are hidden from assistive technology; pdf_draw.js draws from them.
                document.querySelectorAll('.card.stripe-copy').forEach(copy => copy.remove());
                for (const card of document.querySelectorAll('.card')) {
                    const colours = getComputedStyle(card).getPropertyValue('--stripe-colours').split('|').map(c => c.trim()).filter(Boolean);
                    if (colours.length < 2) continue;
                    const n = colours.length, w = card.offsetWidth, h = card.offsetHeight;
                    // The card whole; each copy from 1 px before its band to the far corner, over it. A copy's own parchment hides
                    // all beneath it, so nothing shows twice, and every band edge lies over an opaque layer (no seam).
                    // A mask with a hard stop (linear-gradient to bottom right: its 50% line runs corner to corner, so a band starts
                    // at i/n of it), 1 px early. Chromium's clip-path edges left a light seam over the card beneath; a mask's don't.
                    const band = i => { const stop = `calc(${100 * i / n}% - 1px)`;
                        return `linear-gradient(to bottom right, transparent ${stop}, #000 ${stop})`; };
                    card.style.setProperty('--primary', colours[0]); card.style.removeProperty('clip-path');
                    for (let i = 1; i < n; i++) {
                        const copy = card.cloneNode(true);
                        copy.classList.add('stripe-copy'); copy.setAttribute('aria-hidden', 'true');
                        copy.style.setProperty('--primary', colours[i]); copy.style.webkitMaskImage = copy.style.maskImage = band(i);
                        copy.style.left = card.offsetLeft + 'px'; copy.style.top = card.offsetTop + 'px';
                        card.parentElement.appendChild(copy);
                    }
                }
                // Fitted: the deck viewer shows a sheet only now (before, its text shows at full size for a moment).
                document.documentElement.dataset.fitted = 'true';
            };
        </script></body></html>""".replace('__MAX_BODY_SIZE__', str(card_layout.MAX_FONT)).replace('__DIVIDER_GAP__', f'{card_layout.DIVIDER_GAP:g}')


# Called with (items planned, items) every 20 items while a deck's cards are planned, when set
# (generate_progress.task): the workbench's countdown. Reporting only; the cards don't change.
PROGRESS = None


def deck_group(item):
    """The coarse group a card is counted under in the deck's summary: an item's rarity, a creature's
    type, a spell's level, anything else its type line."""
    kind = item.get('_data_type')
    if kind in ('item', 'baseitem', 'magicvariant', 'itemGroup'):
        rarity = str(item.get('rarity') or 'none').strip().lower()
        return 'Mundane' if rarity == 'none' else rarity.title()
    if kind == 'monster':
        t = item.get('type')
        if isinstance(t, dict):
            t = t.get('type')
        return str(t).title() if isinstance(t, str) and t else 'Other'
    if kind == 'spell':
        level = item.get('level')
        if isinstance(level, int):
            return 'Cantrip' if level == 0 else f'Level {level}'
    return (item.get('meta_left') or '').strip() or str(kind or 'Other').capitalize()


def generate_html(payload, output_html_path=None, document_only=False, items_slice=None, prepared=None):
    """The deck for a request. With document_only the deck is returned as result['document']
    and no file is written: deck_build merges a request's categories in memory.
    With items_slice (k, n) only slice k of n of its items is made, as card slots; `prepared`, given, is
    that slice's items already (slice_items of prepare_items), so they are not read and prepared again."""
    try:
        return _generate_html(payload, output_html_path, document_only, items_slice, prepared)
    finally:
        # What the planner measured is kept only while one category is made: a phone generating in
        # several processes, then exporting, has no memory to keep a library's measurements in.
        card_layout.clear_caches()
        from parser_classes import clear_books
        from parser_decks import clear_references
        clear_books()
        clear_references()


def slice_items(prepared, k, n):
    """Slice k of n of prepare_items' items, by position: the slices together are exactly the items."""
    items = prepared['items']
    return dict(prepared, items=items[len(items) * k // n:len(items) * (k + 1) // n])


def _rendered(entries):
    return "".join(parse_entry_to_html(entry) for entry in entries)


def _copy_with_entries(item, entries):
    """copy.deepcopy(item) with `entries` as its entries: its own are not copied only to be replaced."""
    copied = copy.deepcopy({key: (None if key == 'entries' else value) for key, value in item.items()})
    copied['entries'] = entries
    return copied


def _generate_html(payload, output_html_path, document_only, items_slice, prepared):
    if output_html_path is None:
        output_html_path = "Custom_Deck_Cards.html"

    custom_assets = payload.get('customAssets', {})
    selected_assets = payload.get('selectedAssets', {})
    if prepared is None:
        prepared = prepare_items(payload)
        if prepared is None:
            return {"card_count": 0}
        if items_slice is not None:
            prepared = slice_items(prepared, *items_slice)
    condensed_items, unique_item_count, type_counts = prepared['items'], prepared['item_count'], prepared['type_counts']
    return _build_deck(condensed_items, unique_item_count, type_counts, custom_assets, selected_assets,
                       output_html_path, document_only, items_slice)


def prepare_items(payload):
    """What a request's cards are made from, the same for every slice: {'items': its items in deck order (read,
    enriched, grouped, condensed and split, not yet planned into cards), 'item_count', 'type_counts'}; None
    when it has none."""
    items = []
    state = DatasetState()
    datasets_req = payload.get('datasets', [])
    if not datasets_req: return None

    for ds_info in datasets_req:
        primary_file, entries = load_dataset_entries(ds_info, state)
        filters = ds_info.get('filters', {})
        for norm_item in entries:
            if not entry_passes(norm_item, filters): continue
            norm_item['_origin_file'] = primary_file
            items.append(norm_item)

    base_data_list, raw_dict, type_map = state.base_data_list, state.raw_dict, state.type_map
    prop_map, all_raw_global = state.prop_map, state.all_raw_global

    if not items: return None

    unique_items = {}
    for item in items:
        if not isinstance(item, dict): continue
        name_key = entry_key(item)
        source = item.get('source', '')
        origin_file = item.get('_origin_file', '')
        dedup_key = f"{origin_file}_{name_key}"
        
        current_priority = get_source_priority(source)
        if dedup_key not in unique_items or current_priority < get_source_priority(unique_items[dedup_key].get('source', '')):
            enriched = route_and_enrich(item, base_data_list, type_map, prop_map, raw_dict, all_raw_global)
            if isinstance(enriched, dict) and '_origin_file' not in enriched:
                enriched['_origin_file'] = origin_file
            unique_items[dedup_key] = enriched
    
    # Only entities routed to the items parser may enter item-family grouping.
    non_item_types = {
        'facility', 'bastion', 'bastions', 'action', 'actions', 'condition',
        'conditions', 'disease', 'diseases', 'status', 'deck', 'decks', 'card', 'cards',
        'deity', 'deities', 'psionic', 'psionics', 'vehicle', 'vehicles',
        'vehicleUpgrade', 'feat', 'feats', 'race', 'races', 'subrace', 'subraces',
        'spell', 'spells', 'class', 'subclass', 'skill', 'skills',
        'optionalfeature', 'optionalfeatures', 'language', 'languages',
        'background', 'backgrounds', 'monster',
    }
    grouped_items = {}
    for item in unique_items.values():
        if item.get('_data_type') in non_item_types:
            base_name, variant_key, variant_type = item.get('name', 'Unknown'), None, None
        else:
            base_name, variant_key, variant_type = extract_variant_name(item.get('name', 'Unknown'))
        base_key = base_name.lower().strip()
        origin_file = item.get('_origin_file', '')
        group_key = f"{origin_file}_{base_key}"
        if item.get('_data_type') in non_item_types:
            group_key = (origin_file, item['_data_type'], base_key)
            if item['_data_type'] in ('class', 'subclass', 'card'):     # as entry_key tells them apart
                group_key = (origin_file, item['_data_type'], entry_key(item))
        if item.get('_variant'):                                       # a version printed beside the leading one
            group_key = (group_key, item['_variant'])
        
        if group_key not in grouped_items: grouped_items[group_key] = {'variants': {}, 'base': None, 'variant_type': None}
        if variant_type:
            # Two printings of one variant (the 2014 Ring of Air Elemental Command and the 2024 Ring of
            # Elemental Command (Air)): the preferred source's, as for same-named items above, not the last read.
            held = grouped_items[group_key]['variants'].get(variant_key)
            if held is None or get_source_priority(item.get('source', '')) < get_source_priority(held.get('source', '')):
                grouped_items[group_key]['variants'][variant_key] = item
            if grouped_items[group_key]['variant_type'] is None: grouped_items[group_key]['variant_type'] = variant_type
        else: grouped_items[group_key]['base'] = item
        
    condensed_items = []
    # Each base item's entries, flattened and rendered here, are what the title check below renders again
    # when the item comes to it unchanged: kept by item, with the entries they were made from.
    rendered = {}
    for group in grouped_items.values():
        base_item, variants, v_type = group['base'], group['variants'], group['variant_type']
        base_has_text = False
        if base_item:
            b_entries = base_item.get('entries', [])
            b_flat = flatten_entries(b_entries)
            b_html = _rendered(b_flat)
            rendered[id(base_item)] = (base_item, b_entries, b_flat, b_html)
            b_txt = re.sub(r'<[^>]+>', '', b_html).strip()
            if b_txt or any(isinstance(x, dict) and x.get('type') == 'table' for x in b_flat):
                base_has_text = True
                
        if base_has_text and not entry_is_placeholder(base_item.get('entries', [])):
            condensed_items.append(base_item)
            
        if variants:
            b_keys = sorted(list(variants.keys()))
            if v_type == 'bonus' and len(b_keys) > 1:
                # Keep the established bonus/rarity/price family rule, but never
                # replace different printed rules or requirements with the first.
                signatures = set()
                for key in b_keys:
                    variant = variants[key]
                    entries = replace_bonus_text(variant.get('entries', []), key, '__BONUS__')
                    # Price-table display amounts vary with rarity, just like
                    # the prices already combined by the existing family rule.
                    encoded = json.dumps(entries, ensure_ascii=False)
                    encoded = re.sub(r'(\{@table (?:Magic Item Values by Rarity|Magic Item Rarities and Values)(?:;[^{}|]+)?\|[^{}|]*\|)\d[\d,.]*\s+(?:cp|sp|ep|gp|pp)(?=\})', r'\1__PRICE__', encoded, flags=re.I)
                    entries = json.loads(encoded)
                    rules = ''.join(parse_entry_to_html(entry) for entry in flatten_entries(entries))
                    footer = FOOTER_RENDERERS['_items'](variant)
                    signatures.add((rules, clean_tags(variant.get('meta_left', '')),
                                    clean_tags(variant.get('custom_footer_left', '')),
                                    clean_tags(variant.get('custom_footer_right', '')), footer[1]))
                if len(signatures) > 1:
                    condensed_items.extend(variants.values())
                    continue
                b_str = f"{b_keys[0]} or {b_keys[-1]}" if len(b_keys) == 2 else ", ".join(b_keys[:-1]) + f", or {b_keys[-1]}"
                ni = copy.deepcopy(variants[b_keys[0]])
                ni['name'] = f"{extract_bonus_name(ni['name'])[0]}, {b_str}"
                ni['entries'] = replace_bonus_text(ni['entries'], b_keys[0], b_str)
                # One card for the family shows every variant's rarity and price, not the first's.
                from variant_merge import combine_bonus_family
                combine_bonus_family(ni, [variants[key] for key in b_keys])
                condensed_items.append(ni)
            elif v_type in ('level', 'element'):
                # Every variant's text is kept (variant_merge): what they say alike once, what differs for each.
                from variant_merge import base_additions, belongs, combine_values, family_cards
                if base_has_text and not entry_is_placeholder(base_item.get('entries', [])):
                    # The family's own card was added above; it gains what its variants say differently and
                    # their rarities and prices. Items only named like a variant (Javelin of Lightning beside
                    # the plain Javelin) are not the family's: each keeps its own card.
                    # A group (an itemGroup listing its items) takes them only when every item it lists is one of these
                    # variants: Belt of Giant Strength lists six belts and only Fire is named like a variant, so each belt
                    # keeps its own card, as its siblings do.
                    listed = {str(name).split('|')[0].strip().lower() for name in base_item.get('items') or []}
                    whole = not listed or listed <= {str(item.get('name', '')).strip().lower() for item in variants.values()}
                    members = {key: item for key, item in variants.items() if whole and belongs(base_item, item)}
                    card = {**condensed_items[-1], 'entries': list(base_item.get('entries', [])) + base_additions(base_item, members)}
                    combine_values(card, [base_item] + [members[key] for key in sorted(members)])
                    condensed_items[-1] = card
                    condensed_items.extend(variants[key] for key in b_keys if key not in members)
                else:
                    condensed_items.extend(family_cards(variants, v_type, extract_variant_name(variants[b_keys[0]]['name'])[0]))
            else: condensed_items.extend(variants.values())
    
    seen_titles, final_list = set(), []
    for item in condensed_items:
        # A subclass's title is its class's too: World of Warcraft's Priest takes the Cleric's Life Domain word for
        # word, and the Priest's card is kept beside the Cleric's.
        tk = entry_key(item) if item.get('_data_type') in ('class', 'subclass', 'card') else str(item.get('name', '')).strip().lower()
        origin_file = item.get('_origin_file', '')
        unique_tk = f"{origin_file}_{tk}"
        
        de = item.get('entries', [])
        held = rendered.get(id(item))
        if held is not None and held[0] is item and held[1] is de:
            flat_de, rendered_dummy = held[2], held[3]
        else:
            flat_de = flatten_entries(de)
            rendered_dummy = _rendered(flat_de)
        txt_dummy = re.sub(r'<[^>]+>', '', rendered_dummy).strip()
        has_table = any(isinstance(x, dict) and x.get('type') == 'table' for x in flat_de)
        
        if not txt_dummy and not has_table:
            continue
            
        # A card repeating another's title is dropped only when it says the same: two different records
        # can share a name (the DMG's Gnome (Deep) and MTF's deep gnome), and each keeps its card (and source).
        said = (unique_tk, rendered_dummy)
        if unique_tk and said not in seen_titles and not entry_is_placeholder(item.get('entries', [])):
            seen_titles.add(said)
            final_list.append(item)
            
    condensed_items = final_list

    expanded_items = []
    for item in condensed_items:
        de = item.get('entries', [])
        current_entries = []
        for e in de:
            if isinstance(e, dict) and e.get('_standalone'):
                if current_entries:
                    expanded_items.append(_copy_with_entries(item, current_entries))
                    current_entries = []
                
                it_table = _copy_with_entries(item, [e])
                if e.get('_standalone_name'):
                    it_table['name'] = e['_standalone_name']
                expanded_items.append(it_table)
            else:
                current_entries.append(e)
        if current_entries:
            expanded_items.append(_copy_with_entries(item, current_entries))

    condensed_items = expanded_items

    unique_item_count = len(condensed_items)
    type_counts = {}
    for item in condensed_items:
        t = item.get('meta_left', '').strip()
        if not t:
            t = str(item.get('_data_type', 'Unknown')).capitalize()
        type_counts[t] = type_counts.get(t, 0) + 1
    return {'items': condensed_items, 'item_count': unique_item_count, 'type_counts': type_counts}


def _build_deck(condensed_items, unique_item_count, type_counts, custom_assets, selected_assets,
                output_html_path, document_only, items_slice):
    """The cards of prepared items (a slice of them with items_slice: its card slots), planned and rendered."""
    final_condensed_items = []
    group_counts = {}
    for index, item in enumerate(condensed_items):
        if PROGRESS is not None and index % 20 == 0:
            PROGRESS(index, len(condensed_items))
        flat_de = join_run_in_headings(flatten_entries(item.get('entries', [])))
        plan = card_layout.plan_item(item, flat_de, footer_rows(item))
        group = deck_group(item)
        group_counts[group] = group_counts.get(group, 0) + len(plan.cards)
        for idx, content in enumerate(plan.cards):
            # Each card replaces only top-level fields, and rendering reads the item without changing it:
            # a shallow copy is enough (the card's entries are the plan's, shared with the item already).
            ic = dict(item)
            if len(plan.cards) > 1:
                ic['name'] = f"{item.get('name', 'UNKNOWN')} {idx + 1}/{len(plan.cards)}"

            ic['cols'] = [content]
            ic['layout'] = plan.layout
            ic['is_two_col_layout'] = plan.columns == 2
            final_condensed_items.append(ic)

    condensed_items = final_condensed_items

    html_content = [_deck_head()]

    card_slots = []
    CARDS_PER_PAGE = 9
    for i in range(0, len(condensed_items), CARDS_PER_PAGE):
        chunk = condensed_items[i:i + CARDS_PER_PAGE]
        for item in chunk:
            oc = item.get('layout', 'portrait')
            cols = item.get('cols', [item.get('entries', [])])
            
            # The browser balances two-column cards itself; see card_layout.
            rendered = "".join(parse_entry_to_html(entry) for entry in cols[0])
            extra_style = f"column-count: 2; column-gap: {card_layout.COLUMN_GAP:g}px;" if item.get('is_two_col_layout') else ""
            content_html = f'<div class="content-inner" style="{extra_style}">{rendered}</div>'

            meta_left = item.get('meta_left', '')
            rarity_badge = item.get('rarity_badge', '')
            pc = item.get('primary_color', '#1B5E20')
            bc = item.get('bg_color', '#F1F8E9')
            # Several rarities (a merged family): the card is split diagonally between their colours, first at the top
            # left, the middle band from corner to corner. The deck's script stacks a copy of the card per further rarity,
            # in its colour, each clipped to its band; pdf_draw.js draws the same into the PDF.
            stripes, stripe_style = item.get('stripe_colors') or [], ''
            if len(stripes) > 1:
                rgb = [tuple(int(colour[k:k + 2], 16) for k in (1, 3, 5)) for colour in stripes]
                # The colours, in the style (the sanitizer allows no other attributes).
                stripe_style = ' --stripe-colours: ' + '|'.join(f'rgb({r}, {g}, {b})' for r, g, b in rgb) + ';'

            page_str = f"p.{item.get('page', '')}" if item.get('page') else ""
            src_str = f"{item.get('source', 'UNK')} {page_str}".strip()

            custom_footer_left, custom_footer_right, cost_str, weight_str = footer_texts(item)

            footer_html = ""
            if custom_footer_left or custom_footer_right:
                footer_html += f'<div style="display: flex; justify-content: space-between; width: 100%;"><span>{custom_footer_left}</span><span>{custom_footer_right}</span></div>'
            if cost_str or weight_str:
                footer_html += f'<div style="display: flex; justify-content: space-between; width: 100%;"><span>{cost_str}</span><span>{weight_str}</span></div>'
            
            icon_name = resolve_card_icon_name(item, item.get('_origin_file', 'items.json'))
            icon_svg = inline_svg(f"{icon_name}.svg", 'icon-art')
            iur = "" if icon_svg else load_svg_as_data_uri(f"{icon_name}.svg")
            if not iur: iur = ""
                
            div_name = resolve_divider_name(item, item.get('_origin_file', 'items.json'))
            div_svg = inline_svg(f"{div_name}.svg", 'divider-art')
            div_uri = "" if div_svg else load_svg_as_data_uri(f"{div_name}.svg")
            if not div_uri: div_uri = ""
                
            # Override watermark (Priority: 1. Uploaded, 2. Selected from UI Dropdown, 3. Dynamic Icons.py)
            wur = custom_assets.get('watermark')
            watermark_svg = uploaded_inline_svg(wur, 'watermark') if wur else ""
            if watermark_svg: wur = ""
            elif not wur:
                sel_wm = selected_assets.get('watermark')
                if sel_wm and sel_wm != 'Default':
                    wur = load_svg_as_data_uri(sel_wm)
                    watermark_file = sel_wm if wur else None
                else:
                    watermark_file = None
                    
                if not wur:
                    watermark_name = resolve_watermark_name(item, item.get('_origin_file', 'items.json'))
                    wur = load_svg_as_data_uri(f"{watermark_name}.svg")
                    watermark_file = f"{watermark_name}.svg" if wur else None
                    if not wur: wur = ""
                watermark_svg = inline_svg(watermark_file, 'watermark') if watermark_file else ""
                if watermark_svg: wur = ""
                
            # Override background (Priority: 1. Uploaded, 2. Selected from UI Dropdown, 3. Dynamic Icons.py)
            bg_uri = custom_assets.get('background')
            if bg_uri and bg_uri.startswith('data:image/svg+xml;base64,'):
                try:
                    b64_data = bg_uri.split(',', 1)[1]
                    svg_str = base64.b64decode(b64_data).decode('utf-8')
                    if 'preserveAspectRatio' not in svg_str:
                        svg_str = re.sub(r'<svg ', '<svg preserveAspectRatio="none" ', svg_str, count=1)
                        encoded = base64.b64encode(svg_str.encode("utf-8")).decode("utf-8")
                        bg_uri = f"data:image/svg+xml;base64,{encoded}"
                except Exception:
                    pass

            if not bg_uri:
                sel_bg = selected_assets.get('background')
                if sel_bg and sel_bg != 'Default':
                    bg_uri = load_svg_as_data_uri(sel_bg, force_stretch=True)
                    
                if not bg_uri:
                    bg_name = resolve_background_name(item, item.get('_origin_file', 'items.json'))
                    bg_uri = load_svg_as_data_uri(f"{bg_name}.svg", force_stretch=True)
                    if not bg_uri: bg_uri = ""
            
            card_slots.append(f"""
            <div class="card-slot">
                <div class="card {oc}{' drawn-watermark' if watermark_svg else ''}{' striped' if stripe_style else ''}" style="--primary: {pc}; --bg: {bc}; --icon-uri: url('{iur}'); --watermark-uri: url('{wur}'); --bg-uri: url('{bg_uri}'); --divider-uri: url('{div_uri}');{stripe_style}">
                    <div class="header">
                        <div class="icon{' drawn' if icon_svg else ''}">{icon_svg}</div>
                        <div class="title-box">
                            <h1 class="title" style="display: flex; justify-content: space-between; width: 100%;">
                                <span>{item.get('name', 'UNKNOWN')}</span>
                                <span style="flex-shrink: 0; margin-left: 8px;">{rarity_badge}</span>
                            </h1>
                            <div class="meta"><span>{meta_left}</span><span style="font-style: italic;">{src_str}</span></div>
                        </div>
                        <div class="header-divider{' drawn' if div_svg else ''}">{div_svg}</div>
                    </div>
                    <div class="content-wrapper">
                        {content_html}
                    </div>
                    <div class="card-footer">
                        {footer_html}
                    </div>{watermark_svg}
                </div>
            </div>""")
    if items_slice is not None:
        # Only this slice's cards, rendered: deck_build joins every slice's in order (assemble_document).
        return {'card_slots': card_slots, 'card_count': len(condensed_items),
                'item_count': unique_item_count, 'type_counts': type_counts, 'group_counts': group_counts}
    html_content.extend(page_markup(card_slots))
    html_content.append(_deck_script())
    
    result = {
        "card_count": len(condensed_items),
        "item_count": unique_item_count,
        "type_counts": type_counts,
        "group_counts": group_counts
    }
    if document_only:
        result['document'] = "\n".join(html_content)
        return result
    # "\n" line ends on every platform: the same request gives the same file on Windows and Android.
    with open(output_html_path, 'w', encoding='utf-8', newline='\n') as f: f.write("\n".join(html_content))
    return result

def _stretched_upload(uri):
    """An uploaded background as the card shows it: an SVG is stretched to the card, a bitmap is used as it is."""
    if uri and uri.startswith('data:image/svg+xml;base64,'):
        try:
            svg_str = base64.b64decode(uri.split(',', 1)[1]).decode('utf-8')
            if 'preserveAspectRatio' not in svg_str:
                svg_str = re.sub(r'<svg ', '<svg preserveAspectRatio="none" ', svg_str, count=1)
                return 'data:image/svg+xml;base64,' + base64.b64encode(svg_str.encode('utf-8')).decode('utf-8')
        except Exception:
            pass
    return uri


# A card back is a card built from layers, as a front is: its background (the back's parchment, or an
# upload) fills the card inside its frame, and its emblem is drawn over the middle as a front's watermark
# is, at full strength. Each bundled back names the frame, the colour under its artwork and the emblem's ink.
BACK_COLOURS = {
    'card-back.svg': {'primary': '#6a4c1e', 'bg': '#dfc882', 'emblem': '#8a7450'},
    'card-back-2.svg': {'primary': '#54402a', 'bg': '#d4c28e', 'emblem': '#8a7450'},
    'card-back-3.svg': {'primary': '#5e3c0c', 'bg': '#e8c060', 'emblem': '#8a7450'},
}
UPLOADED_BACK_COLOURS = {'primary': '#5a4a2f', 'bg': '#ffffff', 'emblem': '#8a7450'}
# The emblem's square, as a share of the card's inside width; the bundled backs are drawn around it.
BACK_EMBLEM_SIZE = '70.4%'
BACK_CSS = f"""
            .card.back > svg.watermark {{ width: {BACK_EMBLEM_SIZE}; height: {BACK_EMBLEM_SIZE}; color: var(--emblem); opacity: 1; }}
            .card.back::after {{ width: {BACK_EMBLEM_SIZE}; height: {BACK_EMBLEM_SIZE}; background-color: var(--emblem); opacity: 1; }}
"""


def back_layers(payload):
    """(background URI, colours, drawn emblem markup, emblem mask URI) of the card back the payload asks for.

    The background is the upload, else the chosen bundled back, else the default. The emblem is the upload,
    else the chosen bundled emblem, else the default one; 'None' leaves the back without one. An emblem that
    is plain shapes is drawn inline; anything else (a bitmap, a gradient) stays a CSS mask in the emblem's ink.
    """
    custom_assets = payload.get('customAssets') or {}
    selected_assets = payload.get('selectedAssets') or {}
    background, colours = _stretched_upload(custom_assets.get('cardBack')), UPLOADED_BACK_COLOURS
    if not background:
        name = selected_assets.get('cardBack')
        background = load_svg_as_data_uri(name, force_stretch=True) if name and name != 'Default' else ''
        if not background:
            name = f"{resolve_card_back_name(payload)}.svg"
            background = load_svg_as_data_uri(name, force_stretch=True)
        colours = BACK_COLOURS.get(name, UPLOADED_BACK_COLOURS)

    emblem_uri = custom_assets.get('emblem')
    if emblem_uri:
        drawn = uploaded_inline_svg(emblem_uri, 'watermark')
        return background, colours, drawn, '' if drawn else emblem_uri
    name = selected_assets.get('emblem') or 'Default'
    if name == 'None':
        return background, colours, '', ''
    if name == 'Default' or not load_svg_as_data_uri(name):
        name = f"{resolve_back_emblem_name(payload)}.svg"
    drawn = inline_svg(name, 'watermark')
    return background, colours, drawn, '' if drawn else load_svg_as_data_uri(name)


def generate_backs_html(payload, output_html_path="Custom_Deck_Backs.html"):
    background, colours, emblem_svg, emblem_uri = back_layers(payload)
    style = (f"--primary: {colours['primary']}; --bg: {colours['bg']}; --emblem: {colours['emblem']}; "
             f"--bg-uri: url('{background}'); --watermark-uri: url('{emblem_uri}');")
    # Without a masked emblem the card's ::after has nothing to show.
    card = (f'<div class="card-slot"><div class="card portrait back{"" if emblem_uri else " drawn-watermark"}" '
            f'style="{style}">{emblem_svg}</div></div>')
    head = _deck_head().replace('<title>Custom TTRPG Deck</title>', '<title>Custom TTRPG Deck Backs</title>', 1)
    head = head.replace('</style>', BACK_CSS + '        </style>', 1)
    document = "\n".join([head, *page_markup([card] * CARDS_PER_PAGE), "</body></html>"])

    with open(output_html_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(document)

    return True