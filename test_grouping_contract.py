"""Regression contract for the approved grouping and splitting behavior."""
import ast
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import card_engine as engine


class GroupingContractTest(unittest.TestCase):
    def generate(self, entries, root='item'):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp,'fixture.json');output=Path(temp,'cards.html')
            source.write_text(json.dumps(entries if root is None else {root:entries}),encoding='utf-8')
            result=engine.generate_html({'datasets':[{'file':str(source),'filters':{}}]},str(output))
            return result,output.read_text(encoding='utf-8')

    def test_existing_bonus_family_still_combines_rarities_and_prices(self):
        items=[{'name':f'+{bonus} Test Focus','source':'TCE','rarity':rarity,'value':value,
                'entries':[f'Gain a +{bonus} bonus to spell attacks.','Regain one spell slot.']}
               for bonus,rarity,value in [(1,'uncommon',10000),(2,'rare',40000),(3,'very rare',400000)]]
        result,html=self.generate(items)
        self.assertEqual(result['item_count'],1);self.assertEqual(result['card_count'],1)
        self.assertIn('Test Focus, +1, +2, or +3',html)
        self.assertIn('Gain a +1, +2, or +3 bonus',html)

    def test_rarity_price_table_display_does_not_split_existing_family(self):
        items=[{'name':f'+{n} Test Ammunition','entries':[f'Gain a +{n} bonus.','Same rule {@note ({@table Magic Item Values by Rarity|XDMG|'+str(n*100)+' GP})}.']} for n in (1,2,3)]
        result,html=self.generate(items)
        self.assertEqual(result['item_count'],1)
        self.assertIn('Test Ammunition, +1, +2, or +3',html)

    def test_different_rules_are_not_replaced_by_another_bonus_variant(self):
        result,html=self.generate([
            {'name':'Test Blade +1','entries':['Gain a +1 bonus.','May fly.']},
            {'name':'Test Blade +2','entries':['Gain a +2 bonus.','May breathe water.']}])
        self.assertEqual(result['item_count'],2)
        self.assertIn('May fly.',html);self.assertIn('May breathe water.',html)

    def test_actual_currency_costs_in_rules_remain_distinct(self):
        result,html=self.generate([
            {'name':'Test Focus +1','entries':['Gain a +1 bonus. Spend 100 GP to cast a spell.']},
            {'name':'Test Focus +2','entries':['Gain a +2 bonus. Spend 200 GP to cast a spell.']}])
        self.assertEqual(result['item_count'],2)
        self.assertIn('100 GP',html);self.assertIn('200 GP',html)

    def test_currency_costs_in_unrelated_table_links_remain_distinct(self):
        result,html=self.generate([
            {'name':'Test Focus +1','entries':['Gain a +1 bonus.','Spend {@table Casting Costs|TST|100 GP} to cast a spell.']},
            {'name':'Test Focus +2','entries':['Gain a +2 bonus.','Spend {@table Casting Costs|TST|200 GP} to cast a spell.']}])
        self.assertEqual(result['item_count'],2)
        self.assertIn('100 GP',html);self.assertIn('200 GP',html)

    def test_non_item_names_do_not_enter_item_family_grouping(self):
        result,html=self.generate([{'name':name,'entries':['Separate spell rules.']} for name in ('Shield','Fire Shield')],root='spell')
        self.assertEqual(result['item_count'],2);self.assertIn('Fire Shield',html)

    def test_status_names_do_not_enter_item_family_grouping(self):
        result,html=self.generate([{'name':name,'entries':['Separate status rules.']} for name in ('Shield','Fire Shield')],root='status')
        self.assertEqual(result['item_count'],2);self.assertIn('Fire Shield',html)

    def test_non_item_base_cannot_swallow_an_item_element_variant(self):
        result,html=self.generate({'spell':[{'name':'Shield','entries':['Spell rules.']}],
                                   'item':[{'name':'Fire Shield','entries':['Item rules.']}]},root=None)
        self.assertEqual(result['item_count'],2)
        self.assertIn('Spell rules.',html);self.assertIn('Item rules.',html)

    def test_existing_level_family_still_combines(self):
        result,html=self.generate([{'name':f'Test Scroll (Level {n})','entries':['Use the spell.']} for n in (1,2,3)])
        self.assertEqual(result['item_count'],1);self.assertEqual(result['card_count'],1)
        self.assertIn('Level 1',html);self.assertIn('Level 3',html)

    def test_element_family_keeps_every_variant_text_and_joins_converging_tables(self):
        # The SRD's Rings of Elemental Command: shared rules, a named focus per element, a spell table per element.
        def ring(element, focus, spells):
            return {'name': f'Test Ring ({element})', 'entries': ['Shared rule.', {'type': 'entries', 'name': element, 'entries': [focus]},
                    {'type': 'table', 'colLabels': ['Plane', 'Spells'], 'rows': [[element, spells]]}]}
        result, html = self.generate([ring('Air', 'You can fly.', 'Wind Wall'), ring('Earth', 'You can burrow.', 'Stoneskin'),
                                      ring('Fire', 'You resist fire.', 'Fireball'), ring('Water', 'You can swim.', 'Ice Storm')])
        self.assertEqual(result['item_count'], 1)
        self.assertIn('Test Ring (Air, Earth, Fire, or Water)', html)
        self.assertEqual(html.count('Shared rule.'), 1)
        for text in ('You can fly.', 'You can burrow.', 'You resist fire.', 'You can swim.', 'Wind Wall', 'Stoneskin', 'Fireball', 'Ice Storm'):
            self.assertIn(text, html)
        self.assertEqual(html.count('<table'), 1)                    # converging tables: one table, every row

    def test_diverging_tables_and_text_are_all_kept_under_each_variant(self):
        result, html = self.generate([
            {'name': 'Test Scroll (Level 1)', 'entries': ['Read it.', 'Save DC 13.', {'type': 'table', 'colLabels': ['A'], 'rows': [['one']]}]},
            {'name': 'Test Scroll (Level 2)', 'entries': ['Read it.', 'Save DC 15.', {'type': 'table', 'colLabels': ['B'], 'rows': [['two']]}]}])
        self.assertEqual(result['item_count'], 1)
        self.assertEqual(html.count('Read it.'), 1)
        for text in ('Save DC 13.', 'Save DC 15.', 'one', 'two'):
            self.assertIn(text, html)
        self.assertEqual(html.count('<table'), 2)                    # diverging tables: each kept

    def test_variants_laid_out_differently_are_separate_cards_and_a_lone_variant_keeps_its_name(self):
        result, html = self.generate([
            {'name': 'Test Scroll (Cantrip)', 'entries': ['Read it.']},
            {'name': 'Test Scroll (Level 1)', 'entries': ['Read it.', {'type': 'entries', 'name': 'Copying', 'entries': ['Copy it.']}]},
            {'name': 'Test Scroll (Level 2)', 'entries': ['Read it.', {'type': 'entries', 'name': 'Copying', 'entries': ['Copy it.']}]},
            {'name': 'Fire Test Wand', 'entries': ['Burns.']}])
        self.assertEqual(result['item_count'], 3)
        self.assertIn('Test Scroll (Cantrip)', html); self.assertIn('Test Scroll (Level 1 or Level 2)', html)
        self.assertIn('Fire Test Wand', html); self.assertNotIn('Fire or Fire', html)

    def test_a_family_card_gains_what_its_variants_say_differently(self):
        result, html = self.generate([
            {'name': 'Test Orb', 'entries': ['An orb explodes.']},
            {'name': 'Test Orb of Fire', 'entries': ['An orb explodes.', {'type': 'entries', 'name': 'Fire Orb', 'entries': ['It burns.']}]},
            {'name': 'Test Orb of Cold', 'entries': ['An orb explodes.', {'type': 'entries', 'name': 'Cold Orb', 'entries': ['It freezes.']}]}])
        self.assertEqual(result['item_count'], 1)
        self.assertEqual(html.count('An orb explodes.'), 1)
        self.assertIn('It burns.', html); self.assertIn('It freezes.', html)

    def test_an_item_only_named_like_a_variant_keeps_its_own_card(self):
        # Javelin of Lightning beside the plain Javelin: same pattern of name, no text in common. It used to be
        # dropped behind the base item's card; now nothing is lost.
        result,html=self.generate([{'name':name,'entries':[text]} for name,text in [('Test Shield','Base rules.'),('Fire Test Shield','Element rules.')]])
        self.assertEqual(result['item_count'],2);self.assertIn('Base rules.',html);self.assertIn('Element rules.',html)

    def test_a_family_card_takes_only_variants_that_share_its_text(self):
        result,html=self.generate({'itemGroup':[{'name':'Test Belt','items':['Fire Test Belt','Cold Test Belt'],'entries':['Belt rules.']}],
                                   'item':[{'name':'Fire Test Belt','entries':['Belt rules.','Fire strength.']},
                                           {'name':'Cold Test Belt','entries':['Cold strength.']}]},root=None)
        # Fire repeats the family's rule: its card gains Fire's own text. Cold shares nothing: its own card.
        self.assertEqual(result['item_count'],2)
        self.assertEqual(html.count('Belt rules.'),1)
        for text in ('Fire strength.','Cold strength.'):self.assertIn(text,html)

    def test_enspelled_exception_remains_unchanged(self):
        result,_=self.generate([{'name':f'Enspelled Test Armor +{n}','entries':[f'Spell level {n}.']} for n in (1,2,3)])
        self.assertEqual(result['item_count'],3)

    # Renderer tripwires. On 2026-11-29 the user approved replacing the old
    # line-count splitter with the layout planner (card_layout.py), a 7px
    # readable minimum and the parsing fixes listed in
    # docs/reviews/2026-11-29-renderer-fixes.md. These hashes freeze that
    # approved state: change them only together with a reviewed, measured
    # change to the renderer. The engine hash was last changed for the
    # desktop/Android pixel parity work (docs/reviews/2026-11-29-pdf-export.md):
    # quarter-pixel font sizes, per-size font families, table columns set by
    # the fit script and "\n" line ends. Card markup did not change. Changed again on 2026-11-30 to draw\n    # the bundled icons, dividers and watermarks as inline SVG instead of CSS masks (approved by the user:\n    # a third of print time, and it removes the hairline edges masks left in the PDF).
    # Changed again on 2026-11-30 for card backs built from layers (asked for by the user): a back is a
    # card whose background and emblem are chosen or uploaded separately (generate_backs_html, back_layers).
    # Front card markup did not change.
    # Changed on 2026-12-06 (asked for and approved by the user, output/margins): more room for text on every card. The
    # background's frame is grown to 2px inside the trim, the text padding is 8px (portrait) and 4 x 10px (landscape), the
    # landscape columns are 12.5px apart, the header and footer keep inside the corner brackets, the divider sits 1px under
    # the title beside the icon, the footer's lines are closer, a die column fits its numbers, a card's first heading
    # starts at the top and table cells have 2px over and 1px under their text at 1.1 line spacing. The planner measures
    # all of it, and a layout only too short for a table is tried with the table tightened or divided when that saves a
    # card (Replicate Magic Item). Full library: 15,632 cards before, 14,744 after, no item with more cards.
    def test_layout_planner_is_frozen(self):
        text=Path(engine.__file__).with_name('card_layout.py').read_text(encoding='utf-8')
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),'664f5b4ef4ff60ea8684cce8f229d3bfcd4271cb271b58c825a450bb73e01bcb')

    def test_engine_is_frozen_outside_item_grouping(self):
        # Changed on 2026-12-01 (asked for by the user): a card repeating another's title is dropped only when it
        # also says the same, so two different records sharing a name (Gnome (Deep)) both keep their cards.
        # Then (asked for by the user): a card of several rarities is split diagonally between their colours
        # (the deck's script stacks a copy per rarity, each masked to its band; pdf_draw.js draws the same), and a family card that is an item group
        # takes its items only when every item it lists is one of its variants.
        # Changed on 2026-12-01 (asked for by the user): the card loop reports how many items it has planned
        # (PROGRESS, every 20 items) for the workbench's generation countdown. Reporting only: the SRD proof
        # printed every page as before (214/214 identical to desktop).
        # Changed on 2026-12-01 (asked for by the user): the card loop also counts each card under a coarse group
        # (deck_group: rarity, creature type, spell level, type line) for the workbench's deck summary. Counting only.
        # Changed on 2026-12-01 (asked for by the user): a category's items are prepared once (prepare_items) and a
        # slice made from its share (slice_items), so Android's slices stop each reading the whole category; each entry
        # is rendered once for both text checks, and split items copy no entries that are replaced anyway. Every
        # full-library category is byte for byte as before, whole and sliced (output/slice-reads/exact.py).
        # Changed on 2026-12-01 (asked for by the user) for the World of Warcraft classes (5etools v2.41): a class's or
        # subclass's features are looked up by the class (and subclass) their reference names, not only its own (the
        # Demon Hunter is built on the 2024 Ranger); a subclass is known by its class too and a class never collides with
        # a subclass (entry_key: the Demon Hunter's subclass is named Demon Hunter); a reskin (reskinOf) is a class of
        # its own; _copy takes an entry of the copy's own kind (the Ranger's Beast Master subclass, not the feature of
        # that name). On the full library every other card is byte for byte as before; the changes are the WoW cards,
        # 35 copied monsters that printed nearly empty and now print in full, and Knowledge Domain (PSA) gaining the
        # features it borrows (output/wow-classes/titles.py).
        # Changed on 2026-12-01 (asked for by the user): a deck's card belongs to its deck (entry_key), since several decks
        # share card names (Balance, Comet, Donjon); every other category of the full library is byte for byte as before.
        # Changed on 2026-12-01 (asked for by the user): which printings of a name are printed is merge_rule.py's to decide
        # (the leading one, and any unique by mechanics or lore beside it); a subclass's copy finds its original by its
        # class's source too (Echo Knight); nameless subraces print no card. Compared card by card on the full library
        # (output/merge-rule): every change is one of these.
        # Changed on 2026-12-01 (asked for by the user): a deck card that only references another entry prints that entry's
        # text (parser_decks.resolve_references); generate_html forgets the files it read for that once a category is made.
        # Changed on 2026-12-01 (asked for by the user): the deck script marks <html data-fitted> when its cards are fitted, for
        # the deck viewer to show a sheet only then. An attribute only: no pixel changes (SRD proof).
        # Changed on 2026-12-06 for more room for text on every card (see test_layout_planner_is_frozen): the stylesheet,
        # the fit script's header and divider, the divider inside the header, the footer rows and column_styles.
        # Then (2026-12-06, asked for by the user) column_styles no longer pins a col-2 column to a sixth of the table: a long
        # header such as "1d100 (13-Card Deck)" wrapped onto three lines. Full library 14,760 -> 14,742 cards, none more.
        text=Path(engine.__file__).read_text(encoding='utf-8')
        start=text.index('    # Only entities routed to the items parser')
        end=text.index('    seen_titles, final_list = set(), []',start)
        self.assertEqual(hashlib.sha256((text[:start]+text[end:]).encode()).hexdigest(),'14864342cfffb1bc7857814d32ba136ca289d00a7e0fcfeeb1eac85529bb8083')

    def test_card_assembly_is_frozen(self):
        # Changed on 2026-12-01 (asked for by the user): the card loop reports how many items it has planned
        # (PROGRESS, every 20 items) for the workbench's generation countdown. Reporting only: the SRD proof
        # printed every page as before (214/214 identical to desktop).
        # Changed on 2026-12-01 (asked for by the user): the card loop also counts each card under a coarse group
        # (deck_group: rarity, creature type, spell level, type line) for the workbench's deck summary. Counting only.
        text=Path(engine.__file__).read_text(encoding='utf-8')
        start=text.index('    final_condensed_items = []\n')
        end=text.index('    html_content = [',start)
        self.assertEqual(hashlib.sha256(text[start:end].encode()).hexdigest(),'b3f380ad8fc9da208bff06b3030ddad44ff0c87065729abc3ff9e70de57c282d')

    def test_no_item_is_laid_out_by_name(self):
        # The planner made the one hand-placed card (an AU item's columns) unnecessary.
        for name in ('card_engine.py','card_layout.py'):
            text=Path(engine.__file__).with_name(name).read_text(encoding='utf-8')
            self.assertNotIn('Nightingale',text)
            self.assertNotRegex(text,r"item\.get\('name'\)\s*==")

    def test_tag_cleaning_is_frozen(self):
        text=Path(engine.__file__).with_name('parser_utils.py').read_text(encoding='utf-8')
        lines=text.splitlines(keepends=True)
        # clean_tags is a cached front for _clean_tags, which holds the tag rules: both are pinned.
        nodes=[n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name in ('clean_tags','_clean_tags')]
        self.assertEqual(len(nodes),2)
        source=''.join(''.join(lines[node.lineno-1:node.end_lineno]) for node in nodes)
        self.assertEqual(hashlib.sha256(source.encode()).hexdigest(),'4c580ec0b347996fc12e0e38b1f82cc6aed080ae3d5b2f1b992e74c69791966f')

    def test_different_attunement_is_not_discarded(self):
        result,html=self.generate([
            {'name':'Test Focus +1','entries':['Gain a +1 bonus.'],'reqAttune':'by a wizard'},
            {'name':'Test Focus +2','entries':['Gain a +2 bonus.'],'reqAttune':'by a cleric'}])
        self.assertEqual(result['item_count'],2)
        self.assertIn('by a wizard',html);self.assertIn('by a cleric',html)


if __name__=='__main__':unittest.main()
