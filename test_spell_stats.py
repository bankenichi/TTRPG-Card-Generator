"""A spell card's Casting Time and Duration lines (parser_spells): every casting time and duration, as printed."""
import unittest

from parser_spells import enrich_spell


def stats(**spell):
    entries = enrich_spell(dict({'name': 'Test', 'school': 'V', 'level': 1}, **spell))['entries']
    return {entry['name']: entry['entry'] for entry in entries if isinstance(entry, dict) and entry.get('type') == 'item'}


class SpellStatsTest(unittest.TestCase):
    def test_every_casting_time_with_its_note_or_condition(self):
        self.assertEqual(stats(time=[{'number': 1, 'unit': 'action', 'note': 'Overgrowth'},
                                     {'number': 8, 'unit': 'hour', 'note': 'Enrichment'}])['Casting Time'],
                         '1 action (Overgrowth) or 8 hours (Enrichment)')
        self.assertEqual(stats(time=[{'number': 1, 'unit': 'bonus', 'condition': 'which you take when you hit'}])['Casting Time'],
                         '1 bonus action (which you take when you hit)')
        self.assertEqual(stats(time=[{'number': 10, 'unit': 'minute'}])['Casting Time'], '10 minutes')
        self.assertEqual(stats(time=[{'number': 1, 'unit': 'reaction'}])['Casting Time'], '1 reaction')

    def test_every_duration_and_up_to(self):
        self.assertEqual(stats(duration=[{'type': 'instant'}, {'type': 'timed', 'duration': {'type': 'hour', 'amount': 1}}])['Duration'],
                         'Instantaneous or 1 hour')
        self.assertEqual(stats(duration=[{'type': 'timed', 'duration': {'type': 'hour', 'amount': 8, 'upTo': True}}])['Duration'],
                         'Up to 8 hours')
        self.assertEqual(stats(duration=[{'type': 'timed', 'concentration': True,
                                          'duration': {'type': 'minute', 'amount': 1, 'upTo': True}}])['Duration'],
                         'Concentration, up to 1 minute')
        self.assertEqual(stats(duration=[{'type': 'timed', 'duration': {'type': 'minute', 'amount': 10}},
                                         {'type': 'permanent', 'ends': ['dispel', 'trigger']}])['Duration'],
                         '10 minutes or until dispelled or triggered')
        self.assertEqual(stats(duration=[{'type': 'special'}])['Duration'], 'Special')


if __name__ == '__main__':
    unittest.main()
