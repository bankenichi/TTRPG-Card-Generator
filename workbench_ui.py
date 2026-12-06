"""Controller-only presentation. No generated-card styles or rendering logic."""
import html
import json
import sys
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent / 'ui'


def _read(name):
    return (UI_DIR / name).read_text(encoding='utf-8')


def _json(value):
    return json.dumps(value, ensure_ascii=False).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


# The interface font is fetched as the page starts (not when the first text is laid out), and shell.css
# holds text back until it is there (font-display: block): text no longer appears in a stand-in font and
# then jumps when Open Sans arrives. Both files come from the app's own server, so the wait is short.
_FONT_PRELOAD = ''.join(f'<link rel="preload" href="/fonts/OpenSans-normal-{weight}.ttf" as="font" type="font/ttf" crossorigin>'
                        for weight in (400, 700))


def _shell(text):
    return (text.replace('__SHELL_CSS__', _read('shell.css'))
            .replace('<meta charset="utf-8">', '<meta charset="utf-8">' + _FONT_PRELOAD, 1))


def _render(template, config, script):
    # The workbench and the viewer share the store of fitted sheets (sheet_cache.js).
    shared = _read('sheet_cache.js') + chr(10) if script in ('workbench.js', 'viewer.js') else ''
    return (_shell(_read(template))
            .replace('__BOOTSTRAP__', _json(config)).replace('__SCRIPT__', shared + _read(script)))


def render_workbench(datasets_json, svg_options_json, platform='desktop', pdf_export_enabled=True):
    config = {'datasets': json.loads(datasets_json), 'assets': json.loads(svg_options_json),
              'platform': platform, 'pdfExport': pdf_export_enabled}
    return (_render('workbench.html.template', config, 'workbench.js')
            .replace('__WORKBENCH_CSS__', _read('workbench.css')))


def render_setup(ready, platform='desktop', in_generator=False):
    return _render('setup.html.template', {'ready': ready, 'platform': platform, 'inGenerator': in_generator}, 'setup.js')


def render_installer():
    return _render('installer.html.template', {}, 'installer.js')


# Licence texts shown inline; larger files (Chromium's third-party notices, 2 MB) are named instead.
_INLINE_LICENCE_BYTES = 200_000


def _licences(android=None):
    """The open-source notices of what this platform ships, as <details> blocks (licenses/index.json)."""
    if android is None:
        android = hasattr(sys, 'getandroidapilevel')
    root = UI_DIR.parent
    blocks = []
    for entry in json.loads((root / 'licenses' / 'index.json').read_text(encoding='utf-8')):
        if ('android' if android else 'desktop') not in entry['platforms']:
            continue
        path = root / entry['file']
        if path.is_file() and path.stat().st_size <= _INLINE_LICENCE_BYTES:
            body = f'<pre>{html.escape(path.read_text(encoding="utf-8", errors="replace"))}</pre>'
        else:
            body = f'<p class="help">The full text is in the app folder: {html.escape(entry["file"])}</p>'
        blocks.append(f'<details class="licence"><summary><strong>{html.escape(entry["name"])}</strong> · '
                      f'{html.escape(entry["license"])}<br><span class="help">{html.escape(entry["notice"])}</span></summary>{body}</details>')
    return ''.join(blocks)


def render_about():
    return _shell(_read('about.html.template')).replace('__LICENCES__', _licences())


def render_privacy():
    return _shell(_read('privacy.html.template'))


def render_viewer(manifest):
    return (_render('viewer.html.template', manifest, 'viewer.js')
            .replace('__VIEWER_CSS__', _read('viewer.css')))
