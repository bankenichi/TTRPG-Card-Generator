"""Desktop side of the parity check: a clean app instance with the bundled SRD library.

    python-env\\python.exe -s -X utf8 tools\\parity\\desktop_run.py <instance dir> <out dir> [--no-export] [--sheets 1,4,35]

1. Copies the working tree's tracked files into <instance dir> (the app as it would be installed).
2. Installs the bundled SRD 5.2.1 archive as its library, exactly as the installer does; or,
   with --library <tree>, copies that library-shaped tree's data/ and prerelease/ folders in
   (for the full library: generators\\data). Use a separate instance dir for each library.
3. Starts the instance's own server and posts the deck request the workbench sends for
   "every category, no filters, default appearance" to /generate.
4. Exports the deck with pdf_export.render_pdf (what /export-pdf runs), keeping the fitted
   layout of every sheet as evidence.
Writes request.json, generate.json, the sheet files, cards.pdf, export.json and layouts/ to <out dir>.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument('instance', type=Path); parser.add_argument('out', type=Path)
parser.add_argument('--no-export', action='store_true'); parser.add_argument('--sheets')
parser.add_argument('--port', type=int, default=8791)
parser.add_argument('--library', type=Path)
# The export as users get it: no evidence, so only the production checks run (pdf_export.VERIFY).
parser.add_argument('--production', action='store_true')
args = parser.parse_args()
instance, out = args.instance.resolve(), args.out.resolve()
out.mkdir(parents=True, exist_ok=True)

# 1. The app's files: everything git tracks, as it is in the working tree now.
tracked = subprocess.run(['git', '-C', str(REPO), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                         capture_output=True, check=True).stdout.decode('utf-8').split('\0')
for name in filter(None, tracked):
    # New files of this work are not committed yet; the user's own untracked files are not part of the app.
    if (name.startswith(('docs/', 'tools/', 'test_', 'Custom_Deck_', 'proof_', 'walkthrough')) or 'conflict' in name.lower()
            or not (REPO / name).is_file()):
        continue
    target = instance / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_bytes() != (REPO / name).read_bytes():
        shutil.copyfile(REPO / name, target)
for stale in list(instance.glob('Custom_Deck_*')) + list(instance.glob('.render-*')) + list(instance.glob('.pdf-jobs')):
    shutil.rmtree(stale) if stale.is_dir() else stale.unlink()

# The app's interpreter folder imports from its parent directory (python314._pth lists '..'), so the
# instance needs its own copy to run the instance's code and not the repository's.
if not (instance / 'python-env' / 'python.exe').is_file():
    shutil.copytree(REPO / 'python-env', instance / 'python-env', ignore=shutil.ignore_patterns('__pycache__'))
python = [str(instance / 'python-env' / 'python.exe'), '-s', '-X', 'utf8']
check = subprocess.run(python + ['-c', 'import card_controller; print(card_controller.SCRIPT_DIR)'], cwd=instance, capture_output=True, check=True)
if Path(check.stdout.decode().strip()).resolve() != instance:
    sys.exit('The instance would run code from ' + check.stdout.decode().strip())
environment = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(REPO / 'pdf-browser'), TTRPG_NO_BROWSER='1', PYTHONDONTWRITEBYTECODE='1')

# 2. The library, installed by the app's own installer code.
library_dir = instance / 'generators' / 'data'
if args.library:
    source = args.library.resolve()
    marker = library_dir / '.library-source'
    if not marker.is_file() or marker.read_text(encoding='utf-8') != str(source):
        shutil.rmtree(library_dir, ignore_errors=True)
        for folder in ('data', 'prerelease'):
            if (source / folder).is_dir():
                shutil.copytree(source / folder, library_dir / folder)
        marker.write_text(str(source), encoding='utf-8')
elif not (library_dir / 'data' / 'spells' / 'index.json').is_file():
    subprocess.run(python + ['-c', "from verified_srd import install_bundled_srd; print(install_bundled_srd('generators/data'))"],
                   cwd=instance, env=environment, check=True)

# 3. The deck request, through the instance's own server.
server = subprocess.Popen(python + ['-c', f'import card_controller; card_controller.serve_gui({args.port})'], cwd=instance, env=environment,
                          stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
try:
    base = f'http://127.0.0.1:{args.port}'
    for _ in range(100):
        try:
            urllib.request.urlopen(base + '/', timeout=2).read(); break
        except OSError:
            time.sleep(0.2)
    catalog = json.loads(subprocess.run(python + ['-c', 'import card_controller; print(card_controller.get_datasets_json())'],
                                        cwd=instance, env=environment, capture_output=True, check=True).stdout.decode('utf-8'))
    request = {'datasets': [{'name': name, 'file': entry['file'], 'filters': {}} for name, entry in catalog.items()],
               'selectedAssets': {}, 'customAssets': {}}
    (out / 'request.json').write_text(json.dumps(request, indent=1), encoding='utf-8')
    started = time.monotonic()
    post = urllib.request.Request(base + '/generate', data=json.dumps(request).encode('utf-8'),
                                  headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    generated = json.loads(urllib.request.urlopen(post, timeout=600).read())
    generated['generate_seconds'] = round(time.monotonic() - started, 2)
    (out / 'generate.json').write_text(json.dumps(generated, indent=1), encoding='utf-8')
    print('generated', {k: v for k, v in generated.items() if k != 'type_counts'}, flush=True)
finally:
    server.terminate(); server.wait(timeout=20)

manifest = json.loads((instance / 'Custom_Deck_Cards.manifest.json').read_text(encoding='utf-8'))
sheets = out / 'sheets'
shutil.rmtree(sheets, ignore_errors=True); sheets.mkdir()
for name in manifest['files']:
    shutil.copyfile(instance / name, sheets / name)

# 4. The export.
if not args.no_export:
    files = manifest['files']
    if args.sheets:
        files = [files[int(n) - 1] for n in args.sheets.split(',')]
    layouts = out / 'layouts'; shutil.rmtree(layouts, ignore_errors=True)
    # The sheet list goes in a file: a whole library's 1,600 names overflow a Windows command line.
    listing = out / 'export-sheets.json'
    listing.write_text(json.dumps(files), encoding='utf-8')
    code = ("import json,sys,pdf_export;r=pdf_export.render_pdf(json.load(open(sys.argv[1],encoding='utf-8')),sys.argv[2],"
            "evidence_dir=sys.argv[3] or None,evidence_sheets=[]);r.pop('sheets');print(json.dumps(r))")
    if args.production:
        layouts = ''
    (out / 'cards.pdf').unlink(missing_ok=True)
    done = subprocess.run(python + ['-c', code, str(listing), str(out / 'cards.pdf'), str(layouts)], cwd=instance, env=environment,
                          capture_output=True)
    if done.returncode:
        sys.stderr.write(done.stderr.decode('utf-8', 'replace')[-3000:]); sys.exit(1)
    result = json.loads(done.stdout.decode('utf-8').strip().splitlines()[-1])
    (out / 'export.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('exported', result, flush=True)
