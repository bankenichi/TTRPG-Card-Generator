"""The geometric artwork set must keep resolver rules, card geometry and the sizes the layout relies on."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

import card_engine
import icons

ROOT = Path(__file__).resolve().parent


class IconContractTest(unittest.TestCase):
    def test_all_mapped_icons_exist_and_are_safe_monochrome_geometry(self):
        catalog = json.loads((ROOT / 'icon_catalog.json').read_text())
        self.assertTrue(set(icons.ICON_MAP.values()) <= set(catalog))
        allowed = {'svg', 'path', 'circle', 'line', 'polyline', 'polygon', 'rect', 'ellipse', 'g'}
        for name in catalog:
            with self.subTest(icon=name):
                svg = ET.fromstring((ROOT / 'icons' / (name + '.svg')).read_text())
                self.assertEqual(svg.attrib['viewBox'], '0 0 80 80')
                self.assertEqual((svg.attrib['width'], svg.attrib['height']), ('80','80'))
                for node in svg.iter():
                    self.assertIn(node.tag.split('}')[-1], allowed)
                    self.assertFalse(any(key.lower().startswith('on') or key.endswith('href') for key in node.attrib))
                    self.assertNotIn('filter', node.attrib)
                    for key in ('fill', 'stroke'):
                        if key in node.attrib:
                            self.assertIn(node.attrib[key], ('none', 'black', '#5a4a2f'))

    def test_existing_mapping_entries_and_resolver_precedence_are_unchanged(self):
        original = ast.parse(subprocess.check_output(['git', 'show', 'HEAD:icons.py'], cwd=ROOT).decode())
        current = ast.parse((ROOT / 'icons.py').read_text())
        old_map = next(ast.literal_eval(node.value) for node in original.body
                       if isinstance(node, ast.Assign) and any(getattr(t, 'id', None)=='ICON_MAP' for t in node.targets))
        self.assertTrue(all(icons.ICON_MAP[key] == value for key,value in old_map.items()))
        old_resolver = next(node for node in original.body if isinstance(node, ast.FunctionDef) and node.name=='resolve_card_icon_name')
        new_resolver = next(node for node in current.body if isinstance(node, ast.FunctionDef) and node.name=='resolve_card_icon_name')
        self.assertEqual(ast.dump(old_resolver), ast.dump(new_resolver))

    def test_type_icons_are_drawn_in_one_ink(self):
        # The geometric set (2026-11-30): every type icon is one ink, so a card's colour replaces it whole.
        for name in json.loads((ROOT / 'icon_catalog.json').read_text()):
            with self.subTest(icon=name):
                svg = ET.fromstring((ROOT / 'icons' / (name + '.svg')).read_text())
                colours = {node.attrib[key] for node in svg.iter() for key in ('fill', 'stroke') if key in node.attrib}
                self.assertLessEqual(colours, {'none', '#5a4a2f'})

    def test_divider_keeps_its_exact_size(self):
        # The fit script sizes the header around the divider: its box must not change with its drawing.
        svg = ET.fromstring((ROOT / 'icons' / 'ornamental-divider.svg').read_text())
        self.assertEqual((svg.attrib['viewBox'], svg.attrib['width'], svg.attrib['height']), ('0 0 200 10', '200', '10'))
        self.assertTrue(card_engine.inline_svg('ornamental-divider.svg', 'divider-art'))

    def test_emblems_are_drawn_inline_at_their_size(self):
        # Each watermark emblem is also a card back's emblem; both are drawn inline in the card's own colours.
        for path in sorted((ROOT / 'icons').glob('watermark-emblem*.svg')):
            with self.subTest(emblem=path.name):
                svg = ET.fromstring(path.read_text())
                self.assertEqual((svg.attrib['viewBox'], svg.attrib['width'], svg.attrib['height']), ('0 0 120 120', '120', '120'))
                self.assertTrue(card_engine.inline_svg(path.name, 'watermark'))

    def test_backgrounds_and_backs_are_square_card_insides(self):
        # Fronts and backs both fill a card's inside, which the card's rounded frame clips; the plate builder
        # reads the plain base rectangle that comes first.
        sys.path.insert(0, str(ROOT / 'tools'))
        import build_background_plates
        names = sorted(p.name for p in (ROOT / 'icons').glob('*.svg') if p.stem.startswith(('parchment-background', 'card-back')))
        self.assertEqual(names, ['card-back-2.svg', 'card-back-3.svg', 'card-back.svg', 'parchment-background-2.svg',
                                 'parchment-background-3.svg', 'parchment-background.svg'])
        for name in names:
            with self.subTest(artwork=name):
                text = (ROOT / 'icons' / name).read_text()
                svg = ET.fromstring(text)
                self.assertEqual((svg.attrib['viewBox'], svg.attrib['width'], svg.attrib['height']), ('0 0 750 1050', '2.5in', '3.5in'))
                self.assertIsNone(build_background_plates.shape(text)[1])
                self.assertIn(name, card_engine.BACK_COLOURS if name.startswith('card-back') else [name])

    def test_new_coverage_and_existing_priority(self):
        for dtype, target in {'monster':'bestiary','card':'decks','diseases':'conditions-diseases',
                              'vehicleUpgrade':'vehicle-upgrades','optionalfeature':'optionalfeatures',
                              'supernatural gifts':'supernatural-gifts'}.items():
            self.assertEqual(icons.resolve_card_icon_name({'_data_type':dtype}, 'test.json'), target)
        for name in ('Psion', 'Mystic', 'Sidekick'):
            self.assertEqual(icons.resolve_card_icon_name({'_data_type':'class','name':name}, 'class.json'),name.lower())
        self.assertEqual(icons.resolve_card_icon_name({'_data_type':'monster','meta_left':'Maneuver'}, 'test.json'), 'maneuvers')
        self.assertEqual(icons.resolve_card_icon_name({'_data_type':'class','name':'Wizard','meta_left':'Maneuver'}, 'test.json'), 'wizard')

    def test_non_type_artwork_is_unchanged(self):
        for path in (ROOT/'icons').glob('*.svg'):
            if path.stem.startswith(('card-back','parchment-background','watermark-emblem')) or path.stem in ('ornamental-divider','favicon'):
                old = subprocess.check_output(['git','show','HEAD:icons/'+path.name], cwd=ROOT).decode().replace('\r\n','\n')
                self.assertEqual(path.read_text(encoding='utf-8').replace('\r\n','\n'), old, path.name)


if __name__ == '__main__':
    unittest.main()
