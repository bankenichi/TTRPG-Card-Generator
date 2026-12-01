"""How far the deck being generated has got: the workbench's countdown (GET /generate-status).

Generation is split into tasks (a category, or on Android a slice of one), each weighed by what it
costs (COST, measured). While a task plans its cards, card_engine reports how many it has done
(card_engine.PROGRESS, every 20 items); a task's share is then LOAD for reading its data plus the
rest by its cards. Worker processes (Android) can't call in here: they write "done total" to a
small file that status() reads. Reporting costs a counter now and then; nothing else runs for it.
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
# Share of a task spent reading and grouping its data before the first card is planned, and the share
# by the end of planning (rendering and labelling the cards take the rest).
LOAD, PLANNED = 0.15, 0.9

_lock = threading.Lock()
_run = None          # {'started': seconds, 'weights': {key: weight}, 'done': {key: share}, 'files': {key: path}}


def cost(part, root='.'):
    """A deck part's weight: its category's measured cost, else its files' size (a second a 2 MB file)."""
    dataset = (part.get('datasets') or [{}])[0]
    if dataset.get('name') in COST:
        return COST[dataset['name']]
    files = dataset.get('file', [])
    total = 0
    for name in files if isinstance(files, list) else [files]:
        try:
            total += os.path.getsize(os.path.join(root, name))
        except (OSError, TypeError):
            pass
    return total / 2_000_000 or 0.1


def begin(weights):
    """Start tracking a deck's tasks ({key: weight}); a second deck at once is refused."""
    global _run
    with _lock:
        if _run is not None and _run.get('owner') != threading.get_ident():
            raise RuntimeError('A deck is already being generated.')
        _run = {'started': time.monotonic(), 'weights': {key: max(0.0, float(w)) for key, w in weights.items()},
                'done': {}, 'files': {}, 'owner': threading.get_ident()}


def end():
    global _run
    with _lock:
        _run = None


def _share(done, total):
    return LOAD + (PLANNED - LOAD) * (done / total if total else 1.0)


def report(key, done, total):
    with _lock:
        if _run is not None:
            _run['done'][key] = _share(done, total)


def complete(key):
    with _lock:
        if _run is not None:
            _run['done'][key] = 1.0
            _run['files'].pop(key, None)


def watch(key, path):
    """A task running in another process reports through this file ("done total")."""
    with _lock:
        if _run is not None:
            _run['files'][key] = path


def file_reporter(path):
    """card_engine.PROGRESS for a worker process: the counts, written over the file."""
    def write(done, total):
        try:
            with open(path, 'w', encoding='ascii') as target:
                target.write(f'{done} {total}')
        except OSError:
            pass                       # the countdown is only less exact
    return write


@contextmanager
def task(key):
    """Run one task in this process, its cards reported as card_engine plans them."""
    import card_engine
    card_engine.PROGRESS = lambda done, total: report(key, done, total)
    try:
        yield
    finally:
        card_engine.PROGRESS = None
    complete(key)


def status():
    """{'state': 'idle'} or {'state': 'generating', 'fraction': 0..1, 'elapsed': seconds}."""
    with _lock:
        if _run is None:
            return {'state': 'idle'}
        weights, done, files = dict(_run['weights']), dict(_run['done']), dict(_run['files'])
        elapsed = time.monotonic() - _run['started']
    for key, path in files.items():
        try:
            with open(path, encoding='ascii') as source:
                numbers = source.read().split()
            done[key] = _share(int(numbers[0]), int(numbers[1]))
        except (OSError, ValueError, IndexError):
            pass
    total = sum(weights.values()) or 1.0
    fraction = sum(weight * done.get(key, 0.0) for key, weight in weights.items()) / total
    return {'state': 'generating', 'fraction': round(min(1.0, fraction), 4), 'elapsed': round(elapsed, 2)}
