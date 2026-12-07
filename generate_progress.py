"""How far the deck being generated has got: the workbench's countdown (GET /generate-status).

Each stage reports its own progress, counted in what it works through, as a PDF export counts its pages:
- 'cards': the tasks (a category, or on Android a slice of one), each weighed by what it costs (COST). A task
  counts its cards twice: as card_engine plans them (card_engine.PROGRESS, every 20 items) and as they are
  finished: rendered, labelled and made inert (deck_build). Worker processes (Android) can't call in here: they
  write "done total phase" to a small file that status() reads.
- 'assembling': the deck put together, counted in pages (joining a category's slices, merging the categories).
- 'writing': its sheet files written, counted in sheets.
Reporting costs a counter now and then; nothing else runs for it.
"""
import os
import threading
import time
from contextlib import contextmanager

# Seconds each category of the full library takes to generate on a desktop, measured: what a category
# costs relative to the others (unknown categories are weighed by file size).
COST = {'Bestiary': 17.45, 'Items': 3.85, 'Classes': 2.63, 'Deities': 1.12, 'Spells': 1.07,
        'Backgrounds': 0.93, 'Decks': 0.58, 'Races': 0.52, 'Feats': 0.37, 'Bastions': 0.18,
        'Optional Features': 0.17, 'Vehicles': 0.15, 'Psionics': 0.14, 'Languages': 0.10,
        'Conditions / Diseases': 0.07, 'Actions': 0.06, 'Skills': 0.02}
_lock = threading.Lock()
_run = None          # {'started': seconds, 'weights': {key: weight}, 'done': {key: share}, 'files': {key: path}}


def cost(part, root='.'):
    """A deck part's weight: its category's measured cost, else its files' size (a second a 2 MB file). A category's
    playtest content or an added library's (its files all under prerelease/ or additional/) is weighed by its size, not as the whole category: it is sent
    as a dataset of its own under the same name, and is a few cards where the category is thousands."""
    dataset = (part.get('datasets') or [{}])[0]
    files = dataset.get('file', [])
    names = [str(name).replace(chr(92), '/') for name in (files if isinstance(files, list) else [files])]
    playtest = bool(names) and all('/prerelease/' in f'/{name}' or '/additional/' in f'/{name}' for name in names)
    if dataset.get('name') in COST and not playtest:
        return COST[dataset['name']]
    total = 0
    for name in files if isinstance(files, list) else [files]:
        try:
            total += os.path.getsize(os.path.join(root, name))
        except (OSError, TypeError):
            pass
    return total / 2_000_000 or 0.1


def begin(weights):
    """Start tracking a deck's tasks ({key: weight}); a second deck at once is refused (one whose tasks are done
    and is only being put together or written is not in the way)."""
    global _run
    with _lock:
        if _run is not None and _run.get('owner') not in (None, threading.get_ident()):
            raise RuntimeError('A deck is already being generated.')
        started = _run['started'] if _run is not None and _run.get('owner') == threading.get_ident() else time.monotonic()
        _run = {'started': started, 'weights': {key: max(0.0, float(w)) for key, w in weights.items()},
                'done': {}, 'files': {}, 'owner': threading.get_ident(), 'stage': 'cards', 'count': [0, 0]}


def tasks_done():
    """Every task has finished: the deck is being put together and written (stage, advance; end when written)."""
    with _lock:
        if _run is not None:
            _run['done'] = {key: 1.0 for key in _run['weights']}
            _run['files'] = {}
            _run['owner'] = None


def stage(name, total):
    """A stage after the cards begins ('assembling' or 'writing'): `total` of its units to go. A stage already
    under way goes on as it is (Android's run counts joining its slices and merging the deck as one)."""
    with _lock:
        if _run is not None and _run['stage'] != name:
            _run['stage'], _run['count'] = name, [0, max(0, int(total))]


def advance(count=1):
    """`count` more units of the stage done."""
    with _lock:
        if _run is not None:
            _run['count'][0] = min(_run['count'][1], _run['count'][0] + count)


def writing(done, total):
    """write_batches' progress: sheets written of total."""
    with _lock:
        if _run is not None:
            _run['stage'], _run['count'] = 'writing', [done, total]


def end():
    global _run
    with _lock:
        _run = None


def _share(done, total, phase='plan'):
    """A task's share done: its cards planned are the first half, its cards finished the second."""
    part = done / total if total else 1.0
    return 0.5 * part if phase == 'plan' else 0.5 + 0.5 * part


def report(key, done, total, phase='plan'):
    with _lock:
        if _run is not None:
            _run['done'][key] = max(_run['done'].get(key, 0.0), _share(done, total, phase))


def complete(key):
    with _lock:
        if _run is not None:
            _run['done'][key] = 1.0
            _run['files'].pop(key, None)


def watch(key, path):
    """A task running in another process reports through this file ("done total phase")."""
    with _lock:
        if _run is not None:
            _run['files'][key] = path


def file_reporter(path):
    """card_engine.PROGRESS for a worker process: the counts, written over the file."""
    def write(done, total, phase='plan'):
        try:
            with open(path, 'w', encoding='ascii') as target:
                target.write(f'{done} {total} {phase}')
        except OSError:
            pass                       # the countdown is only less exact
    return write


@contextmanager
def task(key):
    """Run one task in this process, its cards reported as card_engine plans them and as they are finished."""
    import card_engine
    card_engine.PROGRESS = lambda done, total, phase='plan': report(key, done, total, phase)
    try:
        yield
    finally:
        card_engine.PROGRESS = None
    complete(key)


def status():
    """{'state': 'idle'} or {'state': 'generating', 'stage': 'cards' | 'assembling' | 'writing',
    'fraction': 0..1 of the stage, 'done' and 'total' (its units, after the cards), 'elapsed': seconds}."""
    with _lock:
        if _run is None:
            return {'state': 'idle'}
        weights, done, files = dict(_run['weights']), dict(_run['done']), dict(_run['files'])
        elapsed, name, (counted, units) = time.monotonic() - _run['started'], _run['stage'], _run['count']
    if name != 'cards':
        return {'state': 'generating', 'stage': name, 'fraction': round(counted / units, 4) if units else 1.0,
                'done': counted, 'total': units, 'elapsed': round(elapsed, 2)}
    read = {}
    for key, path in files.items():
        try:
            with open(path, encoding='ascii') as source:
                numbers = source.read().split()
            read[key] = _share(int(numbers[0]), int(numbers[1]), numbers[2] if len(numbers) > 2 else 'plan')
        except (OSError, ValueError, IndexError):
            pass                       # read as it was being rewritten: the last reading stands
    with _lock:
        if _run is not None:
            for key, share in read.items():
                _run['done'][key] = max(_run['done'].get(key, 0.0), share)
            done = dict(_run['done'])
    total = sum(weights.values()) or 1.0
    fraction = sum(weight * done.get(key, 0.0) for key, weight in weights.items()) / total
    return {'state': 'generating', 'stage': 'cards', 'fraction': round(min(1.0, fraction), 4), 'elapsed': round(elapsed, 2)}
