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
        short, long = plan([SENTENCE * 3]), plan([SENTENCE * 2] * 6)
        self.assertEqual((short.layout, short.columns, len(short.cards)), ('portrait', 1, 1))
        self.assertEqual((long.layout, long.columns), ('landscape', 2))

    def test_items_split_instead_of_shrinking_below_the_readable_size(self):
        planned = plan([SENTENCE * 3] * 40)
        self.assertGreater(len(planned.cards), 2)
        self.assertGreaterEqual(min(planned.fonts()), layout.READABLE_FONT)

    def test_split_cards_are_evenly_filled(self):
        fonts = plan([SENTENCE * 3] * 40).fonts()
        self.assertLessEqual(max(fonts) - min(fonts), 0.5)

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
        planned = plan([SENTENCE * 30, SENTENCE * 30])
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

    def test_twenty_level_table_tightens_its_rows_rather_than_dividing(self):
        planned = plan([self.table(20, 'Feature name', _force_portrait=True, _unbreakable=True)])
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
        # lays this out 84.7px tall (0.9em cells, 2px+2px padding, 1px rules).
        block = layout.TableBlock({'type': 'table', 'colLabels': ['A', 'B'], 'rows': [['1', 'x']] * 6})
        pieces, fits = block.pieces(139.0, 8.0)
        self.assertTrue(fits)
        self.assertAlmostEqual(sum(height for height, _, _ in pieces), 7 * (0.9 * layout.line_height(8.0) + 5) + 1, places=3)
        self.assertTrue(all(level == layout.NO_BREAK for _, level, _ in pieces[1:]))


class EngineOutputTest(unittest.TestCase):
    def test_two_column_cards_are_balanced_by_the_browser(self):
        result, document = generate([SENTENCE * 2] * 6)
        self.assertEqual(result['card_count'], 1)
        card = cards(document)[0]
        self.assertIn('class="card landscape"', card)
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

    def test_small_print_stays_within_a_tenth_of_the_readable_size(self):
        _, document = generate(['Text.'])
        self.assertEqual(layout.READABLE_FONT, 7.0)
        self.assertGreaterEqual(layout.SMALL_PRINT, 0.9 * layout.READABLE_FONT)
        self.assertEqual(document.count(f'Math.max(size * 0.70, {layout.SMALL_PRINT})'), 2)


if __name__ == '__main__':
    unittest.main()
