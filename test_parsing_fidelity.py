"""Every piece of source text reaches the card, and tags print what the rules print."""
import html
import re
import unittest

import card_engine as engine
from parser_monsters import enrich_monster
from parser_utils import clean_tags


def render(entries):
    flat = engine.join_run_in_headings(engine.flatten_entries(entries))
    return ''.join(engine.parse_entry_to_html(entry) for entry in flat)


def text(entries):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', render(entries))).split())


def challenge(monster, **more):
    result = enrich_monster(dict(monster, **more))
    return next(e['entry'] for e in result['entries'] if isinstance(e, dict) and e.get('name') == 'Challenge'), result


class TagTest(unittest.TestCase):
    def check(self, cases):
        for source, expected in cases.items():
            self.assertEqual(clean_tags(source), expected, source)

    def test_2024_stat_block_labels(self):
        self.check({
            '{@atkr m} {@hit 4}, reach 5 ft.': '<i>Melee Attack Roll:</i> +4, reach 5 ft.',
            '{@atkr r} {@hit 4}': '<i>Ranged Attack Roll:</i> +4',
            '{@atkr m,r} {@hit 13}': '<i>Melee or Ranged Attack Roll:</i> +13',
            '{@actSave dex} {@dc 21}, each creature': '<i>Dexterity Saving Throw:</i> DC 21, each creature',
            '{@actSaveFail} 59 damage. {@actSaveSuccess} Half damage.':
                '<i>Failure:</i>  59 damage. <i>Success:</i>  Half damage.',
            '{@actSaveFail 2} Dead.': '<i>Second Failure:</i> Dead.',
            '{@actSaveFailBy 5} Prone.': '<i>Failure by 5 or More:</i> Prone.',
            '{@actSaveSuccessOrFail} Ends.': '<i>Failure or Success:</i>  Ends.',
            '{@actTrigger} It is hit. {@actResponse} It moves.': '<i>Trigger:</i>  It is hit. <i>Response:</i>  It moves.',
            '{@hom}The target is pushed.': '<i>Hit or Miss:</i> The target is pushed.',
            'DC equals {@dcYourSpellSave}, each': 'DC equals your spell save DC, each',
            '{@hitYourSpellAttack Bonus equals your spell attack modifier}': 'Bonus equals your spell attack modifier',
        })

    def test_hit_and_miss_labels_are_followed_by_a_space(self):
        self.check({'{@atk mw} {@hit 5} to hit. {@h}12 ({@damage 2d8 + 3}) damage. {@m}Half.':
                    '<i>Melee Weapon Attack:</i> +5 to hit. <i>Hit:</i> 12 (2d8 + 3) damage. <i>Miss:</i> Half.'})

    def test_names_keep_their_own_capitals_and_small_words(self):
        self.check({
            "{@item smith's tools|phb}": "Smith's Tools",
            "{@item Smith's Tools|XPHB}": "Smith's Tools",
            '{@spell zone of truth}': 'Zone of Truth',
            "{@spell Tenser's floating disk}": "Tenser's Floating Disk",
            '{@spell protection from evil and good|PHB}': 'Protection from Evil and Good',
            '{@condition incapacitated|XPHB}': 'Incapacitated',
            '{@race half-elf}': 'Half-Elf',
        })

    def test_display_text_wins_over_the_name(self):
        self.check({
            '{@class druid||druids}': 'druids',
            '{@class fighter|phb|Battle Master|battle master}': 'Battle Master',
            '{@classFeature Replicate Magic Item|Artificer|EFA|2|EFA}': 'Replicate Magic Item',
            '{@subclassFeature Frenzy|Barbarian|XPHB|Berserker|XPHB|3}': 'Frenzy',
            '{@adventure appendix D|IDRotF|22}': 'appendix D',
            '{@adventure society member|OotA|1|Society of Brilliance}': 'society member',
            '{@dice 1d22|Card}': 'Card',
            '{@dice ceil(#$prompt_number:title=Enter a Radius$# / 5)|Radius ÷ 5}': 'Radius ÷ 5',
            '{@creature Witchlight Hand (Medium)|WBtW|Witchlight hand}': 'Witchlight hand',
        })

    def test_book_reference_prints_only_its_display_text(self):
        self.check({
            'the {@book Random Individual Treasure|XDMG|3|Random Individual Treasure} table':
                'the Random Individual Treasure table',
            'issue the {@book Trade|XDMG|7|Trade} order': 'issue the Trade order',
            "see the {@book Player's Handbook|PHB}": "see the Player's Handbook",
            '{@book chapter 2|DMG|2}': 'chapter 2',
        })

    def test_numbers_print_as_the_rules_print_them(self):
        self.check({
            '{@chance 50}': '50 percent',
            '{@skillCheck acrobatics 6}': '+6',
            '{@recharge}': '(Recharge 6)',
            '{@recharge 5}': '(Recharge 5-6)',
            '{@damage 2d6}': '2d6',
            '{@scaledamage 1d6|1-9|1d6}': '1d6',
        })


class EntryTest(unittest.TestCase):
    def test_list_sub_items_are_rendered(self):
        rendered = text([{'type': 'list', 'items': [
            {'type': 'itemSub', 'name': 'Forbiddance', 'entry': "The vampire can't enter a residence."},
            {'type': 'itemSpell', 'name': 'At will:', 'entry': '{@spell nondetection} (self only)'}]}])
        self.assertIn("Forbiddance: The vampire can't enter a residence.", rendered)
        self.assertIn('At will: Nondetection (self only)', rendered)

    def test_table_caption_is_printed(self):
        rendered = text([{'type': 'table', 'caption': 'Athlete Personality Traits', 'colLabels': ['d8', 'Trait'],
                          'rows': [['1', 'Bold']]}])
        self.assertTrue(rendered.startswith('Athlete Personality Traits d8 Trait 1 Bold'), rendered)

    def test_table_group_keeps_its_tables(self):
        rendered = text([{'type': 'tableGroup', 'name': 'Influence', 'tables': [
            {'type': 'table', 'caption': 'Friendly', 'colLabels': ['DC', 'Response'], 'rows': [['10', 'Helps']]},
            {'type': 'table', 'caption': 'Hostile', 'colLabels': ['DC', 'Response'], 'rows': [['20', 'Listens']]}]}])
        self.assertIn('Friendly DC Response 10 Helps', rendered)
        self.assertIn('Hostile DC Response 20 Listens', rendered)

    def test_quote_keeps_its_attribution(self):
        rendered = text([{'type': 'quote', 'entries': ['Stand tall.'], 'by': 'Tezzeryn', 'from': 'House Bhaerynden'}])
        self.assertEqual(rendered, 'Stand tall. — Tezzeryn, House Bhaerynden')

    def test_ability_formulas_are_spelled_out(self):
        rendered = text([{'type': 'abilityDc', 'name': 'Spell', 'attributes': ['int']},
                         {'type': 'abilityAttackMod', 'name': 'Spell', 'attributes': ['wis', 'cha']}])
        self.assertIn('Spell save DC: 8 + your Proficiency Bonus + your Intelligence modifier', rendered)
        self.assertIn('Spell attack modifier: your Proficiency Bonus + your Wisdom or Charisma modifier', rendered)

    def test_referenced_options_are_named(self):
        rendered = text(['Choose one of the following options.',
                         {'type': 'refOptionalfeature', 'optionalfeature': 'Archery'},
                         {'type': 'refOptionalfeature', 'optionalfeature': 'Close Quarters Shooter|UALightDarkUnderdark'},
                         {'type': 'refSubclassFeature', 'subclassFeature': 'Bear|Barbarian||Totem Warrior||3'},
                         {'type': 'refClassFeature', 'classFeature': 'Protector|Cleric|XPHB|1|XPHB'},
                         {'type': 'refFeat', 'feat': 'Blessed Warrior|XPHB'}])
        self.assertEqual(rendered, 'Choose one of the following options. • Archery • Close Quarters Shooter '
                                   '• Bear • Protector • Blessed Warrior')

    def test_embedded_stat_blocks_and_images_are_left_out_cleanly(self):
        rendered = text(['Before.', {'type': 'statblock', 'tag': 'item', 'name': 'Psychic Blade', 'source': 'XPHB'},
                         {'type': 'image', 'href': {'type': 'internal', 'path': 'x.webp'}}, 'After.'])
        self.assertEqual(rendered, 'Before. After.')

    def test_table_cells_with_objects(self):
        cells = {'+2': {'type': 'bonus', 'value': 2}, '+10 ft.': {'type': 'bonusSpeed', 'value': 10},
                 '—': {'type': 'bonusSpeed', 'value': 0}, 'equal your Wisdom score': {'special': 'equal your Wisdom score'},
                 '1d6': {'type': 'dice', 'toRoll': [{'number': 1, 'faces': 6}]},
                 '01-05 Nothing': {'type': 'cell', 'roll': {'min': 1, 'max': 5, 'pad': True}, 'entry': 'Nothing'},
                 '7': {'type': 'cell', 'roll': {'exact': 7}}}
        for expected, cell in cells.items():
            self.assertEqual(engine.get_cell_text(cell), expected)

    def test_no_markup_leaks_into_the_card(self):
        rendered = text(['{@note See {@book the guide|DMG|3|Traps}.} A {@color ♦|#ff0000} and {@b bold} {@i text}.',
                         {'type': 'unknownFutureType', 'weird': {'nested': True}}])
        self.assertNotRegex(rendered, r"[{}@|]|'nested'")


class MonsterChallengeTest(unittest.TestCase):
    def test_lair_xp_without_a_lair_cr_invents_no_rating(self):
        entry, result = challenge({'name': 'Aboleth', 'cr': {'cr': '10', 'xpLair': 7200}})
        self.assertEqual(entry, '10 (XP 5,900, or 7,200 in lair; PB +4)')
        self.assertEqual(result['rarity_badge'], 'CR 10')

    def test_stated_lair_cr_is_printed(self):
        self.assertEqual(challenge({'name': 'Beholder', 'cr': {'cr': '13', 'lair': '14'}})[0],
                         '13 or 14 in lair (XP 10,000, or 11,500 in lair; PB +5)')

    def test_plain_rating_is_unchanged(self):
        self.assertEqual(challenge({'name': 'Bugbear', 'cr': '1'})[0], '1 (XP 200; PB +2)')

    def test_summoned_creature_states_its_bonus_in_words(self):
        self.assertEqual(challenge({'name': 'Spirit', 'pbNote': 'equals your Proficiency Bonus', '_raw_cr': None})[0],
                         'None (XP 0; PB equals your Proficiency Bonus)')

    def test_missing_rating_prints_a_dash_not_python_none(self):
        entry, result = challenge({'name': 'Archduke', '_raw_cr': None})  # as the engine passes a missing rating
        self.assertEqual((entry, result['rarity_badge']), ('—', 'CR —'))


if __name__ == '__main__':
    unittest.main()
