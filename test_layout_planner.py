"""layout_planner.js (the planner's search where a JavaScript engine is at hand: the Android app) gives the decks the
Python search gives. A change to the planner in card_layout.py must be made in layout_planner.js as well."""
import hashlib
import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(ROOT / 'pdf-browser'))


class LayoutPlannerTest(unittest.TestCase):
    def test_the_javascript_search_makes_the_same_decks(self):
        import card_engine
        import card_layout
        from playwright.sync_api import sync_playwright
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        # Items (tables, items of several cards) and Classes (long features split across cards).
        parts = [{'datasets': [{'name': name, 'file': catalog[name]['file'], 'filters': {}}], 'customAssets': {}, 'selectedAssets': {}}
                 for name in ('Items', 'Classes')]

        def decks():
            return [hashlib.sha256(card_engine.generate_html(part, document_only=True)['document'].encode()).hexdigest() for part in parts]

        expected = decks()
        calls = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', headless=True)
            page = browser.new_page()
            page.evaluate('([source, env]) => { window.planner = eval("(" + source + ")")(env); }',
                          [(ROOT / 'layout_planner.js').read_text(encoding='utf-8'), card_layout.planner_env()])

            def planner(text):
                calls.append(len(text))
                return page.evaluate('(text) => JSON.stringify(window.planner.planItems(JSON.parse(text)))', text)
            card_layout.PLANNER = planner
            try:
                self.assertEqual(decks(), expected)
            finally:
                card_layout.PLANNER = None
                browser.close()
        self.assertGreater(len(calls), 5)

    def test_a_failing_engine_leaves_the_search_to_python(self):
        import card_engine
        import card_layout
        catalog = json.loads((ROOT / 'datasets.json').read_text(encoding='utf-8'))
        part = {'datasets': [{'name': 'Feats', 'file': catalog['Feats']['file'], 'filters': {}}], 'customAssets': {}, 'selectedAssets': {}}
        expected = card_engine.generate_html(part, document_only=True)['document']

        def broken(text):
            raise RuntimeError('engine gone')
        card_layout.PLANNER = broken
        try:
            self.assertEqual(card_engine.generate_html(part, document_only=True)['document'], expected)
        finally:
            card_layout.PLANNER = None


if __name__ == '__main__':
    unittest.main()
