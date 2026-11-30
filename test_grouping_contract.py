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

    def test_existing_element_family_still_uses_its_base_item(self):
        result,html=self.generate([{'name':name,'entries':[text]} for name,text in [('Test Shield','Base rules.'),('Fire Test Shield','Element rules.')]])
        self.assertEqual(result['item_count'],1);self.assertIn('Base rules.',html)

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
    def test_layout_planner_is_frozen(self):
        text=Path(engine.__file__).with_name('card_layout.py').read_text(encoding='utf-8')
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),'883b95592ae5c37bc66a6dc33f98185e299fa9efa90ad103c5500237772f79ef')

    def test_engine_is_frozen_outside_item_grouping(self):
        text=Path(engine.__file__).read_text(encoding='utf-8')
        start=text.index('    # Only entities routed to the items parser')
        end=text.index('    seen_titles, final_list = set(), []',start)
        self.assertEqual(hashlib.sha256((text[:start]+text[end:]).encode()).hexdigest(),'90c51251b67a0b2632df77ad056bd3b336c102b11e9679b0892cab9c9f33e4bd')

    def test_card_assembly_is_frozen(self):
        text=Path(engine.__file__).read_text(encoding='utf-8')
        start=text.index('    final_condensed_items = []\n')
        end=text.index('    html_content = [',start)
        self.assertEqual(hashlib.sha256(text[start:end].encode()).hexdigest(),'48dc2147bd26f228fd0c959d2d6b62f3d2d73c7acbe38793452022a5ca91f663')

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
