"""How far the deck being generated has got: the workbench's countdown (GET /generate-status).

Generation is split into tasks (a category, or on Android a slice of one), each weighed by what it
costs (COST, measured). While a task plans its cards, card_engine reports how many it has done
(card_engine.PROGRESS, every 20 items); a task's share is then LOAD for reading its data plus the
rest by its cards. Worker processes (Android) can't call in here: they write "done total" to a
small file that status() reads. Reporting costs a counter now and then; nothing else runs for it.

The tasks are not the whole of it: after them the deck is put together (merged, labelled) and its sheet
files are written, a third of the time on a phone running six processes. The tasks fill TASKS of the
fraction (set by begin), the rest is the assembly (assembling, then one step a sheet as it is written),
so the fraction keeps pace with the time it takes and the countdown can follow it.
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
# Share of the whole taken by the tasks when they run one after another (desktop, measured: 21.2 of 23.6 s for a
# full library); in parallel processes (Android, measured on a Galaxy S26: 10.9 of 16.2 s) see android_generate.
TASKS = 0.9
# Share of the assembly done once the deck is merged and labelled (writing its sheets is the rest).
MERGED = 0.3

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


def begin(weights, tasks=None):
    """Start tracking a deck's tasks ({key: weight}, taking `tasks` of the whole, TASKS if not given); a second
    deck at once is refused (one whose tasks are done and is only being written is not in the way)."""
    global _run
    with _lock:
        if _run is not None and _run.get('owner') not in (None, threading.get_ident()):
            raise RuntimeError('A deck is already being generated.')
        started = _run['started'] if _run is not None and _run.get('owner') == threading.get_ident() else time.monotonic()
        _run = {'started': started, 'weights': {key: max(0.0, float(w)) for key, w in weights.items()},
                'done': {}, 'files': {}, 'owner': threading.get_ident(), 'tail': 0.0,
                'tasks': TASKS if tasks is None else float(tasks)}


def tasks_done():
    """Every task has finished: the deck is being put together and written (assembling, writing; end when written)."""
    with _lock:
        if _run is not None:
            _run['done'] = {key: 1.0 for key in _run['weights']}
            _run['files'] = {}
            _run['owner'] = None


def assembling(share):
    """How far the assembly has got, 0..1 (MERGED once merged and labelled)."""
    with _lock:
        if _run is not None:
            _run['tail'] = max(_run['tail'], min(1.0, float(share)))


def writing(done, total):
    """write_batches' progress: sheets written of total."""
    assembling(MERGED + (1 - MERGED) * (done / total if total else 1.0))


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
        elapsed, tail, share = time.monotonic() - _run['started'], _run['tail'], _run['tasks']
    for key, path in files.items():
        try:
            with open(path, encoding='ascii') as source:
                numbers = source.read().split()
            done[key] = _share(int(numbers[0]), int(numbers[1]))
        except (OSError, ValueError, IndexError):
            pass
    total = sum(weights.values()) or 1.0
    fraction = share * sum(weight * done.get(key, 0.0) for key, weight in weights.items()) / total + (1 - share) * tail
    return {'state': 'generating', 'fraction': round(min(1.0, fraction), 4), 'elapsed': round(elapsed, 2)}
