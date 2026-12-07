import os
import sys
import json
import webbrowser
from html import escape
from http.server import SimpleHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from local_http import LocalRequestHandler
from deck_output import write_batches
from deck_build import write_text
from pdf_export import start_export, export_status

# Import the core engine logic
from card_engine import generate_html, generate_backs_html
from data_paths import (
    remap_dataset_catalog,
    resolve_dataset_path,
    discover_data_root,
    GENERATORS_DIR,
)
import additional_library
from prerelease_sync import playtest_indexes_ready
from render_assets import validate_custom_assets
from safe_html import sanitize_deck_file

# ---------------------------------------------------------------------------
# ICON DIRECTORY SCANNER
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CWD = os.getcwd()
possible_dirs = [os.path.join(SCRIPT_DIR, "icons"), os.path.join(CWD, "icons")]
ICON_DIR = next((d for d in possible_dirs if os.path.isdir(d)), possible_dirs[0])


def generate_html_isolated(payload, output_html_path=None, keep_document=False):
    """Generate the deck for a request: each datasets[] entry in its own pass (see deck_build)."""
    from deck_build import generate_deck
    return generate_deck(payload, output_html_path or "Custom_Deck_Cards.html", generate_html, SCRIPT_DIR,
                         keep_document=keep_document)


def get_available_svgs():
    bg_files, wm_files, cb_files = [], [], []
    if os.path.isdir(ICON_DIR):
        for f in os.listdir(ICON_DIR):
            if f.endswith('.svg'):
                fl = f.lower()
                # Tightened to parchment-background to avoid grabbing backgrounds.svg
                if 'parchment-background' in fl: bg_files.append(f)
                if 'watermark' in fl: wm_files.append(f)
                if 'card-back' in fl or 'cardback' in fl: cb_files.append(f)
                
    # Sort alphabetically first
    bg_files = sorted(list(set(bg_files)))
    wm_files = sorted(list(set(wm_files)))
    cb_files = sorted(list(set(cb_files)))

    # Force the core defaults to the top of the list
    if 'parchment-background.svg' in bg_files:
        bg_files.remove('parchment-background.svg')
    bg_files.insert(0, 'parchment-background.svg')

    if 'watermark-emblem.svg' in wm_files:
        wm_files.remove('watermark-emblem.svg')
    wm_files.insert(0, 'watermark-emblem.svg')

    if 'card-back.svg' in cb_files:
        cb_files.remove('card-back.svg')
    cb_files.insert(0, 'card-back.svg')

    return json.dumps({
        "backgrounds": bg_files,
        "watermarks": wm_files,
        "cardBacks": cb_files
    })

# ---------------------------------------------------------------------------
# CONTROLLER UI & SERVER
# ---------------------------------------------------------------------------
def _paths_exist(files):
    if not files:
        return False
    seq = files if isinstance(files, list) else [files]
    return any(os.path.exists(resolve_dataset_path(p)) for p in seq)


def get_datasets_json():
    path = os.path.join(SCRIPT_DIR, "datasets.json")
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            catalog = json.load(f)
        remap_dataset_catalog(catalog)
        root = discover_data_root()
        ready = bool(root and playtest_indexes_ready(root))
        for entry in catalog.values():
            if not isinstance(entry, dict):
                continue
            if not ready or not _paths_exist(entry.get("playtestFile")):
                entry.pop("playtestFile", None)
                entry.pop("combinedFile", None)
                if isinstance(entry.get("filters"), dict):
                    entry["filters"].pop("playtest", None)
        # Each added library is a source material of its own (additional_library).
        additional_library.attach_to_catalog(catalog, GENERATORS_DIR, SCRIPT_DIR)
        # Offer only categories and filter values the installed data has (catalog_options).
        from catalog_options import fit_catalog
        fit_catalog(catalog, os.path.join(SCRIPT_DIR, ".catalog-options.json"))
        return json.dumps(catalog)
    return "{}"

def get_index_html(svg_options_json):
    from workbench_ui import render_workbench
    return render_workbench(get_datasets_json(), svg_options_json)


def validate_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected a deck request')
    allowed = set()
    for dataset in json.loads(get_datasets_json()).values():
        for key in ('file', 'playtestFile', 'combinedFile'):
            value = dataset.get(key, [])
            allowed.update(os.path.normcase(os.path.abspath(resolve_dataset_path(f)))
                           for f in (value if isinstance(value, list) else [value]))
        allowed.update(os.path.normcase(os.path.abspath(library['file'])) for library in dataset.get('libraries', []))
    for dataset in payload.get('datasets', []):
        files = dataset.get('file', [])
        for filename in (files if isinstance(files, list) else [files]):
            if os.path.normcase(os.path.abspath(resolve_dataset_path(filename))) not in allowed:
                raise ValueError('Select a dataset provided by this application')
    validate_assets(payload)
    return payload


def validate_assets(payload):
    """Assets are bundled icon names (or no back emblem) or base64 SVG/PNG uploads, never paths or markup."""
    selected = payload.get('selectedAssets') or {}
    custom = payload.get('customAssets') or {}
    if not isinstance(selected, dict) or not isinstance(custom, dict):
        raise ValueError('Invalid deck appearance settings')
    bundled = {f for f in (os.listdir(ICON_DIR) if os.path.isdir(ICON_DIR) else []) if f.lower().endswith('.svg')}
    for key, name in selected.items():
        if name not in (None, '', 'Default') and name not in bundled and not (key == 'emblem' and name == 'None'):
            raise ValueError(f'Unknown {key} image')
    validate_custom_assets({key: uri for key, uri in custom.items() if uri})


class GeneratorRequestHandler(LocalRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == '/generate-status':
            # Answered while /generate is still running (the server takes requests on threads).
            import generate_progress
            self.send_json(generate_progress.status())
            return
        if parsed.path == '/deck-search':
            from deck_output import search_deck
            query = parse_qs(parsed.query)
            self.send_json({'matches': search_deck(SCRIPT_DIR, query.get('kind', ['Cards'])[0], query.get('q', [''])[0][:200])})
            return
        if parsed.path == '/export-status':
            try:
                self.send_json(export_status(parse_qs(parsed.query).get('id', [''])[0]))
            except (ValueError, OSError) as exc:
                self.send_json({'error': str(exc)}, 400)
            return
        if parsed.path in additional_library.ROUTES:
            additional_library.respond(self, parsed.path, GENERATORS_DIR)
            return
        if parsed.path == '/data-setup':
            from workbench_ui import render_setup
            from data_paths import is_data_ready
            body = render_setup(is_data_ready(), in_generator=True).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == '/':
            svg_options = get_available_svgs()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(get_index_html(svg_options).encode('utf-8'))
            return
            
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        
        if parsed.path == '/export-pdf':
            try:
                payload = self.read_json()
                self.send_json({'id': start_export(payload.get('kind', 'Cards'), payload.get('paper', 'Letter'))}, 202)
            except (ValueError, OSError) as exc:
                self.send_json({'error': str(exc)}, 400)
            return

        if parsed.path in additional_library.ROUTES:
            additional_library.respond(self, parsed.path, GENERATORS_DIR)
            return

        if parsed.path in ('/setup', '/setup-zip'):
            from launcher import LauncherRequestHandler
            if parsed.path == '/setup':
                return LauncherRequestHandler.do_GET(self)
            return LauncherRequestHandler.do_POST(self)

        # Route for normal card fronts
        if parsed.path == '/generate':
            try:
                payload = validate_payload(self.read_json())
                output_filename = "Custom_Deck_Cards.html"
                
                # The deck stays in memory until it is split into its sheet files.
                output_path = os.path.join(SCRIPT_DIR, output_filename)
                import generate_progress
                try:
                    result = generate_html_isolated(payload, output_html_path=output_path, keep_document=True)
                    document = result.pop('document', None)
                    if result.get("card_count", 0):
                        manifest = write_batches(output_path, text=document, progress=generate_progress.writing)
                    else:
                        manifest = None
                        if document is not None:
                            write_text(output_path, document)
                finally:
                    generate_progress.end()     # the countdown's deck is written (or failed)
                
                if 'application/json' in self.headers.get('Accept', ''):
                    self.send_json({**result, 'sheet_count': manifest['sheet_count'] if manifest else 0,
                                    'deck': manifest.get('deck') if manifest else None,
                                    'preview': '/' + output_filename, 'kind': 'Cards'})
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                
                if result and isinstance(result, dict) and result.get("card_count", 0) > 0: 
                    cc = result["card_count"]
                    ic = result["item_count"]
                    tc = result["type_counts"]
                    
                    sorted_tc = sorted(tc.items(), key=lambda item: item[1], reverse=True)
                    badges = "".join([f'<span style="display: inline-block; background: #d0def4; color: #0b3c79; padding: 3px 8px; border-radius: 12px; font-size: 0.8em; margin: 0 4px 4px 0;"><strong>{escape(str(k))}:</strong> {v}</span>' for k, v in sorted_tc])
                    
                    html_resp = f'''
                    <div style="margin-bottom: 10px;">
                        <span style="font-size: 1.1em; color: #111;">Success! Generated a deck of <strong>{cc}</strong> cards from <strong>{ic}</strong> unique items.</span>
                    </div>
                    <div style="margin-bottom: 15px;">
                        {badges}
                        <p>{manifest['sheet_count']} sheets in one continuous preview.</p>
                    </div>
                    <p><a href="/{output_filename}" target="_blank" style="text-decoration: none; font-weight: bold; background: #2d7aeb; color: #fff; padding: 8px 16px; border-radius: 6px;">Open Custom Deck</a> <button onclick="exportPdf('Cards')">Export PDF</button></p>
                    '''
                    self.wfile.write(html_resp.encode('utf-8'))
                else: 
                    self.wfile.write(b'<p style="color: #d32f2f;">No cards matched your filter criteria.</p>')
            except Exception as e:
                if 'application/json' in self.headers.get('Accept', ''):
                    self.send_json({'error': str(e)}, 400 if isinstance(e, ValueError) else 500)
                    return
                self.send_response(500)
                self.end_headers()
                self.wfile.write(f'Server Error: {__import__("html").escape(str(e))}'.encode('utf-8'))
            return
            
        # Route for card backs
        if parsed.path == '/generate_backs':
            try:
                payload = validate_payload(self.read_json())
                output_filename = "Custom_Deck_Backs.html"
                
                generate_backs_html(payload, output_html_path=os.path.join(SCRIPT_DIR, output_filename))
                manifest = write_batches(os.path.join(SCRIPT_DIR, output_filename))
                if 'application/json' in self.headers.get('Accept', ''):
                    self.send_json({'card_count': 9, 'item_count': 9, 'type_counts': {},
                                    'sheet_count': manifest['sheet_count'], 'deck': manifest.get('deck'),
                                    'preview': '/' + output_filename, 'kind': 'Backs'})
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                
                html_resp = f'''
                <div style="margin-bottom: 10px;">
                    <span style="font-size: 1.1em; color: #111;">Success! Generated a printable page of Card Backs.</span>
                </div>
                <p><a href="/{output_filename}" target="_blank" style="text-decoration: none; font-weight: bold; background: #2e7d32; color: #fff; padding: 8px 16px; border-radius: 6px;">Open Card Backs</a> <button onclick="exportPdf('Backs')">Export PDF</button></p>
                '''
                self.wfile.write(html_resp.encode('utf-8'))
            except Exception as e:
                if 'application/json' in self.headers.get('Accept', ''):
                    self.send_json({'error': str(e)}, 400 if isinstance(e, ValueError) else 500)
                    return
                self.send_response(500)
                self.end_headers()
                self.wfile.write(f'Server Error: {__import__("html").escape(str(e))}'.encode('utf-8'))
            return

def serve_gui(port=8000):
    server_address = ('127.0.0.1', port)
    # Threads, so the countdown's /generate-status is answered while a deck is generated
    # (generate_progress allows one deck at a time).
    httpd = ThreadingHTTPServer(server_address, GeneratorRequestHandler)
    httpd.daemon_threads = True
    url = f'http://localhost:{port}/'
    print(f'Serving card generator UI at {url}')
    if os.environ.get("TTRPG_NO_BROWSER") != "1":
        webbrowser.open(url)
    try: 
        httpd.serve_forever()
    except KeyboardInterrupt: 
        print('\nServer stopped.')
        httpd.server_close()

if __name__ == '__main__':
    serve_gui()
