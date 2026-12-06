"""The layout planner: readable sizes, whole tables, even cards, no lost text."""
import html
import json
from pathlib import Path
import re
import tempfile
import unittest

import card_engine as engine
import card_layout as layout

ROOT = Path(__file__).resolve().parent
SENTENCE = 'The creature makes one attack against each target it can see within reach and then moves away. '


def generate(entries, root='item', name='Test Item', **fields):
    with tempfile.TemporaryDirectory() as folder:
        source, output = Path(folder, 'fixture.json'), Path(folder, 'cards.html')
        source.write_text(json.dumps({root: [dict({'name': name, 'source': 'TST', 'entries': entries}, **fields)]}),
                          encoding='utf-8')
        result = engine.generate_html({'datasets': [{'file': str(source), 'filters': {}}]}, str(output))
        return result, output.read_text(encoding='utf-8')


def cards(document):
    return document.split('<div class="card-slot">')[1:]


def visible(markup, drop_headers=False):
    """Visible text of card markup; optionally without table header rows."""
    if drop_headers:
        markup = re.sub(r'<thead>.*?</thead>', '', markup, flags=re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', markup)).split())


def body(card):
    return card[card.index('<div class="content-wrapper">'):card.index('<div class="card-footer">')]


def plan(entries, **item):
    flat = engine.join_run_in_headings(engine.flatten_entries(entries))
    return layout.plan_item(dict({'name': 'Test Item', 'source': 'TST'}, **item), flat, [])


class TextMeasurementTest(unittest.TestCase):
    TEXT = ('The dragon makes three Rend attacks. It can replace one attack with a use of Spellcasting to cast '
            'Scorching Ray, 1/day each: Fireball')

    def setUp(self):
        self.model = layout.WIDTH_MODEL
        self.addCleanup(lambda: setattr(layout, 'WIDTH_MODEL', self.model))

    def test_bundled_font_widths_are_current(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('build_font_metrics', ROOT / 'tools' / 'build_font_metrics.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        self.assertEqual(module.build(), (ROOT / 'font_metrics.py').read_text(encoding='utf-8'))

    def test_hinted_widths_match_export_chromium(self):
        # Widths of TEXT measured in the bundled headless Chromium 148 on
        # Windows: it rounds the font to whole pixels and each glyph too.
        layout.WIDTH_MODEL = 'hinted'
        words = layout.measure_words(self.TEXT)
        measured = {4.5: 301, 5: 301, 5.5: 377, 6: 377, 6.25: 377, 6.5: 423, 6.75: 423, 7: 423, 7.5: 476, 8: 476,
                    8.5: 543, 9: 543, 10: 638, 11: 677, 11.5: 731}
        for size, width in measured.items():
            self.assertEqual(layout.text_width(words, size), width, size)

    def test_default_model_covers_hinted_and_unrounded_browsers(self):
        words = layout.measure_words(self.TEXT)
        for size in (6.5, 7.0, 8.0, 11.5):
            widths = {}
            for model in ('linear', 'hinted', 'widest'):
                layout.WIDTH_MODEL = model
                widths[model] = layout.text_width(words, size)
            self.assertGreaterEqual(widths['widest'], max(widths['linear'], widths['hinted']), size)

    def test_lines_break_at_spaces_hyphens_and_inside_overlong_words(self):
        layout.WIDTH_MODEL = 'linear'
        one = layout.word_widths(layout.measure_words('alpha'), 10)[0][1]
        self.assertEqual(layout.count_lines(layout.word_widths(layout.measure_words('alpha alpha alpha'), 10), one * 1.5), 3)
        self.assertEqual(layout.count_lines(layout.word_widths(layout.measure_words('alpha-alpha'), 10), one * 1.5), 2)
        self.assertEqual(layout.count_lines(layout.word_widths(layout.measure_words('alpha' * 6), 10), one * 2), 3)
        # No line may break inside "Hit:12" although the two halves differ in style.
        self.assertEqual(len(layout.word_widths(layout.measure_words('<i>Hit:</i>12 damage'), 10)), 2)


class PlannerTest(unittest.TestCase):
    def test_short_rules_take_one_portrait_card_and_long_rules_two_columns(self):
        short, long = plan([SENTENCE * 3]), plan([SENTENCE * 2] * 7)
        self.assertEqual((short.layout, short.columns, len(short.cards)), ('portrait', 1, 1))
        self.assertEqual((long.layout, long.columns), ('landscape', 2))

    def test_planner_keeps_two_percent_of_the_text_area_in_reserve(self):
        # Chosen by the user on 2026-11-29: 4% cost about 250 cards for one
        # card that would otherwise print at 6.75px.
        self.assertEqual(layout.SAFETY, 0.02)
        frame = layout.frame_for({'name': 'Test Item', 'source': 'TST'}, [])
        room = frame.room('portrait', 8.0, False)
        self.assertAlmostEqual(frame.usable('portrait', 8.0, False), room * 0.98 - 2.0 - 0.4 * 8.0)

    def test_items_split_instead_of_shrinking_below_the_readable_size(self):
        planned = plan([SENTENCE * 3] * 40)
        self.assertGreater(len(planned.cards), 2)
        self.assertGreaterEqual(min(planned.fonts()), layout.READABLE_FONT)

    def test_split_cards_are_evenly_filled(self):
        # A card may end between two paragraphs up to WHOLE_BLOCK_REACH (15% of a card) from the even point
        # rather than inside one: here 40 paragraphs on 7 cards, some one paragraph lighter.
        fonts = plan([SENTENCE * 3] * 40).fonts()
        self.assertLessEqual(max(fonts) - min(fonts), 0.75)

    def test_split_keeps_every_word_once_and_in_order(self):
        entries = [SENTENCE * 3 + f'Marker{i}. ' for i in range(30)]
        entries.insert(7, {'type': 'list', 'items': [f'Bullet {i} ' + SENTENCE for i in range(6)]})
        entries.insert(15, {'type': 'entries', 'name': 'Named Section', 'entries': [SENTENCE * 4 + '{@spell fireball} end.']})
        whole = ''.join(engine.parse_entry_to_html(e) for e in engine.join_run_in_headings(engine.flatten_entries(entries)))
        planned = plan(entries)
        parts = ''.join(engine.parse_entry_to_html(e) for card in planned.cards for e in card)
        self.assertGreater(len(planned.cards), 1)
        self.assertEqual(visible(parts), visible(whole))

    def test_split_paragraph_never_breaks_inside_a_tag(self):
        text = ' '.join(f'word{i} {{@spell cure wounds|PHB}}' for i in range(400))
        planned = plan([text])
        self.assertGreater(len(planned.cards), 1)
        for card in planned.cards:
            for entry in card:
                self.assertEqual(entry.count('{'), entry.count('}'))

    def test_split_never_adds_a_space_before_punctuation(self):
        text = ' '.join('It has the {@condition Prone|XPHB}. Roll {@skill Stealth}, or two {@dice d8}s.' for _ in range(150))
        planned = plan([text])
        self.assertGreater(len(planned.cards), 1)
        joined = ' '.join(engine.clean_tags(entry) for card in planned.cards for entry in card)
        self.assertEqual(joined, engine.clean_tags(text))

    def test_card_ends_between_blocks_or_at_a_sentence_end(self):
        # Cards with a little room to spare (ending on a sentence may push too much onto the next card when
        # every card is full: then a card ends inside one).
        planned = plan([SENTENCE * 26, SENTENCE * 26])
        self.assertGreater(len(planned.cards), 1)
        for card in planned.cards[:-1]:
            last = card[-1] if isinstance(card[-1], str) else card[-1].get('entry', '')
            self.assertTrue(last.rstrip().endswith('.'), last[-40:])

    def test_heading_never_ends_a_card(self):
        entries = []
        for number in range(24):
            entries.append({'type': 'entries', 'name': f'Section {number}', 'entries': [
                {'type': 'list', 'items': [SENTENCE, SENTENCE]}]})
        planned = plan(entries)
        self.assertGreater(len(planned.cards), 1)
        for card in planned.cards:
            self.assertNotEqual(card[-1].get('type') if isinstance(card[-1], dict) else None, 'nested_header')

    def test_forced_orientation_is_kept_when_it_fits(self):
        table = {'type': 'table', 'colLabels': ['A', 'B'], 'rows': [['1', 'x']] * 4}
        self.assertEqual(plan([dict(table, _force_portrait=True), SENTENCE * 20]).layout, 'portrait')
        forced = plan([dict(table, _force_landscape=True)])
        self.assertEqual((forced.layout, forced.columns), ('landscape', 1))


class OrientationTest(unittest.TestCase):
    """Portrait first: landscape only when portrait cannot do the job."""
    STATS = {'type': 'table', 'colLabels': ['', '', 'MOD', 'SAVE'],
             'colStyles': ['auto-w text-right border-0', 'auto-w text-left border-0',
                           'auto-w text-center border-0', 'auto-w text-center border-0'],
             'rows': [[name, '10', '+0', '+0'] for name in ('STR', 'DEX', 'CON', 'INT', 'WIS', 'CHA')],
             '_unbreakable': True}
    WIDE_TABLE = {'type': 'table', 'colLabels': ['Horn', 'Berserkers', 'Requirement', 'Rarity'],
                  'rows': [['Silver', '2', 'None', 'Rare'], ['Brass', '3', 'Proficiency with all Simple weapons', 'Rare'],
                           ['Bronze', '4', 'Training with all Medium armor', 'Very Rare'],
                           ['Iron', '5', 'Proficiency with all Martial weapons', 'Legendary']]}

    def stat_block(self, actions):
        lines = [{'type': 'item', 'name': name, 'entry': value} for name, value in
                 (('Armor Class', '12'), ('Hit Points', '22 (4d8 + 4)'), ('Speed', '30 ft.'), ('Initiative', '+1'))]
        return lines + [self.STATS, {'type': 'item', 'name': 'Senses', 'entry': 'Passive Perception 10'}] + [
            {'type': 'entries', 'name': f'Action {n}', 'entries': [SENTENCE * 2]} for n in range(actions)]

    def measure(self, entries, **item):
        flat = engine.join_run_in_headings(engine.flatten_entries(entries))
        frame = layout.frame_for(dict({'name': 'Test Item', 'source': 'TST'}, **item), [])
        return [layout.Content([layout.make_block(entry) for entry in flat]) for _ in range(3)], frame

    def fewest_cards(self, entries, **item):
        """Fewest cards any layout needs at the readable size, per layout that holds the item."""
        contents, frame = self.measure(entries, **item)
        counts = {}
        for content, (kind, columns) in zip(contents, (layout.PORTRAIT, layout.TWO_COLUMN, layout.WIDE)):
            cards, fits, width_fits = layout.cards_needed(content, frame, kind, columns, layout.READABLE_FONT)
            if fits and width_fits:
                counts[(kind, columns)] = cards
        return min(counts.values()), counts

    def test_stat_block_that_fits_portrait_at_the_standard_size_is_portrait(self):
        planned = plan(self.stat_block(1), _data_type='monster')
        self.assertEqual((planned.layout, len(planned.cards)), ('portrait', 1))
        self.assertGreaterEqual(planned.fonts()[0], layout.PORTRAIT_FONT)

    def test_small_many_column_table_is_portrait_when_it_fits_there(self):
        table = {'type': 'table', 'colLabels': ['Name', 'Damage', 'Weight', 'Cost'],
                 'rows': [['Arrow', '1d6 piercing', '1/20 lb.', '5 cp']]}
        planned = plan(['Ammunition for a bow.', table])
        self.assertEqual((planned.layout, len(planned.cards)), ('portrait', 1))

    def test_table_too_wide_for_the_portrait_column_goes_landscape(self):
        table = {'type': 'table', 'colLabels': ['Level'] + [f'Slot {n}' for n in range(1, 7)],
                 'rows': [[str(level)] + ['Abcdefgh'] * 6 for level in range(1, 5)]}
        planned = plan(['Spell slots by level.', table])
        self.assertEqual((planned.layout, planned.columns, len(planned.cards)), ('landscape', 1, 1))

    def test_long_rules_go_landscape_only_when_that_prints_larger(self):
        entries = [SENTENCE * 2] * 6
        planned = plan(entries)
        (content, other, _), frame = self.measure(entries)
        sizes = layout.font_sizes()
        portrait = layout.best_font(content, frame, 'portrait', 1, 1, sizes)
        landscape = layout.best_font(other, frame, 'landscape', 2, 1, sizes)
        self.assertLess(portrait, layout.PORTRAIT_FONT)
        self.assertEqual(planned.layout, 'landscape' if landscape >= portrait else 'portrait')
        self.assertEqual(planned.fonts()[0], max(portrait, landscape))

    def test_no_item_gets_more_cards_than_the_best_layout_needs(self):
        fixtures = [([SENTENCE * 9, self.WIDE_TABLE, SENTENCE * 5], {}),
                    (self.stat_block(7), {'_data_type': 'monster'}),
                    ([SENTENCE * 3] * 14, {}),
                    ([SENTENCE * 4, self.WIDE_TABLE, SENTENCE * 4, dict(self.WIDE_TABLE), SENTENCE * 4], {})]
        for entries, item in fixtures:
            fewest, counts = self.fewest_cards(entries, **item)
            planned = plan(entries, **item)
            self.assertEqual(len(planned.cards), fewest, (counts, planned.layout, planned.columns))

    def test_split_item_is_portrait_when_its_parts_fit_at_the_standard_size(self):
        entries = self.stat_block(6)
        fewest, _ = self.fewest_cards(entries, _data_type='monster')
        self.assertGreater(fewest, 1)
        (content, _, _), frame = self.measure(entries, _data_type='monster')
        self.assertTrue(layout.fits_cards(content, frame, 'portrait', 1, layout.PORTRAIT_FONT, fewest))
        planned = plan(entries, _data_type='monster')
        self.assertEqual((planned.layout, len(planned.cards)), ('portrait', fewest))

    def test_forced_orientation_still_wins(self):
        self.assertEqual(plan([dict(self.STATS, _force_landscape=True)]).layout, 'landscape')
        self.assertEqual(plan([dict(self.WIDE_TABLE, _force_portrait=True), SENTENCE * 12]).layout, 'portrait')

    def test_whole_tables_are_shared_out_as_evenly_as_they_fit(self):
        table = {'type': 'table', 'colLabels': ['d6', 'Weather'],
                 'rows': [[str(n), 'A change in the wind and rain.'] for n in range(1, 7)]}
        planned = plan([SENTENCE * 3] + [dict(table, caption=name) for name in ('Rain', 'Heat', 'Wind', 'Tides', 'Fog', 'Snow')])
        self.assertGreater(len(planned.cards), 1)
        tables = [[e for e in card if isinstance(e, dict) and e.get('type') == 'table'] for card in planned.cards]
        self.assertLessEqual(max(map(len, tables)) - min(map(len, tables)), 1, [len(t) for t in tables])
        self.assertTrue(all(len(table['rows']) == 6 for card in tables for table in card))


class TableTest(unittest.TestCase):
    LABELS = ['d20', 'Result']

    def table(self, rows, text='Short result', **extra):
        return dict({'type': 'table', 'caption': 'Outcomes', 'colLabels': self.LABELS,
                     'rows': [[str(i + 1), text] for i in range(rows)]}, **extra)

    def tables(self, planned):
        return [entry for card in planned.cards for entry in card if isinstance(entry, dict) and entry.get('type') == 'table']

    def test_table_that_fits_is_never_divided(self):
        planned = plan([SENTENCE * 6, self.table(12), SENTENCE * 6])
        self.assertEqual(len(self.tables(planned)), 1)
        self.assertEqual(len(self.tables(planned)[0]['rows']), 12)

    def test_long_level_table_tightens_its_rows_rather_than_dividing(self):
        # 24 rows: a little too tall for a portrait card with 2px+1px cell padding, short enough with 1px+1px.
        planned = plan([self.table(24, 'Feature name', _force_portrait=True, _unbreakable=True)])
        tables = self.tables(planned)
        self.assertEqual(len(tables), 1)
        self.assertTrue(tables[0].get('_compact'))
        self.assertIn('card-table compact', engine.parse_entry_to_html(tables[0]))

    def test_oversized_table_is_divided_with_column_headers_on_every_part(self):
        table = self.table(40, SENTENCE)
        planned = plan([table])
        tables = self.tables(planned)
        self.assertGreater(len(tables), 1)
        self.assertEqual([row for part in tables for row in part['rows']], table['rows'])
        for number, part in enumerate(tables):
            self.assertEqual(part['colLabels'], self.LABELS)
            rendered = engine.parse_entry_to_html(part)
            self.assertEqual(rendered.count('<thead>'), 1)
            # The caption is printed once, on the first part.
            self.assertEqual('Outcomes' in rendered, number == 0)

    def test_browser_may_not_break_a_table_or_repeat_its_header(self):
        _, document = generate([self.table(8)])
        self.assertRegex(document, r'\.card-table-block \{[^}]*break-inside: avoid')
        self.assertRegex(document, r'\.card-table thead \{[^}]*display: table-row-group')

    def test_table_model_matches_browser_table_layout(self):
        # 6 single-line rows and a header at 8px in a 139px column: Chromium
        # lays this out 84.45px tall (0.9em cells at 1.1 line spacing, 2px+1px padding, 1px rules).
        block = layout.TableBlock({'type': 'table', 'colLabels': ['A', 'B'], 'rows': [['1', 'x']] * 6})
        pieces, fits = block.pieces(139.0, 8.0)
        self.assertTrue(fits)
        self.assertAlmostEqual(sum(height for height, _, _ in pieces), 7 * (0.9 * 8.0 * layout.CELL_LINE + 4) + 1, places=3)
        self.assertTrue(all(level == layout.NO_BREAK for _, level, _ in pieces[1:]))


class EngineOutputTest(unittest.TestCase):
    def test_two_column_cards_are_balanced_by_the_browser(self):
        result, document = generate([SENTENCE * 2] * 7)
        self.assertEqual(result['card_count'], 1)
        card = cards(document)[0]
        self.assertRegex(card, r'class="card landscape(?: drawn-watermark)?"')
        self.assertIn('<div class="content-inner" style="column-count: 2;', card)
        self.assertNotIn('display: flex; gap', card)

    def test_parts_are_numbered_and_keep_all_text(self):
        entries = [SENTENCE * 3 + f'Marker{i}. ' for i in range(40)]
        result, document = generate(entries)
        parts = cards(document)
        self.assertGreater(result['card_count'], 2)
        titles = [re.search(r'<h1 class="title"[^>]*>\s*<span>(.*?)</span>', card, re.S)[1] for card in parts]
        self.assertEqual(titles, [f'Test Item {n}/{len(parts)}' for n in range(1, len(parts) + 1)])
        self.assertEqual(' '.join(visible(body(card)) for card in parts).split(),
                         ' '.join(engine.clean_tags(e) for e in entries).split())

    def test_headings_lead_into_their_paragraph_but_not_into_a_table(self):
        _, document = generate([{'type': 'entries', 'name': 'Amphibious', 'entries': ['It breathes air and water.']},
                                {'type': 'entries', 'name': 'Loot', 'entries': [
                                    {'type': 'table', 'colLabels': ['A'], 'rows': [['x']]}]}])
        self.assertIn('<p><strong class="card-strong">Amphibious:</strong> It breathes air and water.</p>', document)
        self.assertIn('<div class="card-nested"><strong class="card-strong">Loot:</strong></div>', document)
        self.assertRegex(document, r'\.card-nested \{[^}]*break-after: avoid')

    def test_body_size_has_one_ceiling_shared_with_the_fit_script(self):
        _, document = generate(['Text.'])
        self.assertEqual(layout.MAX_FONT, 10.0)
        self.assertEqual(layout.font_sizes()[0], layout.MAX_FONT)
        self.assertEqual(plan(['Text.']).fonts()[0], layout.MAX_FONT)
        self.assertIn(f'const MAX_BODY_SIZE = {layout.MAX_FONT};', document)
        self.assertIn('.filter(size => size <= MAX_BODY_SIZE);', document)

    def test_title_and_spacing_keep_their_ratios_under_the_ceiling(self):
        # The fit script scales title, spacing and divider between 4.5px and
        # 11.5px body text; the ceiling stops the body, not those ratios.
        _, document = generate(['Text.'])
        self.assertIn('const ratio = (size - MIN_SIZE) / (11.5 - MIN_SIZE);', document)
        self.assertIn("title.style.setProperty('font-size', snap(Math.max(size * 1.04, 7)) + 'px', 'important');", document)
        self.assertEqual((layout.shrink_ratio(4.5), layout.shrink_ratio(11.5)), (0.0, 1.0))
        self.assertAlmostEqual(layout.line_height(10.0), round(1.1 + 5.5 / 7 * 0.25, 2) * 10.0)

    def test_small_print_stays_within_a_tenth_of_the_readable_size(self):
        _, document = generate(['Text.'])
        self.assertEqual(layout.READABLE_FONT, 7.0)
        self.assertGreaterEqual(layout.SMALL_PRINT, 0.9 * layout.READABLE_FONT)
        # The type line and the footer share one size. Like every derived size it is rounded
        # down to a quarter pixel, the only sizes Windows and Android draw alike, so the
        # smallest print is 6.25px.
        self.assertEqual(document.count(f'const small = snap(Math.max(size * 0.70, {layout.SMALL_PRINT}));'), 1)
        self.assertIn('const snap = (size) => Math.floor(size * 4 + 1e-6) / 4;', document)
        self.assertGreaterEqual(int(layout.SMALL_PRINT * 4) / 4, 0.89 * layout.READABLE_FONT)


if __name__ == '__main__':
    unittest.main()
