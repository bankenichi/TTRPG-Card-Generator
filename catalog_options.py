"""Fit the workbench catalog to the data that is installed.

datasets.json names each category's files and which filters it offers. The values a filter
offers are not taken from there: they are the values the installed entries actually have,
read with the same loading and matching the generator uses (card_engine.load_dataset_entries
and card_engine.filter_values). So with only the SRD installed the class filters list the
SRD's twelve classes, and a category whose files hold no entries is not offered at all.

A list in datasets.json is only the preferred order of its values (challenge ratings, sizes,
levels). Values the data has that the list lacks follow it, sorted; listed values the data
lacks are left out. The source filter ("playtest": Official, Playtest and added libraries) is left to the
controller; added libraries' entries (additional_library) count toward the other filters' values.

Reading a large library takes a while, so results are kept per category, keyed by the size
and modification time of every file the category reads, in memory and in a small JSON file
(cache_path) that survives restarts.
"""
import json
import os
import re

from card_engine import DatasetState, filter_values, load_dataset_entries
from data_paths import resolve_dataset_path

CACHE_VERSION = 2
SOURCE_FILTER = 'playtest'
# Python's None or a missing field, never a value someone can pick.
_NOT_A_VALUE = {'', 'None'}
_memory = {}


def _files(entry):
    files = []
    for key in ('file', 'playtestFile'):
        value = entry.get(key)
        if value:
            files.extend(value if isinstance(value, list) else [value])
    files.extend(library['file'] for library in entry.get('libraries', []))
    return files


def _stamp(paths):
    stamp = []
    for path in paths:
        try:
            info = os.stat(path)
            stamp.append([path, info.st_size, info.st_mtime_ns])
        except OSError:
            stamp.append([path, None, None])
    return stamp


def _sort_key(value):
    number = re.fullmatch(r'(\d+)(?:/(\d+))?', value)
    if number:
        return (0, int(number[1]) / int(number[2] or 1), value)
    return (1, value.casefold(), value)


def _ordered(found, preferred):
    """found: {casefolded value: shown value}. preferred: the datasets.json list."""
    ordered, seen = [], set()
    for value in preferred or []:
        key = str(value).casefold()
        if key in found and key not in seen:
            ordered.append(value)
            seen.add(key)
    ordered.extend(sorted((shown for key, shown in found.items() if key not in seen), key=_sort_key))
    return ordered


def _option_values(item, key):
    """The values an entry contributes to a filter's options: what filter_values compares,
    minus what nobody would pick.

    A subclass is filtered by its own name and its class's (filter_class_name), so a class
    filter keeps the subclasses of the chosen class; only the class name is an option. A
    structured field (a monster whose type is a choice of several) offers nothing.
    """
    if key == 'name' and item.get('filter_class_name'):
        names = [str(name) for name in item['filter_class_name'] if name != item.get('name')]
        return names or [str(item.get('name', ''))]
    if key not in ('rarity', 'attunement', 'name'):
        raw = item.get(key)
        raw = raw if isinstance(raw, list) else [raw]
        if any(isinstance(value, (dict, list)) for value in raw):
            raw = [value for value in raw if not isinstance(value, (dict, list))]
            return [str(value) for value in raw]
    return filter_values(item, key)


def _scan(entry, keys, resolve):
    """(entry count, {filter: {casefolded value: shown value}}) of one category's installed data."""
    count, found = 0, {key: {} for key in keys}
    datasets = [{'file': entry['file']}]
    if entry.get('playtestFile'):
        datasets.append({'file': entry['playtestFile']})
    datasets.extend({'file': library['file']} for library in entry.get('libraries', []))
    for dataset in datasets:
        files = dataset['file'] if isinstance(dataset['file'], list) else [dataset['file']]
        if not os.path.isfile(resolve(files[0])):
            continue
        _, entries = load_dataset_entries(dataset, DatasetState())
        count += len(entries)
        for item in entries:
            for key in keys:
                for value in _option_values(item, key):
                    if value not in _NOT_A_VALUE:
                        found[key].setdefault(value.casefold(), value)
    return count, found


def _load_cache(cache_path):
    if not cache_path or not os.path.isfile(cache_path):
        return {}
    try:
        with open(cache_path, encoding='utf-8') as source:
            data = json.load(source)
        return data.get('categories', {}) if data.get('version') == CACHE_VERSION else {}
    except (OSError, ValueError):
        return {}


def _save_cache(cache_path, categories):
    if not cache_path:
        return
    try:
        os.makedirs(os.path.dirname(cache_path) or '.', exist_ok=True)
        temporary = cache_path + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as target:
            json.dump({'version': CACHE_VERSION, 'categories': categories}, target)
        os.replace(temporary, cache_path)
    except OSError:
        pass


def fit_catalog(catalog, cache_path=None, resolve=resolve_dataset_path):
    """Drop empty categories and fill each filter with the values the installed data has.

    catalog is datasets.json as the controller prepared it (paths already resolvable; the
    Official/Playtest filter already settled). Returns the same dict, changed in place.
    """
    stored = _load_cache(cache_path)
    changed = False
    for name in list(catalog):
        entry = catalog[name]
        if not isinstance(entry, dict) or 'file' not in entry:
            continue
        filters = entry.setdefault('filters', {})
        keys = sorted(key for key in filters if key != SOURCE_FILTER)
        stamp = _stamp([resolve(path) for path in _files(entry)])
        memo_key = json.dumps([name, keys, stamp])
        result = _memory.get(memo_key)
        if result is None:
            cached = stored.get(name)
            if cached and cached.get('stamp') == stamp and cached.get('keys') == keys:
                result = (cached['count'], cached['found'])
            else:
                result = _scan(entry, keys, resolve)
                stored[name] = {'stamp': stamp, 'keys': keys, 'count': result[0], 'found': result[1]}
                changed = True
            _memory[memo_key] = result
        count, found = result
        if not count:
            del catalog[name]
            continue
        # How many entries the category has (the workbench's countdown scales this device's time per entry by it).
        entry['count'] = count
        for key in keys:
            values = _ordered(found.get(key, {}), filters.get(key))
            if values:
                filters[key] = values
            else:
                del filters[key]
    if changed:
        _save_cache(cache_path, stored)
    return catalog
