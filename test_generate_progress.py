"""The countdown's generation progress: weighted shares, worker files, one deck at a time."""
import os
import tempfile
import threading
import unittest

import card_engine
import generate_progress as progress


class GenerateProgressTest(unittest.TestCase):
    def tearDown(self):
        progress.end()
        card_engine.PROGRESS = None

    def test_idle_until_a_deck_begins(self):
        self.assertEqual(progress.status(), {'state': 'idle'})

    def test_share_is_weighted_by_cost_and_by_cards_planned(self):
        progress.begin({'big': 3.0, 'small': 1.0})
        self.assertEqual(progress.status()['fraction'], 0)
        progress.report('big', 50, 100)          # loading done, half the cards planned
        share = progress.LOAD + (progress.PLANNED - progress.LOAD) * 0.5
        self.assertAlmostEqual(progress.status()['fraction'], round(progress.TASKS * 3 * share / 4, 4))
        progress.complete('big')
        progress.complete('small')
        self.assertAlmostEqual(progress.status()['fraction'], progress.TASKS)     # the sheets are still to be written

    def test_tasks_in_other_processes_report_through_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'part.out.progress')
            progress.begin({'worker': 1.0})
            progress.watch('worker', path)
            self.assertEqual(progress.status()['fraction'], 0)
            progress.file_reporter(path)(40, 40)
            self.assertAlmostEqual(progress.status()['fraction'], round(progress.TASKS * progress.PLANNED, 4))
            progress.complete('worker')
            self.assertAlmostEqual(progress.status()['fraction'], progress.TASKS)

    def test_a_second_deck_at_once_is_refused_but_the_same_request_may_replan(self):
        progress.begin({0: 1.0})
        progress.begin({(0, (0, 2)): 0.5, (0, (1, 2)): 0.5})     # Android's runner, same thread
        refused = []
        thread = threading.Thread(target=lambda: refused.append(self.assertRaises(RuntimeError, progress.begin, {0: 1.0})))
        thread.start(); thread.join()
        self.assertEqual(len(refused), 1)

    def test_assembling_and_writing_the_sheets_count_after_the_tasks(self):
        # The tasks are TASKS of the whole (on a phone, two thirds); merging and writing the sheets the rest.
        progress.begin({'a': 1.0}, tasks=0.67)
        progress.complete('a')
        self.assertAlmostEqual(progress.status()['fraction'], 0.67)
        progress.tasks_done()
        progress.assembling(progress.MERGED)
        self.assertAlmostEqual(progress.status()['fraction'], round(0.67 + 0.33 * progress.MERGED, 4))
        progress.writing(50, 100)
        self.assertAlmostEqual(progress.status()['fraction'], round(0.67 + 0.33 * (progress.MERGED + (1 - progress.MERGED) / 2), 4))
        progress.writing(100, 100)
        self.assertEqual(progress.status()['fraction'], 1.0)
        # A deck whose tasks are done is only being written: it does not hold up the next one (another request).
        thread = threading.Thread(target=progress.begin, args=({0: 1.0},))
        thread.start(); thread.join()
        self.assertEqual(progress.status()['fraction'], 0)

    def test_a_deck_built_and_written_reports_every_step_then_idles(self):
        import deck_build, deck_output
        fractions = []
        def generate_html(payload, output_html_path=None, document_only=False):
            fractions.append(progress.status()['fraction'])
            page = '<div class="page"><div class="card-slot"><div class="card x"></div></div></div>'
            return {'card_count': 1, 'item_count': 1, 'type_counts': {}, 'document': f'<html><head></head><body>{page}<script></script></body></html>'}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'Custom_Deck_Cards.html')
            payload = {'datasets': [{'name': 'Feats'}, {'name': 'Spells'}]}
            result = deck_build.generate_deck(payload, path, generate_html, folder, labels={}, keep_document=True)
            after_build = progress.status()['fraction']
            deck_output.write_batches(path, text=result['document'], progress=progress.writing)
            progress.end()
        self.assertEqual(fractions[0], 0)
        self.assertAlmostEqual(after_build, round(progress.TASKS + (1 - progress.TASKS) * progress.MERGED, 4))
        self.assertEqual(progress.status(), {'state': 'idle'})

    def test_card_engine_reports_while_it_plans_cards(self):
        seen = []
        with progress.task('x'):
            card_engine.PROGRESS = lambda done, total: seen.append((done, total))
            card_engine.PROGRESS(0, 45)
        self.assertIsNone(card_engine.PROGRESS)
        self.assertEqual(seen, [(0, 45)])


if __name__ == '__main__':
    unittest.main()
