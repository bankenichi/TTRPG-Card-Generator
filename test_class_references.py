"""Classes built from other classes (as World of Warcraft's are, on the 2024 ones) keep every feature and subclass."""
import json
import os
import tempfile
import unittest

import card_engine


def text(words):
    return {'entries': [words]}


RANGER = {
    'class': [{'name': 'Ranger', 'source': 'XPHB', 'hd': {'number': 1, 'faces': 10},
               'classFeatures': ['Favored Enemy|Ranger|XPHB|1',
                                 {'classFeature': 'Ranger Subclass|Ranger|XPHB|3', 'gainSubclassFeature': True}]}],
    'classFeature': [dict(name='Favored Enemy', source='XPHB', className='Ranger', classSource='XPHB', level=1, **text('Hunter\'s Mark, always prepared.')),
                     dict(name='Ranger Subclass', source='XPHB', className='Ranger', classSource='XPHB', level=3, **text('Choose a subclass.'))],
    'subclass': [{'name': 'Hunter', 'shortName': 'Hunter', 'source': 'XPHB', 'className': 'Ranger', 'classSource': 'XPHB',
                  'subclassFeatures': ['Hunter|Ranger|XPHB|Hunter|XPHB|3']}],
    # The subclass and its first feature share a name, as in the 2024 Ranger.
    'subclassFeature': [dict(name='Hunter', source='XPHB', className='Ranger', classSource='XPHB', subclassShortName='Hunter',
                             subclassSource='XPHB', level=3, **text('Hunter\'s Prey: Colossus Slayer or Horde Breaker.'))],
}
WOW = {
    # Its own features and the Ranger's; its one subclass is named as it is.
    'class': [{'name': 'Demon Hunter', 'source': 'WoW', 'hd': {'number': 1, 'faces': 10},
               'classFeatures': ['Spectral Sight|Demon Hunter|WoW|1', 'Favored Enemy|Ranger|XPHB|1']},
              # A reskin: the Ranger under another name, with the Ranger's subclasses as its own.
              {'name': 'Hunter', 'source': 'WoW', '_copy': {'name': 'Ranger', 'source': 'XPHB'}}],
    'classFeature': [dict(name='Spectral Sight', source='WoW', className='Demon Hunter', classSource='WoW', level=1, **text('See demons through walls.'))],
    'subclass': [{'name': 'Demon Hunter', 'shortName': 'Demon Hunter', 'source': 'WoW', 'className': 'Demon Hunter', 'classSource': 'WoW',
                  'subclassFeatures': ['Metamorphosis|Demon Hunter|WoW|Demon Hunter|WoW|3']},
                 {'name': 'Hunter', 'shortName': 'Hunter', 'source': 'WoW', 'className': 'Hunter', 'classSource': 'WoW',
                  '_copy': {'name': 'Hunter', 'source': 'XPHB', 'shortName': 'Hunter', 'className': 'Ranger', 'classSource': 'XPHB'}}],
    'subclassFeature': [dict(name='Metamorphosis', source='WoW', className='Demon Hunter', classSource='WoW', subclassShortName='Demon Hunter',
                             subclassSource='WoW', level=3, **text('Become a demon for a minute.'))],
}


class ClassReferencesTest(unittest.TestCase):
    def prepare(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, data in (('class-ranger.json', RANGER), ('class-wow.json', WOW), ('index.json', {'ranger': 'class-ranger.json', 'wow': 'class-wow.json'})):
                with open(os.path.join(folder, name), 'w', encoding='utf-8') as target:
                    json.dump(data, target)
            part = {'datasets': [{'name': 'Classes', 'file': [os.path.join(folder, 'index.json')], 'filters': {}}]}
            return card_engine.prepare_items(part)['items']

    def features(self, items, kind, name, class_name=None):
        found = [item for item in items if item.get('_data_type') == kind and item.get('name') == name
                 and (class_name is None or item.get('className') == class_name)]
        self.assertTrue(found, f'no {kind} card for {name} ({class_name})')
        return {entry.get('name') for item in found for entry in item.get('entries', []) if isinstance(entry, dict)}

    def test_a_class_keeps_the_features_it_takes_from_another(self):
        items = self.prepare()
        self.assertLessEqual({'Spectral Sight (Level 1)', 'Favored Enemy (Level 1)'}, self.features(items, 'class', 'Demon Hunter'))

    def test_a_subclass_named_as_its_class_has_its_own_card(self):
        items = self.prepare()
        self.assertIn('Metamorphosis (Level 3)', self.features(items, 'subclass', 'Demon Hunter', 'Demon Hunter'))

    def test_a_copied_class_and_its_copied_subclasses_keep_their_features(self):
        items = self.prepare()
        self.assertIn('Favored Enemy (Level 1)', self.features(items, 'class', 'Hunter'))
        # The copy is of the subclass, not of its feature of the same name; the Ranger keeps its own card beside it.
        self.assertIn('Hunter (Level 3)', self.features(items, 'subclass', 'Hunter', 'Hunter'))
        self.assertIn('Hunter (Level 3)', self.features(items, 'subclass', 'Hunter', 'Ranger'))


if __name__ == '__main__':
    unittest.main()
