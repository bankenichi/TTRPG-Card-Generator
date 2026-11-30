import re
from functools import lru_cache


def clean_tags(text):
    """Text with the data's {@tag ...} markup replaced by what it displays.

    Card text is cleaned many times over (rendered, measured, split across cards, table cells
    again for every column width tried), so results are kept: the function depends on its
    text alone. Text without markup only loses its outer whitespace.
    """
    text = str(text)
    if '{' not in text and '}' not in text and '@' not in text and '*' not in text:
        return text.strip()
    return _clean_tags(text)


@lru_cache(maxsize=1 << 15)
def _clean_tags(text):
    LAST_PART_TAGS = {'homebrew'}
    DROP_TAGS = {'note', '5etools', 'quickref'}
    TITLE_TAGS = {'spell', 'item', 'condition', 'disease', 'background', 'race', 'optfeature', 'class', 'subclass', 'deity'}
    # Where a tag keeps its display text when that is not the third part.
    # Book and adventure references carry none beyond their first part.
    DISPLAY_PART = {'deity': 3, 'subclass': 4, 'classfeature': 5, 'subclassfeature': 7,
                    'adventure': 9, 'book': 9}
    ABILITIES = {'str': 'Strength', 'dex': 'Dexterity', 'con': 'Constitution',
                 'int': 'Intelligence', 'wis': 'Wisdom', 'cha': 'Charisma'}
    ORDINALS = {'1': 'First ', '2': 'Second ', '3': 'Third ', '4': 'Fourth ', '5': 'Fifth '}
    # Stat block labels of the 2024 rules: {@actSaveFail} prints "Failure:".
    LABELS = {'actsavefail': 'Failure:', 'actsavesuccess': 'Success:', 'actsavesuccessorfail': 'Failure or Success:',
              'acttrigger': 'Trigger:', 'actresponse': 'Response:', 'hom': 'Hit or Miss:', 'm': 'Miss:', 'h': 'Hit:'}
    MINOR_WORDS = {'a', 'an', 'and', 'as', 'at', 'but', 'by', 'for', 'from', 'in', 'into', 'of', 'on', 'or',
                   'the', 'to', 'with', 'without'}

    def title_case(name):
        # Capitalise each word of a name written in lower case, keep capitals
        # the data already has, and leave "of", "the" and the like alone.
        words = name.split(' ')
        return ' '.join(word if index and word in MINOR_WORDS
                        else re.sub(r'(^|[-/(])([a-z])', lambda m: m.group(1) + m.group(2).upper(), word)
                        for index, word in enumerate(words))

    def signed(value):
        return value if not value or value.startswith(('+', '-', '\u2212')) else f"+{value}"

    def replace_tag(match):
        tag_name = match.group(1).lower()
        inner = (match.group(2) or "").strip()
        parts = [p.strip() for p in inner.split('|')]

        if tag_name == 'card':
            if len(parts) > 3 and parts[3]:
                return parts[3]
            return parts[0]

        if tag_name == 'atk':
            atk_map = {
                'm': 'Melee Attack:', 'r': 'Ranged Attack:',
                'mw': 'Melee Weapon Attack:', 'rw': 'Ranged Weapon Attack:',
                'ms': 'Melee Spell Attack:', 'rs': 'Ranged Spell Attack:',
                'mw,rw': 'Melee or Ranged Weapon Attack:',
                'ms,rs': 'Melee or Ranged Spell Attack:',
                'g': ''
            }
            val = atk_map.get(parts[0].replace(' ', '').lower(), '')
            return f"<i>{val}</i>" if val else ""

        if tag_name == 'atkr':
            kinds = [k for k in parts[0].replace(' ', '').lower().split(',') if k]
            names = [{'m': 'Melee', 'r': 'Ranged'}.get(k, '') for k in kinds]
            return f"<i>{' or '.join(n for n in names if n)} Attack Roll:</i>" if any(names) else ""

        if tag_name == 'actsave':
            ability = ABILITIES.get(parts[0].lower(), parts[0].title())
            return f"<i>{ability} Saving Throw:</i>" if ability else ""

        if tag_name == 'actsavefail' and parts[0]:
            return f"<i>{ORDINALS.get(parts[0], '')}Failure:</i>"

        if tag_name == 'actsavefailby':
            return f"<i>Failure by {parts[0]} or More:</i>"

        if tag_name in LABELS:
            # The data writes "{@h}12 (2d8 + 3)": the label supplies the space.
            return f"<i>{LABELS[tag_name]}</i> "

        if tag_name in ('hit', 'd20', 'initiative'):
            return signed(parts[0])

        if tag_name in ('skillcheck', 'savingthrow'):
            # "{@skillCheck acrobatics 6}" prints the bonus, as the rules do.
            return signed(parts[0].split()[-1]) if parts[0] else ""

        if tag_name == 'hityourspellattack':
            return parts[0] or "your spell attack modifier"

        if tag_name == 'dcyourspellsave':
            return parts[0] or "your spell save DC"

        if tag_name == 'chance':
            return parts[1] if len(parts) > 1 and parts[1] else f"{parts[0]} percent"

        if tag_name in ('dice', 'damage', 'scaledice', 'scaledamage', 'autodice'):
            if tag_name.startswith('scale') and len(parts) > 2 and parts[2]:
                return parts[2]
            # A second part is the text to show in place of the formula.
            return parts[1] if len(parts) > 1 and parts[1] and not tag_name.startswith('scale') else parts[0]

        if tag_name == 'recharge':
            return f"(Recharge {parts[0]}-6)" if parts and parts[0] else "(Recharge 6)"

        if tag_name == 'dc':
            return f"DC {parts[0]}"

        if tag_name == 'filter':
            return parts[0] if parts else ""

        if tag_name in DROP_TAGS:
            return re.sub(r'@\w+\s*', '', inner).split('|')[0].strip()

        display = DISPLAY_PART.get(tag_name, 2)
        if tag_name in TITLE_TAGS:
            if len(parts) > display and parts[display]:
                return parts[display]
            return title_case(parts[0] if parts else "")

        if tag_name in LAST_PART_TAGS:
            for p in reversed(parts):
                if p: return p
            return parts[0] if parts else ""

        if tag_name == 'link':
            return parts[0] if parts else ""

        if len(parts) > display and parts[display]:
            return parts[display]
        return parts[0] if parts else ""

    for _ in range(10):
        new_text = re.sub(r"\{[@#](\w+)(?:\s+([^{}]+))?\}", replace_tag, text)
        if new_text == text:
            break
        text = new_text

    text = re.sub(r"\{[^}]*\}", "", text)
    text = re.sub(r"@\w+\s*", "", text)
    text = text.replace("}", "").replace("{", "")
    text = re.sub(r"(?i)\* This generic variant has the same name and source as the item .*?(?:\.|$)", "", text)
    return text.strip()

def tokenize_text(text):
    return re.findall(r'\{@[^}]+\}|\S+', text)


# ---------------------------------------------------------------------------
# ENGINE HOOK REGISTRIES
#
# Parsers self-register into these dicts at import time.  The engine reads
# them without needing to know which dtypes exist.
# ---------------------------------------------------------------------------

# BYPASS_EXCLUDED_SOURCES_DTYPES
# Set of _data_type strings whose items are never dropped by the global
# EXCLUDED_SOURCES filter (e.g. 'deity', 'class', 'background' ...).
# Parsers add their dtype strings here at module level.
BYPASS_EXCLUDED_SOURCES_DTYPES: set = set()

# SOURCE_PRIORITY_OVERRIDES
# dtype -> callable(source: str) -> int | None
# If the callable returns a non-None int, that value replaces the default
# get_source_priority() result for items of that dtype.
# Returning None falls through to the global priority function.
SOURCE_PRIORITY_OVERRIDES: dict = {}

# PRE_FILTER_HOOKS
# dtype -> callable(norm_item: dict, primary_file: str, all_raw: list) -> None
# Called once per deduplicated item before the filter pass.
# Mutates norm_item in-place to inject dtype-specific filterable fields
# (e.g. 'pantheon' for deities, 'classes' for spells, 'archetype' for classes).
PRE_FILTER_HOOKS: dict = {}

# NORMALIZE_TYPE_HOOKS
# dtype -> callable(item: dict) -> str
# Called inside normalize_item to produce the canonical 'type' string for
# items of that dtype.  Returning '' falls back to the raw item['type'] value.
NORMALIZE_TYPE_HOOKS: dict = {}

# FOOTER_RENDERERS
# dtype -> callable(item: dict) -> (cost_str: str, weight_str: str)
# Called during HTML rendering to produce the bottom footer row for an item.
# Returns a (cost_str, weight_str) tuple of already-formatted strings.
# The sentinel key '_items' is used as the universal fallback for item-type
# data that has no more-specific registration.
FOOTER_RENDERERS: dict = {}

# META_ONLY_DTYPES
# Set of _data_type strings that are purely reference/lookup data and must
# never be rendered as cards.  Parsers add their meta dtypes here at module level.
META_ONLY_DTYPES: set = {
    'itemType', 'itemProperty', 'itemTypeAdditionalEntries', 'itemEntry',
    'classFeature', 'subclassFeature',
}
