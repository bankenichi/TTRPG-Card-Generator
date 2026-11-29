"""The workbench offers only categories and filter values the installed data has."""
import json
import tempfile
import unittest
from pathlib import Path

from catalog_options import fit_catalog
from verified_srd import install_bundled_srd

APP = Path(__file__).resolve().parent
SRD_CLASSES = ['Barbarian', 'Bard', 'Cleric', 'Druid', 'Fighter', 'Monk', 'Paladin', 'Ranger', 'Rogue', 'Sorcerer',
               'Warlock', 'Wizard']


def srd_catalog(root):
    """datasets.json pointed at an installed SRD, as the controller hands it over without playtest data."""
    catalog = json.loads((APP / 'datasets.json').read_text(encoding='utf-8'))
    for entry in catalog.values():
        entry.pop('playtestFile', None)
        entry.pop('combinedFile', None)
        entry.get('filters', {}).pop('playtest', None)
        files = entry['file'] if isinstance(entry['file'], list) else [entry['file']]
        # generators/<library>/data/x.json -> <root>/data/x.json
        entry['file'] = [str(root / path.split('/', 2)[2]) for path in files]
    return catalog


class SrdCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name, 'srd')
        install_bundled_srd(str(root))
        cls.catalog = fit_catalog(srd_catalog(root), str(Path(cls.folder.name, 'options.json')))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_class_filters_list_the_srd_classes_only(self):
        self.assertEqual(sorted(self.catalog['Classes']['filters']['name']), SRD_CLASSES)
        spell_classes = self.catalog['Spells']['filters']['classes']
        self.assertNotIn('Artificer', spell_classes)
        self.assertTrue(set(spell_classes) <= set(SRD_CLASSES), spell_classes)

    def test_categories_without_entries_are_not_offered(self):
        # The SRD's deities, psionics, vehicles and bastions files are empty.
        for name in ('Deities', 'Psionics', 'Vehicles', 'Bastions'):
            self.assertNotIn(name, self.catalog)
        self.assertIn('Spells', self.catalog)

    def test_feature_types_come_from_the_data(self):
        # Eldritch Invocations and Maneuvers only: no Artificer Infusions.
        self.assertEqual(self.catalog['Optional Features']['filters']['featureType'], ['EI', 'MM'])

    def test_no_option_names_artificer(self):
        self.assertNotIn('artificer', json.dumps(self.catalog).lower())

    def test_listed_order_is_kept_for_values_the_data_has(self):
        levels = self.catalog['Spells']['filters']['level']
        self.assertEqual(levels, sorted(levels, key=int))


if __name__ == '__main__':
    unittest.main()
