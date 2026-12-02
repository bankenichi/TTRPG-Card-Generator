"""Which printings of a name the deck prints (merge_rule): the leading one, and any unique version beside it."""
import json
import os
import tempfile
import unittest

import card_engine

BOOKS = {'book': [{'id': 'XPHB', 'group': 'core', 'published': '2024-09-17'},
                  {'id': 'PHB', 'group': 'core', 'published': '2014-08-19'},
                  {'id': 'MPMM', 'group': 'supplement', 'published': '2022-01-25'},
                  {'id': 'MM', 'group': 'core', 'published': '2014-09-30'},
                  {'id': 'BGG', 'group': 'supplement', 'published': '2023-08-15'},
                  {'id': 'WoW', 'group': 'setting', 'published': '2026-11-17'}]}
ADVENTURES = {'adventure': [{'id': 'HftT', 'group': 'supplement-alt', 'published': '2019-05-21'},
                            {'id': 'BGDIA', 'group': 'supplement', 'published': '2019-09-18'},
                            {'id': 'CoA', 'group': 'supplement-alt', 'published': '2023-10-30'}]}


def lineage(name, *spells):
    return {'type': 'entries', 'name': name, 'entries': [' and '.join('{@spell %s|XPHB}' % s for s in spells) + ' are yours.']}


RACES = {'race': [
    {'name': 'Elf', 'source': 'PHB', 'reprintedAs': ['Elf|XPHB'], 'entries': ['An old elf.']},
    {'name': 'Elf', 'source': 'XPHB', 'entries': [lineage('Elven Lineage', 'Detect Magic', 'Misty Step')],
     'additionalSpells': [{'known': {'1': ['detect magic|xphb', 'misty step|xphb']}}]},
    # The WoW Elf replaces the lineage with one that grants a spell no 2024 lineage does: a card of its own.
    {'name': 'Elf', 'source': 'WoW', '_copy': {'name': 'Elf', 'source': 'XPHB', '_mod': {'entries': {
        'mode': 'replaceArr', 'replace': 'Elven Lineage', 'items': lineage('Azeroth Elven Lineage', 'Detect Magic', 'Arcane Vigor')}}},
     'additionalSpells': [{'known': {'1': ['detect magic|xphb', 'arcane vigor|xphb']}}]},
    {'name': 'Gnome', 'source': 'XPHB', 'entries': [lineage('Gnomish Lineage', 'Minor Illusion', 'Mending', 'Prestidigitation')],
     'additionalSpells': [{'known': {'1': ['minor illusion|xphb']}}, {'known': {'1': ['mending|xphb', 'prestidigitation|xphb']}}]},
    # The WoW Gnome's lineage is one of the 2024 Gnome's choices: nothing of its own, it folds in.
    {'name': 'Gnome', 'source': 'WoW', '_copy': {'name': 'Gnome', 'source': 'XPHB', '_mod': {'entries': {
        'mode': 'replaceArr', 'replace': 'Gnomish Lineage', 'items': lineage('Gnomish Lineage', 'Mending', 'Prestidigitation')}}},
     'additionalSpells': [{'known': {'1': ['mending|xphb', 'prestidigitation|xphb']}}]},
    {'name': 'Goblin', 'source': 'MPMM', 'darkvision': 60, 'entries': ['Fury of the Small. Nimble Escape.']},
    # A setting's own species: it stands beside the general one (newer, but it never takes its place).
    {'name': 'Goblin', 'source': 'WoW', 'darkvision': 120, 'entries': ['Goblins of Kezan and the Bilgewater Cartel.']},
]}
MONSTERS = {'monster': [
    {'name': 'Altisaur', 'source': 'BGG', 'type': 'monstrosity', 'cr': '13', 'entries': ['A huge dinosaur.']},
    {'name': 'Altisaur', 'source': 'PSX', 'type': 'beast', 'cr': '11', 'entries': ['An old PDF dinosaur.']},     # a PDF: yields
    {'name': 'Demogorgon', 'source': 'MPMM', 'type': 'fiend', 'cr': '26', 'entries': ['The Prince of Demons.']},
    {'name': 'Demogorgon', 'source': 'HftT', 'type': 'monstrosity', 'cr': '4', 'entries': ['A creature of the Upside Down.']},
    {'name': 'Bel', 'source': 'BGDIA', 'type': 'fiend', 'cr': '25', 'entries': ['Bel, the pit fiend warlord of Avernus.']},
    {'name': 'Bel', 'source': 'CoA', 'type': 'fiend', 'cr': '25', 'entries': ['Bel, the pit fiend warlord of Avernus, refit.']},
]}


class MergeRuleTest(unittest.TestCase):
    def load(self, data, file, books=True):
        with tempfile.TemporaryDirectory() as folder:
            if books:
                for name, content in (('books.json', BOOKS), ('adventures.json', ADVENTURES)):
                    with open(os.path.join(folder, name), 'w', encoding='utf-8') as target:
                        json.dump(content, target)
            path = os.path.join(folder, file)
            with open(path, 'w', encoding='utf-8') as target:
                json.dump(data, target)
            _, entries = card_engine.load_dataset_entries({'name': 'x', 'file': path}, card_engine.DatasetState())
        return sorted((entry['name'], entry['source'].upper(), entry.get('_variant')) for entry in entries)

    def test_a_unique_setting_version_stands_beside_the_one_it_varies_and_a_choice_of_it_folds_in(self):
        self.assertEqual(self.load(RACES, 'races.json'), [
            ('Elf', 'WOW', 'WOW'), ('Elf', 'XPHB', None),            # Arcane Vigor: no 2024 lineage grants it
            ('Gnome', 'XPHB', None),                                   # the WoW Gnome is the 2024 Rock Gnome
            ('Goblin', 'MPMM', None), ('Goblin', 'WOW', 'WOW')])      # the general Goblin leads

    def test_a_refit_supersedes_a_pdf_yields_and_another_creature_keeps_its_card(self):
        self.assertEqual(self.load(MONSTERS, 'bestiary-x.json'), [
            ('Altisaur', 'BGG', None),                                 # the Plane Shift PDF yields
            ('Bel', 'COA', None),                                      # the newer printing is a refit
            ('Demogorgon', 'HFTT', 'HFTT'), ('Demogorgon', 'MPMM', None)])   # another creature type

    def test_without_a_book_index_the_best_source_is_printed_as_before(self):
        names = [name for name, _, _ in self.load(MONSTERS, 'bestiary-x.json', books=False)]
        self.assertEqual(names, ['Altisaur', 'Bel', 'Demogorgon'])


if __name__ == '__main__':
    unittest.main()
