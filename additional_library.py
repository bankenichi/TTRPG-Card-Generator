"""Additional libraries: homebrew, a spellbook or extra content, kept beside the main library.

An additional library is imported from one JSON file, a ZIP of JSON files or an HTTPS address of either (a GitHub
repository, or a file on GitHub, is fetched as its archive or raw file). Imports are data only: the JSON is read,
the arrays the generator knows ("spell", "item", "monster" and so on) are kept, and everything else, scripts
included, is ignored and never run.

Each library lives in generators/additional/<id>/: library.json (its name, sources and how many entries each
category holds) and one <category>.json per category with entries. Replacing the main library leaves these
alone, and each library is removed on its own. Importing a library whose sources match one already added
updates that one in place.

The controllers add each library to the catalog (attach_to_catalog) as a "Source material" of its own, beside
Official (and Playtest), so the workbench can make cards from any mix of them.
"""
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from data_install import safe_extract
from data_paths import is_within

DIRNAME = 'additional'
MAX_IMPORT_BYTES = 200 * 1024 ** 2      # a file, an upload or a download
MAX_JSON_BYTES = 50 * 1024 ** 2         # one JSON document inside a ZIP
MAX_NAME = 60
RESERVED_NAMES = {'official', 'playtest'}
_ID = re.compile(r'[0-9a-f]{12}')
_lock = threading.Lock()

# Dataset category -> the top-level JSON arrays that hold its entries.
CATEGORY_KEYS = {
    "Classes": ("class", "subclass", "classFeature", "subclassFeature"),
    "Feats": ("feat",),
    "Races": ("race", "subrace"),
    "Spells": ("spell",),
    "Optional Features": ("optionalfeature",),
    "Backgrounds": ("background",),
    "Items": ("item", "baseitem", "magicvariant", "itemGroup"),
    "Bestiary": ("monster",),
    "Deities": ("deity",),
    "Vehicles": ("vehicle", "vehicleUpgrade"),
    "Conditions / Diseases": ("condition", "disease", "status"),
    "Psionics": ("psionic",),
    "Decks": ("deck", "card"),
    "Actions": ("action",),
    "Bastions": ("bastion", "facility"),
    "Languages": ("language", "languageScript"),
}

CATEGORY_SLUGS = {
    "Classes": "classes", "Feats": "feats", "Races": "races", "Spells": "spells",
    "Optional Features": "optionalfeatures", "Backgrounds": "backgrounds", "Items": "items",
    "Bestiary": "bestiary", "Deities": "deities", "Vehicles": "vehicles",
    "Conditions / Diseases": "conditions", "Psionics": "psionics", "Decks": "decks",
    "Actions": "actions", "Bastions": "bastions", "Languages": "languages",
}


def libraries_dir(generators_dir):
    return Path(generators_dir) / DIRNAME


def _text(value, limit=200):
    return ' '.join(str(value).split())[:limit] if value is not None else ''


def list_libraries(generators_dir):
    """The added libraries, oldest first: [{'id', 'name', 'origin', 'added', 'sources', 'categories'}]."""
    root = libraries_dir(generators_dir)
    found = []
    if not root.is_dir():
        return found
    for folder in root.iterdir():
        if not (_ID.fullmatch(folder.name) and folder.is_dir()):
            continue
        try:
            info = json.loads((folder / 'library.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and isinstance(info.get('categories'), dict):
            found.append(dict(info, id=folder.name))
    return sorted(found, key=lambda library: (library.get('added', 0), library['id']))


# --- reading an import --------------------------------------------------------------------------------------------

def _documents(name, data):
    """(relative name, parsed JSON) of each JSON document in a file or ZIP; unreadable ZIP members are skipped."""
    if data[:4] == b'PK\x03\x04' or str(name).lower().endswith('.zip'):
        with tempfile.TemporaryDirectory(prefix='.additional-') as folder:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    safe_extract(archive, folder)
            except zipfile.BadZipFile as exc:
                raise ValueError('This is not a readable ZIP archive') from exc
            documents = []
            for path in sorted(Path(folder).rglob('*.json')):
                if not path.is_file() or path.is_symlink() or not is_within(path, folder):
                    continue
                if path.stat().st_size > MAX_JSON_BYTES:
                    continue
                try:
                    documents.append((path.relative_to(folder).as_posix(), json.loads(path.read_text(encoding='utf-8-sig'))))
                except (OSError, ValueError):
                    continue
            return documents
    try:
        return [(str(name), json.loads(data.decode('utf-8-sig')))]
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError('This file is not valid JSON') from exc


def _entry_key(key, item):
    return (key, str(item.get('name', '')).casefold(), str(item.get('source', '')).casefold(),
            str(item.get('shortName', '')).casefold(), str(item.get('className', '')).casefold(),
            str(item.get('classSource', '')).casefold(), str(item.get('level', '')))


def _collect(documents):
    """(sources, {category: {array key: [entries]}}) of the documents: the arrays the generator reads, nothing else."""
    sources, content, seen = {}, {}, set()
    for _, document in documents:
        if not isinstance(document, dict):
            continue
        meta = document.get('_meta')
        own = []
        for source in (meta.get('sources') if isinstance(meta, dict) else None) or []:
            code = _text(source.get('json'), 40) if isinstance(source, dict) else ''
            if code:
                own.append(code)
                sources.setdefault(code.casefold(), {
                    'json': code, 'abbreviation': _text(source.get('abbreviation'), 40) or code,
                    'full': _text(source.get('full')) or code})
        for category, keys in CATEGORY_KEYS.items():
            for key in keys:
                entries = document.get(key)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not (isinstance(entry, dict) and isinstance(entry.get('name'), str) and entry['name'].strip()):
                        continue
                    if not entry.get('source') and len(own) == 1:
                        entry = dict(entry, source=own[0])
                    marker = _entry_key(key, entry)
                    if marker in seen:
                        continue
                    seen.add(marker)
                    content.setdefault(category, {}).setdefault(key, []).append(entry)
    return list(sources.values()), content


def _library_name(sources, origin, taken):
    names = {source['full'] for source in sources}
    name = names.pop() if len(names) == 1 else re.sub(r'\.(json|zip)$', '', origin.rstrip('/').rsplit('/', 1)[-1], flags=re.I)
    name = _text(name, MAX_NAME) or 'Additional library'
    if name.casefold() in RESERVED_NAMES:
        name += ' (added)'
    unique, number = name, 2
    while unique.casefold() in taken:
        unique, number = f'{name} ({number})', number + 1
    return unique


def import_library(generators_dir, name, data, origin=None):
    """Add (or update) a library from a JSON file's or ZIP's bytes. Returns its listing; ValueError when unusable."""
    if not data:
        raise ValueError('The file is empty')
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError(f'Additional libraries are limited to {MAX_IMPORT_BYTES // 1024 ** 2} MB')
    sources, content = _collect(_documents(name, data))
    if not content:
        raise ValueError('No entries found. A library holds arrays such as "spell", "item" or "monster" '
                         '(see the spellbook format in the help).')
    origin = _text(origin or name, 500)
    codes = sorted(source['json'].casefold() for source in sources)
    root = libraries_dir(generators_dir)
    with _lock:
        root.mkdir(parents=True, exist_ok=True)
        libraries = list_libraries(generators_dir)
        same = next((library for library in libraries
                     if (codes and sorted(s.get('json', '').casefold() for s in library.get('sources', [])) == codes)
                     or (not codes and not library.get('sources') and library.get('origin') == origin)), None)
        identifier = same['id'] if same else uuid.uuid4().hex[:12]
        taken = {library['name'].casefold() for library in libraries if library['id'] != identifier}
        info = {'name': _library_name(sources, origin, taken), 'origin': origin, 'added': same['added'] if same else time.time(),
                'updated': time.time(), 'sources': sources,
                'categories': {category: sum(len(entries) for entries in arrays.values()) for category, arrays in content.items()}}
        staged = Path(tempfile.mkdtemp(prefix='.import-', dir=root))
        try:
            for category, arrays in content.items():
                (staged / f'{CATEGORY_SLUGS[category]}.json').write_text(json.dumps(arrays, ensure_ascii=False), encoding='utf-8')
            (staged / 'library.json').write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
            target = root / identifier
            if target.exists():
                retired = root / f'.old-{identifier}'
                shutil.rmtree(retired, ignore_errors=True)
                os.replace(target, retired)
                os.replace(staged, target)
                shutil.rmtree(retired, ignore_errors=True)
            else:
                os.replace(staged, target)
        finally:
            shutil.rmtree(staged, ignore_errors=True)
    return dict(info, id=identifier, replaced=bool(same))


def remove_library(generators_dir, identifier):
    """Delete one added library (and only that): its folder under generators/additional."""
    if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
        raise ValueError('Unknown library')
    root = libraries_dir(generators_dir)
    target = root / identifier
    with _lock:
        if not target.is_dir() or not is_within(target, root):
            raise ValueError('This library was already removed')
        shutil.rmtree(target)


# --- fetching -----------------------------------------------------------------------------------------------------

def download_address(url):
    """The HTTPS address to download for what the user entered: a GitHub repository becomes its archive (default
    branch, or the branch of a /tree/ address) and a GitHub file page its raw file. Anything not HTTPS is refused."""
    url = str(url or '').strip()
    if any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError('Enter an HTTPS address')
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
        raise ValueError('Enter an HTTPS address')
    if parts.hostname.lower() in ('github.com', 'www.github.com'):
        path = [piece for piece in parts.path.split('/') if piece]
        if len(path) >= 2 and not parts.query:
            owner, repository = path[0], re.sub(r'\.git$', '', path[1])
            if len(path) == 2:
                return f'https://github.com/{owner}/{repository}/archive/HEAD.zip'
            if path[2] == 'tree' and len(path) == 4:
                return f'https://github.com/{owner}/{repository}/archive/refs/heads/{path[3]}.zip'
            if path[2] == 'blob' and len(path) >= 5:
                return f'https://raw.githubusercontent.com/{owner}/{repository}/' + '/'.join(path[3:])
    return url


def fetch(url, timeout=60):
    """(name, bytes) downloaded from an HTTPS address, following only HTTPS redirects, at most MAX_IMPORT_BYTES."""
    import urllib.request
    from verified_srd import _HttpsRedirectHandler
    address = download_address(url)
    opener = urllib.request.build_opener(_HttpsRedirectHandler())
    request = urllib.request.Request(address, headers={'User-Agent': 'TTRPG-Card-Generator'})
    chunks, size = [], 0
    with opener.open(request, timeout=timeout) as response:
        if urlsplit(response.geturl()).scheme != 'https':
            raise ValueError('The download left HTTPS')
        while block := response.read(65536):
            size += len(block)
            if size > MAX_IMPORT_BYTES:
                raise ValueError(f'Additional libraries are limited to {MAX_IMPORT_BYTES // 1024 ** 2} MB')
            chunks.append(block)
    return address.rstrip('/').rsplit('/', 1)[-1] or 'library', b''.join(chunks)


# --- the app's requests -------------------------------------------------------------------------------------------

ROUTES = ('/additional-libraries', '/additional-import', '/additional-url', '/additional-remove')


def _summary(generators_dir):
    return [{'id': library['id'], 'name': library['name'], 'origin': library.get('origin', ''),
             'sources': [source.get('abbreviation') or source.get('json') for source in library.get('sources', [])],
             'categories': library['categories']} for library in list_libraries(generators_dir)]


def respond(handler, path, generators_dir, hold=None):
    """Answer one of ROUTES on a local_http handler (both apps' servers). `hold(text)`, when given, is a context
    that keeps the app working while an import runs (Android's keep_alive)."""
    import contextlib
    holding = hold or (lambda text: contextlib.nullcontext())
    try:
        if path == '/additional-libraries':
            handler.send_json({'libraries': _summary(generators_dir)})
            return
        if handler.command != 'POST':
            handler.send_json({'error': 'Use POST for this operation'}, 405)
            return
        if path == '/additional-remove':
            remove_library(generators_dir, handler.read_json().get('id'))
            handler.send_json({'message': 'The library was removed.', 'libraries': _summary(generators_dir)})
            return
        if path == '/additional-import':
            length = int(handler.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_IMPORT_BYTES:
                raise ValueError(f'Choose a JSON or ZIP file no larger than {MAX_IMPORT_BYTES // 1024 ** 2} MB')
            chunks, remaining = [], length
            while remaining:
                block = handler.rfile.read(min(65536, remaining))
                if not block:
                    raise ValueError('The upload was interrupted')
                chunks.append(block)
                remaining -= len(block)
            from urllib.parse import unquote
            name = Path(unquote(handler.headers.get('X-File-Name', '') or 'library.json')).name
            with holding('Adding a library…'):
                library = import_library(generators_dir, name, b''.join(chunks))
        else:
            url = str(handler.read_json().get('url', ''))
            with holding('Adding a library…'):
                name, data = fetch(url)
                library = import_library(generators_dir, name, data, origin=url.strip())
        counts = ', '.join(f'{count} {category.lower()}' for category, count in library['categories'].items())
        verb = 'updated' if library['replaced'] else 'added'
        handler.send_json({'message': f'{library["name"]} {verb}: {counts}.', 'libraries': _summary(generators_dir)})
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        handler.send_json({'error': str(exc) or 'The library could not be added.'}, 400)


# --- the catalog --------------------------------------------------------------------------------------------------

def attach_to_catalog(catalog, generators_dir, relative_to):
    """Give each category the added libraries that hold entries for it ('libraries': [{'name', 'file'}], paths
    relative to `relative_to` as the catalog's own), and offer each as a value of its "Source material" filter."""
    libraries = list_libraries(generators_dir)
    for category, entry in catalog.items():
        if not isinstance(entry, dict) or category not in CATEGORY_SLUGS:
            continue
        files = []
        for library in libraries:
            path = libraries_dir(generators_dir) / library['id'] / f'{CATEGORY_SLUGS[category]}.json'
            if library['categories'].get(category) and path.is_file():
                files.append({'name': library['name'], 'file': os.path.relpath(path, relative_to).replace('\\', '/')})
        if files:
            entry['libraries'] = files
            sources = ['Official'] + (['Playtest'] if entry.get('playtestFile') else [])
            entry.setdefault('filters', {})['playtest'] = sources + [library['name'] for library in files]
    return catalog
