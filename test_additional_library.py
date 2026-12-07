"""Added libraries (additional_library): a spellbook or homebrew imported beside the main library, data only."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import additional_library as library

SPELL = {
    "name": "Ember Lance", "source": "HSB", "level": 3, "school": "V",
    "time": [{"number": 1, "unit": "action"}],
    "range": {"type": "line", "distance": {"type": "feet", "amount": 60}},
    "components": {"v": True, "s": True, "m": "a charred splinter of oak"},
    "duration": [{"type": "instant"}],
    "meta": {"ritual": True},
    "classes": {"fromClassList": [{"name": "Sorcerer"}, {"name": "Wizard"}]},
    "entries": ["Each creature in the line takes {@damage 6d6} Fire damage.<script>alert(1)</script>"],
    "entriesHigherLevel": [{"type": "entries", "name": "Using a Higher-Level Spell Slot",
                            "entries": ["The damage increases by {@scaledamage 6d6|3-9|1d6}."]}],
}
BOOK = {"_meta": {"sources": [{"json": "HSB", "abbreviation": "HSB", "full": "Homebrew Spellbook"}]},
        "spell": [SPELL], "script": "import os; os.remove('x')", "_note": ["ignored"]}


def encoded(document):
    return json.dumps(document).encode('utf-8')


class AdditionalLibraryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.generators = Path(self.temp.name, 'generators')
        self.generators.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_spellbook_is_kept_as_data_only(self):
        added = library.import_library(self.generators, 'book.json', encoded(BOOK))
        self.assertEqual(added['name'], 'Homebrew Spellbook')
        self.assertEqual(added['categories'], {'Spells': 1})
        folder = self.generators / 'additional' / added['id']
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['library.json', 'spells.json'])
        self.assertEqual(json.loads((folder / 'spells.json').read_text(encoding='utf-8')), {'spell': [SPELL]})
        listed = library.list_libraries(self.generators)
        self.assertEqual([entry['id'] for entry in listed], [added['id']])
        self.assertEqual(listed[0]['sources'][0]['abbreviation'], 'HSB')

    def test_same_sources_update_in_place_and_remove_deletes_only_that_library(self):
        first = library.import_library(self.generators, 'book.json', encoded(BOOK))
        second_book = dict(BOOK, spell=[SPELL, dict(SPELL, name='Frost Lance')])
        again = library.import_library(self.generators, 'book-v2.json', encoded(second_book))
        self.assertTrue(again['replaced'])
        self.assertEqual(again['id'], first['id'])
        self.assertEqual(again['categories'], {'Spells': 2})
        other = library.import_library(self.generators, 'other.json', encoded(
            {"_meta": {"sources": [{"json": "OTH", "full": "Homebrew Spellbook"}]}, "spell": [dict(SPELL, source='OTH')]}))
        self.assertEqual(other['name'], 'Homebrew Spellbook (2)')
        library.remove_library(self.generators, first['id'])
        self.assertEqual([entry['id'] for entry in library.list_libraries(self.generators)], [other['id']])
        for wrong in ('../x', first['id'], '', None, 'ABCDEF123456'):
            with self.assertRaises(ValueError):
                library.remove_library(self.generators, wrong)

    def test_zip_keeps_known_arrays_and_refuses_empty_or_broken_imports(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('repo-main/spell/book.json', encoded(BOOK))
            archive.writestr('repo-main/item/things.json', encoded(
                {"_meta": {"sources": [{"json": "HIT", "full": "Homebrew Items"}]}, "item": [{"name": "Lantern"}]}))
            archive.writestr('repo-main/package.json', '{"scripts": {"postinstall": "rm -rf /"}}')
            archive.writestr('repo-main/run.py', 'print(1)')
            archive.writestr('repo-main/broken.json', '{')
        added = library.import_library(self.generators, 'repo.zip', stream.getvalue())
        self.assertEqual(added['categories'], {'Spells': 1, 'Items': 1})
        self.assertEqual(added['name'], 'repo')
        items = json.loads((self.generators / 'additional' / added['id'] / 'items.json').read_text(encoding='utf-8'))
        self.assertEqual(items, {'item': [{'name': 'Lantern', 'source': 'HIT'}]})
        for name, data in (('empty.json', b'{"spells": "no"}'), ('bad.json', b'not json'), ('x.zip', b'PK\x03\x04broken'),
                           ('none.json', b'')):
            with self.subTest(name=name), self.assertRaises(ValueError):
                library.import_library(self.generators, name, data)

    def test_addresses_are_https_and_github_pages_become_downloads(self):
        self.assertEqual(library.download_address('https://github.com/me/brew'), 'https://github.com/me/brew/archive/HEAD.zip')
        self.assertEqual(library.download_address('https://github.com/me/brew.git'), 'https://github.com/me/brew/archive/HEAD.zip')
        self.assertEqual(library.download_address('https://github.com/me/brew/tree/dev'),
                         'https://github.com/me/brew/archive/refs/heads/dev.zip')
        self.assertEqual(library.download_address('https://github.com/me/brew/blob/main/spells/book.json'),
                         'https://raw.githubusercontent.com/me/brew/main/spells/book.json')
        self.assertEqual(library.download_address('https://example.com/book.json'), 'https://example.com/book.json')
        for wrong in ('http://example.com/book.json', 'file:///etc/passwd', 'ftp://x/y.zip', 'https://u:p@example.com/a',
                      'https://example.com/a b', 'git@github.com:me/brew.git', ''):
            with self.subTest(url=wrong), self.assertRaises(ValueError):
                library.download_address(wrong)

    def test_catalog_offers_each_library_as_a_source_material(self):
        added = library.import_library(self.generators, 'book.json', encoded(BOOK))
        catalog = {'Spells': {'file': 'generators/data/data/spells/index.json', 'filters': {'level': []}},
                   'Items': {'file': 'generators/data/data/items.json', 'filters': {}}}
        library.attach_to_catalog(catalog, self.generators, self.temp.name)
        self.assertEqual(catalog['Spells']['libraries'],
                         [{'name': 'Homebrew Spellbook', 'file': f'generators/additional/{added["id"]}/spells.json'}])
        self.assertEqual(catalog['Spells']['filters']['playtest'], ['Official', 'Homebrew Spellbook'])
        self.assertNotIn('libraries', catalog['Items'])
        reserved = library.import_library(self.generators, 'o.json', encoded(
            {"_meta": {"sources": [{"json": "OFF", "full": "Official"}]}, "spell": [dict(SPELL, source='OFF')]}))
        self.assertEqual(reserved['name'], 'Official (added)')

    def test_library_spell_prints_as_a_card(self):
        from card_engine import generate_html
        added = library.import_library(self.generators, 'book.json', encoded(BOOK))
        source = self.generators / 'additional' / added['id'] / 'spells.json'
        document = generate_html({'datasets': [{'file': str(source), 'filters': {}}]}, document_only=True)['document']
        for text in ('Ember Lance', 'Evocation', 'Sorcerer, Wizard', 'Ritual', '60 feet (line)', '6d6', '1d6'):
            self.assertIn(text, document)
        from safe_html import sanitize_card_html
        self.assertNotIn('<script>alert', sanitize_card_html(document))

    def test_requests_add_list_and_remove(self):
        class Handler:
            def __init__(self, command, body=b'', headers=None):
                self.command, self.rfile = command, io.BytesIO(body)
                self.headers = dict({'Content-Length': str(len(body))}, **(headers or {}))
            def read_json(self):
                return json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            def send_json(self, obj, status=200):
                self.answer = (status, obj)

        def ask(path, command='POST', body=b'', headers=None):
            handler = Handler(command, body, headers)
            library.respond(handler, path, self.generators)
            return handler.answer

        status, result = ask('/additional-import', body=encoded(BOOK), headers={'X-File-Name': 'book%20one.json'})
        self.assertEqual((status, result['message']), (200, 'Homebrew Spellbook added: 1 spells.'))
        identifier = result['libraries'][0]['id']
        self.assertEqual(ask('/additional-libraries', 'GET')[1]['libraries'],
                         [{'id': identifier, 'name': 'Homebrew Spellbook', 'origin': 'book one.json', 'sources': ['HSB'],
                           'categories': {'Spells': 1}}])
        self.assertEqual(ask('/additional-remove', 'GET')[0], 405)
        self.assertEqual(ask('/additional-url', body=b'{"url": "http://example.com/a.json"}'),
                         (400, {'error': 'Enter an HTTPS address'}))
        self.assertEqual(ask('/additional-import', body=b'[]')[0], 400)
        status, result = ask('/additional-remove', body=json.dumps({'id': identifier}).encode())
        self.assertEqual((status, result['libraries']), (200, []))

    def test_source_labels_name_library_sources(self):
        from source_labels import load_source_labels
        library.import_library(self.generators, 'book.json', encoded(BOOK))
        data = self.generators / 'data'
        (data / 'data').mkdir(parents=True)
        labels = load_source_labels(str(data))
        self.assertEqual(labels['hsb'], {'code': 'HSB', 'label': 'HSB', 'full': 'Homebrew Spellbook'})


if __name__ == '__main__':
    unittest.main()
