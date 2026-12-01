"""The workbench's deck summary (categories with their sheets and groups) and the viewer's title index."""
import json
import tempfile
import unittest
from pathlib import Path

import deck_build
import deck_output
from card_engine import deck_group

PAGE = '<div class="page">'


def card(title, text=''):
    return (f'<div class="card-slot"><div class="card x" style="--primary: red;"><div class="header">'
            f'<div class="icon drawn"><svg class="icon-art"><text>art words</text></svg></div><div class="title-box">'
            f'<h1 class="title" style="display: flex;"><span>{title}</span><span style="flex-shrink: 0;"></span></h1>'
            f'</div></div><div class="content-wrapper"><p>{text}</p></div></div></div>')


def document(*sheets):
    body = '\n'.join(PAGE + ''.join(card(t) for t in sheet) + '</div>' for sheet in sheets)
    return f'<html><head></head><body>{body}<script>/* fit */</script></body></html>'


class DeckGroupTest(unittest.TestCase):
    def test_each_kind_is_grouped_by_what_matters_at_the_table(self):
        self.assertEqual(deck_group({'_data_type': 'item', 'rarity': 'very rare'}), 'Very Rare')
        self.assertEqual(deck_group({'_data_type': 'baseitem', 'rarity': 'none'}), 'Mundane')
        self.assertEqual(deck_group({'_data_type': 'magicvariant', 'rarity': 'unknown (magic)'}), 'Unknown (Magic)')
        self.assertEqual(deck_group({'_data_type': 'monster', 'type': {'type': 'fiend', 'tags': ['demon']}}), 'Fiend')
        self.assertEqual(deck_group({'_data_type': 'monster', 'type': 'beast'}), 'Beast')
        self.assertEqual(deck_group({'_data_type': 'monster', 'type': {'type': {'choose': ['beast', 'fey']}}}), 'Other')
        self.assertEqual(deck_group({'_data_type': 'spell', 'level': 0}), 'Cantrip')
        self.assertEqual(deck_group({'_data_type': 'spell', 'level': 3}), 'Level 3')
        self.assertEqual(deck_group({'_data_type': 'feat', 'meta_left': 'Origin Feat '}), 'Origin Feat')
        self.assertEqual(deck_group({'_data_type': 'deity'}), 'Deity')


class CategoriesTest(unittest.TestCase):
    def test_rarities_and_levels_keep_their_order_and_the_rest_go_by_count(self):
        self.assertEqual(deck_build.ordered_groups({'Rare': 4, 'Mundane': 9, 'Legendary': 1, 'Common': 2}),
                         [['Mundane', 9], ['Common', 2], ['Rare', 4], ['Legendary', 1]])
        self.assertEqual(deck_build.ordered_groups({'Level 10': 1, 'Level 2': 5, 'Cantrip': 3}),
                         [['Cantrip', 3], ['Level 2', 5], ['Level 10', 1]])
        self.assertEqual(deck_build.ordered_groups({'Ship': 2, 'Upgrade': 7, 'Object': 2}),
                         [['Upgrade', 7], ['Object', 2], ['Ship', 2]])

    def test_each_category_knows_its_own_sheets(self):
        outcomes = [({'card_count': 10, 'item_count': 8, 'group_counts': {'Rare': 6, 'Common': 4}}, document(['A'] * 9, ['B'])),
                    ({'card_count': 0}, None),
                    ({'card_count': 3, 'item_count': 3, 'group_counts': {'Cantrip': 3}}, document(['C', 'D', 'E']))]
        listed = deck_build.categories(outcomes, ['Items', 'Feats', 'Spells'])
        self.assertEqual(listed, [
            {'name': 'Items', 'cards': 10, 'entries': 8, 'first_sheet': 1, 'sheets': 2, 'groups': [['Common', 4], ['Rare', 6]]},
            {'name': 'Spells', 'cards': 3, 'entries': 3, 'first_sheet': 3, 'sheets': 1, 'groups': [['Cantrip', 3]]}])

    def test_slices_of_a_category_add_up_their_groups(self):
        result, _ = deck_build.join_slices([({'card_count': 1, 'item_count': 3, 'group_counts': {'Rare': 1}}, [card('A')]),
                                            ({'card_count': 2, 'item_count': 3, 'group_counts': {'Rare': 1, 'Common': 1}}, [card('B'), card('C')])])
        self.assertEqual(result['group_counts'], {'Rare': 2, 'Common': 1})


class DeckSearchTest(unittest.TestCase):
    def test_a_card_is_read_as_its_title_and_text_without_its_art(self):
        sheet = PAGE + card('Potion of <i>Healing</i>', 'You regain <b>2d4 + 2</b> Hit&nbsp;Points.') + card('Ring 1/2') + '</div>'
        self.assertEqual(deck_output.sheet_cards(sheet), [('Potion of Healing', 'Potion of Healing You regain 2d4 + 2 Hit Points.'),
                                                          ('Ring 1/2', 'Ring 1/2')])

    def test_cards_are_found_by_any_words_they_say_until_the_deck_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'Custom_Deck_Cards.html')
            manifest = deck_output.write_batches(path, text=document(
                [('Basilisk', 'Its gaze can <b>petrify</b> a creature.'), ('Ghoul', 'The target is Paralyzed.')],
                [('Mind Flayer', 'The target is Stunned until the end.'), ('Stun Baton', 'A rod.')]))
            self.assertTrue(manifest['search'])
            self.assertFalse(list(Path(folder).glob('*.json'))[1:], 'nothing but the manifest is written for search')
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'PETRIF'), [[0, 0]])
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'stun'), [[1, 0], [1, 1]])
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'stunned target'), [[1, 0]])
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'art words'), [])
            self.assertEqual(deck_output.search_deck(folder, 'Cards', '  '), [])
            import os, time
            deck_output.write_batches(path, text=document([('Cockatrice', 'Its bite can petrify.')]))
            manifest_path = Path(folder, 'Custom_Deck_Cards.manifest.json')
            os.utime(manifest_path, ns=(time.time_ns(), manifest_path.stat().st_mtime_ns + 10**9))
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'petrify'), [[0, 0]])
            self.assertEqual(deck_output.search_deck(folder, 'Cards', 'stun'), [])
            self.assertEqual(deck_output.search_deck(folder, 'Backs', 'petrify'), [])


if __name__ == '__main__':
    unittest.main()
