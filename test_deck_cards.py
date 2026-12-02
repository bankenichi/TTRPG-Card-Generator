"""Every deck keeps its own cards, though other decks have cards of the same name."""
import json
import os
import tempfile
import unittest

import card_engine

DECKS = {'card': [
    {'name': 'Balance', 'source': 'XDMG', 'set': 'Deck of Many Things', 'entries': ['Your mind suffers a wrenching alteration.']},
    {'name': 'Balance', 'source': 'DMG', 'set': 'Deck of Many Things', 'entries': ['Your mind suffers a wrenching alteration (2014).']},
    {'name': 'Balance', 'source': 'BMT', 'set': 'Deck of Many More Things', 'entries': ['A set of scales holds day and night in balance.']},
    {'name': 'Balance', 'source': 'LLK', 'set': 'Deck of Several Things', 'entries': ['A starship\'s scales tip.']},
]}


class DeckCardsTest(unittest.TestCase):
    def test_each_deck_keeps_its_card_and_says_which_deck_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'decks.json')
            with open(path, 'w', encoding='utf-8') as target:
                json.dump(DECKS, target)
            items = card_engine.prepare_items({'datasets': [{'name': 'Decks', 'file': path, 'filters': {}}]})['items']
        cards = sorted((item['meta_left'], item['source']) for item in items if item['name'] == 'Balance')
        # One per deck; the 2014 and 2024 printings of one deck are one card, the 2024 one.
        self.assertEqual(cards, [('Deck of Many More Things', 'BMT'), ('Deck of Many Things', 'XDMG'), ('Deck of Several Things', 'LLK')])


    def test_a_card_that_references_another_entry_prints_its_text(self):
        with tempfile.TemporaryDirectory() as folder:
            files = {
                'decks.json': {'card': [
                    {'name': 'Blinded', 'source': 'ESK', 'set': 'Condition Cards', 'entries': [{'type': 'statblock', 'tag': 'condition', 'name': 'Blinded', 'source': 'XPHB'}]},
                    {'name': 'Brown Mold', 'source': 'ESK', 'set': 'Hazard Cards', 'entries': [{'type': 'statblock', 'tag': 'hazard', 'name': 'Brown Mold', 'source': 'DMG'}]},
                    {'name': 'Mussels', 'source': 'HFDoMM', 'set': 'Deck of Many Morsels', 'entries': [{'type': 'statblock', 'tag': 'recipe', 'name': 'Mussels', 'source': 'HFFotM'}]},
                    {'name': 'Dragon Slayer', 'source': 'DIP', 'set': 'Magic Item Cards', 'entries': [{'type': 'statblock', 'tag': 'item', 'name': 'Dragon Slayer Longsword', 'source': 'DMG'}]}]},
                'conditionsdiseases.json': {'condition': [{'name': 'Blinded', 'source': 'XPHB', 'entries': ["You can't see."]}]},
                'trapshazards.json': {'hazard': [{'name': 'Brown Mold', 'source': 'DMG', 'reprintedAs': ['Brown Mold|XDMG'], 'entries': ['Old mold.']},
                                                 {'name': 'Brown Mold', 'source': 'XDMG', 'entries': ['Frigid mold.']}]},
                'recipes.json': {'recipe': [{'name': 'Mussels', 'source': 'HFFotM', 'serves': {'exact': 4},
                                             'ingredients': [{'type': 'ingredient', 'entry': '{=amount1/v} slices bacon', 'amount1': 6}],
                                             'instructions': ['Roast them.']}]},
                'magicvariants.json': {'magicvariant': [{'name': 'Dragon Slayer', 'inherits': {'namePrefix': 'Dragon Slayer ', 'source': 'XDMG', 'dmg1': '3d6',
                                                                                            'entries': ['An extra {=dmg1} damage to a Dragon.']}}]},
            }
            for name, data in files.items():
                with open(os.path.join(folder, name), 'w', encoding='utf-8') as target:
                    json.dump(data, target)
            items = card_engine.prepare_items({'datasets': [{'name': 'Decks', 'file': os.path.join(folder, 'decks.json'), 'filters': {}}]})['items']
        said = {item['name']: json.dumps(item['entries']) for item in items}
        self.assertIn("You can't see.", said['Blinded'])
        self.assertIn('Frigid mold.', said['Brown Mold'])                 # the reprint the 2014 hazard points at
        self.assertIn('6 slices bacon', said['Mussels'])
        self.assertIn('Roast them.', said['Mussels'])
        self.assertIn('An extra 3d6 damage', said['Dragon Slayer'])       # a magic item built from a generic variant


if __name__ == '__main__':
    unittest.main()
