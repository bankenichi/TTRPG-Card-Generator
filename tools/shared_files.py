"""Keep the code and assets that decide a card's look identical in the desktop and Android apps.

    python tools/shared_files.py --write                 # rewrite shared_files.json from this repository
    python tools/shared_files.py --check                 # this repository still matches shared_files.json
    python tools/shared_files.py --check <android repo>  # and so does the Android app's copy, file by file
    python tools/shared_files.py --copy <android repo>   # copy the shared files and the list to the Android app

Everything that decides what a card looks like (parsing, layout planning, the fit script, fonts,
artwork, the export checks) is one set of files used by both apps. shared_files.json lists each
with its SHA-256 (text files are hashed with "\\n" line ends). Each repository's tests check their
own copy against the list, so a change on one side fails until it is made on the other.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = 'shared_files.json'
ANDROID_SOURCE = 'app/src/main/python'
ANDROID_LIST = 'tests/' + LIST
TEXT = {'.py', '.json', '.js', '.css', '.template', '.svg', '.txt', '.md'}
# Platform glue with the same job but different code: where data lives, how the app is served.
NOT_SHARED = {'card_controller.py', 'parser_deities.py', 'sources.py', 'datasets.json', '__init__.py'}
PATTERNS = ('card_engine.py', 'merge_rule.py', 'catalog_options.py', 'card_layout.py', 'font_metrics.py', 'deck_build.py', 'generate_progress.py', 'variant_merge.py', 'deck_output.py', 'pdf_layout.py', 'pdf_pages.py',
            'pdf_fills.py', 'pdf_draw.js', 'pdf_writer.py', 'fit_guess.js', 'fit_guess.json', 'render_assets.py', 'rendered_pdf.py', 'safe_html.py', 'source_labels.py', 'icons.py', 'data_paths.py',
            'data_install.py', 'additional_library.py', 'local_http.py', 'verified_srd.py', 'workbench_ui.py', 'parser_*.py',
            'fonts/*', 'licenses/*', 'icons/*.svg', 'plates/*', 'ui/*', 'bundled_srd/srd-5.2.1.zip')


def digest(path):
    data = path.read_bytes()
    if path.suffix in TEXT:
        data = data.replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()


def shared(root):
    files = {}
    for pattern in PATTERNS:
        for path in sorted(root.glob(pattern)):
            name = path.relative_to(root).as_posix()
            if path.is_file() and path.name not in NOT_SHARED and '__pycache__' not in name:
                files[name] = digest(path)
    return files


def differences(root, listed):
    """Names whose file under `root` is missing or differs from the list, and shared files the list lacks."""
    wrong = [name for name, expected in listed.items() if not (root / name).is_file() or digest(root / name) != expected]
    return wrong + [name + ' (not listed)' for name in shared(root) if name not in listed]


if __name__ == '__main__':
    arguments = sys.argv[1:]
    if arguments[:1] == ['--write']:
        (ROOT / LIST).write_text(json.dumps(shared(ROOT), indent=1) + '\n', encoding='utf-8', newline='\n')
        print(len(shared(ROOT)), 'shared files listed')
    elif arguments[:1] == ['--copy'] and len(arguments) == 2:
        android = Path(arguments[1])
        listed = json.loads((ROOT / LIST).read_text(encoding='utf-8'))
        for name in listed:
            target = android / ANDROID_SOURCE / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file() or digest(target) != listed[name]:
                shutil.copyfile(ROOT / name, target); print('copied', name)
        shutil.copyfile(ROOT / LIST, android / ANDROID_LIST)
    elif arguments[:1] == ['--check']:
        listed = json.loads((ROOT / LIST).read_text(encoding='utf-8'))
        problems = ['desktop: ' + name for name in differences(ROOT, listed)]
        if len(arguments) == 2:
            android = Path(arguments[1])
            if (android / ANDROID_LIST).read_bytes().replace(b'\r\n', b'\n') != (ROOT / LIST).read_bytes().replace(b'\r\n', b'\n'):
                problems.append('android: its shared_files.json differs from the desktop one')
            problems += ['android: ' + name for name in differences(android / ANDROID_SOURCE, listed)]
        print('\n'.join(problems) if problems else f'{len(listed)} shared files identical')
        sys.exit(1 if problems else 0)
    else:
        sys.exit(__doc__)
