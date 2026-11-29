"""The files that decide a card's look are the ones listed for both apps (tools/shared_files.py)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'tools'))
import shared_files


class SharedFilesTest(unittest.TestCase):
    def test_every_shared_file_matches_the_list_both_apps_are_checked_against(self):
        listed = json.loads((ROOT / shared_files.LIST).read_text(encoding='utf-8'))
        # After changing a shared file: tools/shared_files.py --write, then --copy <android repo>.
        self.assertEqual(shared_files.differences(ROOT, listed), [])

    def test_what_decides_layout_is_on_the_list(self):
        listed = json.loads((ROOT / shared_files.LIST).read_text(encoding='utf-8'))
        for name in ('card_engine.py', 'card_layout.py', 'font_metrics.py', 'deck_build.py', 'deck_output.py', 'pdf_layout.py',
                     'pdf_pages.py', 'pdf_fills.py', 'render_assets.py', 'source_labels.py', 'safe_html.py', 'parser_utils.py',
                     'fonts/manifest.json', 'fonts/OpenSans-italic-700.ttf', 'plates/manifest.json', 'icons/parchment-background.svg'):
            self.assertIn(name, listed)


if __name__ == '__main__':
    unittest.main()
