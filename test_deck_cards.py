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


if __name__ == '__main__':
    unittest.main()
