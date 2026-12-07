"""Security regressions: served files, dataset markup, asset paths and fetch URLs."""
import base64
import functools
import http.client
from http.server import HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import card_engine as engine
import data_paths


def fetch(handler_class, path, directory):
    server = HTTPServer(('127.0.0.1', 0), functools.partial(handler_class, directory=directory))
    worker = threading.Thread(target=server.handle_request); worker.start()
    connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
    try:
        connection.request('GET', path)
        response = connection.getresponse(); return response.status, response.read()
    finally:
        connection.close(); worker.join(timeout=5); server.server_close()


class ServedFilesTest(unittest.TestCase):
    """Every running server must keep the base handler's file allowlist."""

    def handlers(self):
        from card_controller import GeneratorRequestHandler
        from launcher import LauncherRequestHandler
        return (GeneratorRequestHandler, LauncherRequestHandler)

    def test_data_root_only_serves_json_and_never_hidden_files(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp, 'elsewhere', 'data')
            (data / '.git').mkdir(parents=True); (data / 'class').mkdir()
            (data / '.git' / 'config').write_text('[remote]', encoding='utf-8')
            (data / 'README.md').write_text('readme', encoding='utf-8')
            (data / 'class' / 'index.json').write_text('{"ok": 1}', encoding='utf-8')
            with patch.object(data_paths, 'discover_data_root', return_value=str(data)):
                for handler in self.handlers():
                    with self.subTest(handler=handler.__name__):
                        self.assertEqual(fetch(handler, '/generators/data/class/index.json', temp), (200, b'{"ok": 1}'))
                        self.assertEqual(fetch(handler, '/generators/data/.git/config', temp)[0], 404)
                        self.assertEqual(fetch(handler, '/generators/data/README.md', temp)[0], 404)


class DatasetMarkupTest(unittest.TestCase):
    PAYLOADS = (
        '<img src=x onerror=alert(1)>',
        '<script>alert(2)</script>',
        '<div class="a" onmouseover="alert(3)">x</div>',
        '<iframe srcdoc="<script>alert(4)</script>"></iframe>',
        '<span/onclick=alert(5)>x</span>',
        '<a href="javascript:alert(6)">x</a>',
        '<svg onload=alert(7)>',
    )

    def generate(self, data, passes=1):
        # The controller entry point every /generate request uses.
        from card_controller import generate_html_isolated
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'fixture.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            output = Path(temp) / 'deck.html'
            generate_html_isolated({'datasets': [{'file': str(path), 'filters': {}}] * passes}, str(output))
            return output.read_text(encoding='utf-8')

    def assert_inert(self, html):
        body = html[html.index('<body>'):html.rindex('<script>')]
        lowered = body.lower()
        import re
        # The engine draws its own icons, dividers and watermarks as plain inline shapes; no other <svg> is live.
        for tag in re.findall(r'<svg\b[^>]*>', lowered):
            self.assertRegex(tag, r'^<svg class="(icon-art|divider-art|watermark)" aria-hidden="true" ')
        for marker in ('<img', '<script', '<iframe', '<a ', 'onerror=', 'onmouseover=', 'onclick=', 'onload=',
                       'javascript:'):
            if marker.startswith('on') or marker == 'javascript:':
                # Inert text may mention these words; they must not sit inside a live tag.
                import re
                self.assertIsNone(re.search(r'<[a-z][^<>]*' + re.escape(marker), lowered), marker)
            else:
                self.assertNotIn(marker, lowered)

    def test_dataset_markup_in_names_and_rules_text_is_inert(self):
        for passes in (1, 2):
            for payload in self.PAYLOADS:
                with self.subTest(payload=payload, passes=passes):
                    html = self.generate({'skill': [{'name': 'Skill ' + payload, 'source': 'TST', 'page': 1,
                                                     'entries': ['Rules ' + payload, {'type': 'list', 'items': [payload]}]}]},
                                         passes)
                    self.assert_inert(html)
                    self.assertIn('Skill ', html); self.assertIn('Rules ', html)

    def test_table_column_styles_cannot_add_attributes(self):
        html = self.generate({'skill': [{'name': 'Table', 'source': 'TST', 'entries': [
            {'type': 'table', 'colLabels': ['A'], 'colStyles': ['x" onmouseover="alert(8)'], 'rows': [['1']]}]}]})
        self.assert_inert(html)

    def test_sanitizer_keeps_engine_markup_byte_for_byte(self):
        from safe_html import sanitize_card_html
        markup = ('<div class="card-slot"><div class="card portrait" style="--primary: #1B5E20; --icon-uri: url(\'data:image/svg+xml;base64,AAAA\');">'
                  '<h1 class="title" style="display: flex;"><span>Tools & Tinker\'s Tricks</span><span><b>Badge</b></span></h1>'
                  '<table class="card-table"><thead><tr><th class="col-2 text-center" style="white-space:nowrap">d4</th></tr></thead>'
                  '<tbody><tr><td>1-4 <i>Roll</i></td></tr></tbody></table><br><br/><strong class="card-strong">Hit:</strong>'
                  '<ul class="card-list"><li>&amp; &mdash; &#8212;</li></ul></div></div>')
        self.assertEqual(sanitize_card_html(markup), markup)

    def test_sanitizer_turns_unknown_markup_into_text(self):
        from safe_html import sanitize_card_html
        self.assertEqual(sanitize_card_html('a <img src=x onerror=alert(1)> b'), 'a &lt;img src=x onerror=alert(1)> b')
        self.assertEqual(sanitize_card_html('<span title="x">t</span>'), '<span title="x">t</span>')
        self.assertEqual(sanitize_card_html('<p onclick="x">t</p>'), '&lt;p onclick="x">t</p>')
        self.assertEqual(sanitize_card_html('<p>5 < 6</p>'), '<p>5 &lt; 6</p>')


class AssetPathTest(unittest.TestCase):
    def post(self, path, body):
        from card_controller import GeneratorRequestHandler
        server = HTTPServer(('127.0.0.1', 0), GeneratorRequestHandler)
        worker = threading.Thread(target=server.handle_request); worker.start()
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
        try:
            connection.request('POST', path, json.dumps(body), {'Content-Type': 'application/json', 'Accept': 'application/json'})
            response = connection.getresponse(); return response.status, response.read()
        finally:
            connection.close(); worker.join(timeout=30); server.server_close()

    def test_card_back_requests_cannot_embed_files_outside_the_icon_folder(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            outside = Path(temp, 'secret.svg'); outside.write_text('<svg><text>top secret</text></svg>', encoding='utf-8')
            for name in (str(outside), os.path.relpath(outside, engine.ICON_DIR)):
                with self.subTest(name=name):
                    status, body = self.post('/generate_backs', {'selectedAssets': {'cardBack': name}})
                    self.assertEqual(status, 400)
                    self.assertIn(b'Unknown cardBack image', body)

    def test_deck_requests_reject_unknown_assets_and_unsafe_uploads(self):
        from card_controller import validate_payload
        bad = (
            {'selectedAssets': {'cardBack': '../../secret.txt'}},
            {'selectedAssets': {'watermark': 'C:/Windows/win.ini'}},
            {'customAssets': {'watermark': 'data:image/svg+xml;base64,AAAA" onmouseover="alert(1)'}},
            {'customAssets': {'cardBack': 'javascript:alert(1)'}},
        )
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_payload(dict(payload, datasets=[]))
        name = next(p.name for p in Path(engine.ICON_DIR).glob('*.svg'))
        ok = {'datasets': [], 'selectedAssets': {'cardBack': name, 'watermark': 'Default'},
              'customAssets': {'background': 'data:image/svg+xml;base64,' + base64.b64encode(b'<svg/>').decode()}}
        self.assertIs(validate_payload(ok), ok)


class PrereleaseFetchTest(unittest.TestCase):
    def test_git_fetch_rejects_options_and_non_https_urls(self):
        import prerelease_sync
        for url in ('--upload-pack=calc.exe', '-c core.fsmonitor=calc', 'http://example.com/repo.git',
                    'file:///C:/secret', 'ext::sh -c calc', 'C:\\local\\repo'):
            with self.subTest(url=url), patch('subprocess.run') as run:
                self.assertFalse(prerelease_sync._fetch_via_git(url, 'dest', 'git'))
                run.assert_not_called()

    def test_git_fetch_separates_the_url_from_options(self):
        import prerelease_sync
        with patch('subprocess.run') as run:
            self.assertTrue(prerelease_sync._fetch_via_git('https://example.com/repo.git', 'dest', 'git'))
        command = run.call_args.args[0]
        self.assertEqual(command[-3:], ['--', 'https://example.com/repo.git', 'dest'])

    def test_zip_fetch_rejects_non_https_urls(self):
        import prerelease_sync
        for url in ('http://example.com/a.zip', 'file:///C:/secret.zip', 'ftp://example.com/a.zip'):
            with self.subTest(url=url), patch('urllib.request.urlretrieve') as retrieve, tempfile.TemporaryDirectory() as temp:
                self.assertFalse(prerelease_sync._fetch_via_zip(url, temp))
                retrieve.assert_not_called()



class RemoteFetchTest(unittest.TestCase):
    """Imported text cannot make the page load anything from outside it (2026-12-06)."""

    def test_styles_may_only_hold_the_engines_own_data_images(self):
        from safe_html import sanitize_card_html as clean
        for markup in ('<span style="background:url(https://e.x/p.png)">a</span>',
                       '<span style="background:u&#114;l(https://e.x/p.png)">a</span>',
                       r'<span style="background:u\72l(https://e.x/p.png)">a</span>',
                       '<span style="background:url(&quot;//e.x/p.png&quot;)">a</span>',
                       '<span style="background-image:image-set(&quot;https://e.x/a.png&quot; 1x)">a</span>',
                       """<span style="--x:'https://e.x/a.png'">a</span>"""):
            with self.subTest(markup=markup):
                self.assertTrue(clean(markup).startswith('&lt;span'), clean(markup))
        engine_style = ("""<div class="card x" style="--primary: #fff; --icon-uri: url('data:image/svg+xml;base64,AA'); """
                        """--bg-uri: url('')">ok</div>""")
        self.assertEqual(clean(engine_style), engine_style)
        family = """<span style="font-family:'Open Sans'">a</span>"""
        self.assertEqual(clean(family), family)


class ImportLimitTest(unittest.TestCase):
    def test_zip_with_too_many_files_is_refused_before_extraction(self):
        import io, zipfile
        import data_install
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for n in range(5):
                archive.writestr(f'data/{n}.json', '{}')
        with tempfile.TemporaryDirectory() as temp, patch.object(data_install, 'MAX_ZIP_ENTRIES', 4),                 zipfile.ZipFile(buffer) as archive:
            with self.assertRaisesRegex(ValueError, 'more than'):
                data_install.safe_extract(archive, temp)
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_git_import_takes_only_https_ssh_or_a_local_path(self):
        import launcher
        with patch.object(launcher, 'get_git_cmd', return_value='git'), patch('subprocess.run') as run:
            for url in ('http://example.com/r.git', 'git://example.com/r.git', 'ext::sh -c calc', 'file:///C:/x', 'fd::17'):
                with self.subTest(url=url):
                    ok, message = launcher.setup_from_git(url)
                    self.assertFalse(ok); self.assertIn('HTTPS', message)
            run.assert_not_called()


class PaperTest(unittest.TestCase):
    def test_a4_keeps_the_letter_page_centred_and_unscaled(self):
        from pypdf import PdfReader, PdfWriter
        from pdf_pages import set_paper, paper_of
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'deck.pdf')
            writer = PdfWriter(); writer.add_blank_page(612, 792); writer.add_blank_page(612, 792)
            with open(path, 'wb') as output:
                writer.write(output)
            original = path.read_bytes()
            letter = Path(temp, 'letter.pdf'); letter.write_bytes(original)
            set_paper(letter, 'Letter')
            self.assertTrue(letter.read_bytes().startswith(original))     # an incremental update: checked bytes kept
            reader = PdfReader(letter)
            self.assertEqual(reader.trailer['/Root']['/ViewerPreferences']['/PrintScaling'], '/None')
            self.assertEqual([float(v) for v in reader.pages[0].mediabox], [0, 0, 612, 792])
            self.assertEqual(paper_of(letter), 'Letter')
            set_paper(path, 'A4')
            self.assertTrue(path.read_bytes().startswith(original))
            reader = PdfReader(path)
            self.assertEqual(reader.trailer['/Root']['/ViewerPreferences']['/PrintScaling'], '/None')
            self.assertEqual(len(reader.pages), 2)
            for page in reader.pages:
                # Android's print system assumes a box at 0,0: the box starts there, the drawing is moved
                # (8.36 points left, 24.94 up: centred as on Letter) and never scaled.
                self.assertEqual([round(float(v), 4) for v in page.mediabox], [0, 0, 595.2756, 841.8898])
                data = page.get_contents().get_data()
                self.assertTrue(data.startswith(b'q 1 0 0 1 -8.3622 24.9449 cm\n'))
                self.assertTrue(data.endswith(b'\nQ\n'))
            self.assertEqual(paper_of(path), 'A4')
            with self.assertRaises(ValueError):
                set_paper(path, 'Legal')

if __name__ == '__main__':
    unittest.main()
