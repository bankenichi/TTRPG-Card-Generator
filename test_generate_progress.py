"""The countdown's generation progress: each stage counted in its own units, worker files, one deck at a time."""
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

    def test_cards_are_counted_as_planned_then_as_finished_weighted_by_cost(self):
        progress.begin({'big': 3.0, 'small': 1.0})
        self.assertEqual(progress.status()['fraction'], 0)
        self.assertEqual(progress.status()['stage'], 'cards')
        progress.report('big', 50, 100)                       # half its cards planned: a quarter of the task
        self.assertAlmostEqual(progress.status()['fraction'], round(3 * 0.25 / 4, 4))
        progress.report('big', 100, 100, 'finish')            # all planned and finished
        self.assertAlmostEqual(progress.status()['fraction'], 0.75)
        progress.report('big', 10, 100)                       # a late report never takes it back
        self.assertAlmostEqual(progress.status()['fraction'], 0.75)
        progress.complete('small')
        self.assertEqual(progress.status()['fraction'], 1.0)

    def test_tasks_in_other_processes_report_through_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'part.out.progress')
            progress.begin({'worker': 1.0})
            progress.watch('worker', path)
            self.assertEqual(progress.status()['fraction'], 0)
            progress.file_reporter(path)(40, 40)
            self.assertAlmostEqual(progress.status()['fraction'], 0.5)
            progress.file_reporter(path)(20, 40, 'finish')
            self.assertAlmostEqual(progress.status()['fraction'], 0.75)
            progress.complete('worker')
            self.assertEqual(progress.status()['fraction'], 1.0)

    def test_a_reading_taken_while_the_file_is_rewritten_is_not_a_step_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'part.out.progress')
            progress.begin({'worker': 1.0})
            progress.watch('worker', path)
            progress.file_reporter(path)(30, 40, 'finish')
            self.assertAlmostEqual(progress.status()['fraction'], 0.875)
            open(path, 'w').close()                           # the worker has just emptied it to write anew
            self.assertAlmostEqual(progress.status()['fraction'], 0.875)

    def test_a_categorys_playtest_content_weighs_its_own_size(self):
        # Sent as a dataset of its own under the category's name: a few cards, not the whole category.
        official = progress.cost({'datasets': [{'name': 'Bestiary', 'file': ['generators/data/data/bestiary/index.json']}]})
        self.assertEqual(official, progress.COST['Bestiary'])
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, 'data', 'prerelease'))
            with open(os.path.join(folder, 'data', 'prerelease', 'bestiary_playtest.json'), 'wb') as target:
                target.write(b'x' * 200_000)
            playtest = progress.cost({'datasets': [{'name': 'Bestiary', 'file': ['data/prerelease/bestiary_playtest.json']}]}, folder)
        self.assertAlmostEqual(playtest, 0.1)

    def test_a_second_deck_at_once_is_refused_but_the_same_request_may_replan(self):
        progress.begin({0: 1.0})
        progress.begin({(0, (0, 2)): 0.5, (0, (1, 2)): 0.5})     # Android's runner, same thread
        refused = []
        thread = threading.Thread(target=lambda: refused.append(self.assertRaises(RuntimeError, progress.begin, {0: 1.0})))
        thread.start(); thread.join()
        self.assertEqual(len(refused), 1)

    def test_putting_together_and_writing_are_stages_of_their_own(self):
        progress.begin({'a': 1.0})
        progress.complete('a')
        progress.tasks_done()
        progress.stage('assembling', 40)
        progress.advance(10)
        self.assertEqual({k: v for k, v in progress.status().items() if k != 'elapsed'},
                         {'state': 'generating', 'stage': 'assembling', 'fraction': 0.25, 'done': 10, 'total': 40})
        progress.stage('assembling', 999)                     # already under way: it goes on as it is
        progress.advance(30)
        self.assertEqual(progress.status()['fraction'], 1.0)
        progress.writing(800, 1840)
        status = progress.status()
        self.assertEqual((status['stage'], status['done'], status['total']), ('writing', 800, 1840))
        # A deck whose tasks are done is only being put together or written: it does not hold up the next one.
        thread = threading.Thread(target=progress.begin, args=({0: 1.0},))
        thread.start(); thread.join()
        self.assertEqual((progress.status()['stage'], progress.status()['fraction']), ('cards', 0))

    def test_a_deck_built_and_written_reports_every_stage_then_idles(self):
        import deck_build, deck_output
        seen = []
        page = '<div class="page"><div class="card-slot"><div class="card x"></div></div></div>'

        def generate_html(payload, output_html_path=None, document_only=False):
            seen.append(progress.status())
            return {'card_count': 1, 'item_count': 1, 'type_counts': {}, 'document': f'<html><head></head><body>{page * 3}<script></script></body></html>'}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'Custom_Deck_Cards.html')
            payload = {'datasets': [{'name': 'Feats'}, {'name': 'Spells'}]}
            result = deck_build.generate_deck(payload, path, generate_html, folder, labels={}, keep_document=True)
            built = progress.status()
            deck_output.write_batches(path, text=result['document'], progress=progress.writing)
            written = progress.status()
            progress.end()
        self.assertEqual((seen[0]['stage'], seen[0]['fraction']), ('cards', 0))
        self.assertEqual((built['stage'], built['done'], built['total']), ('assembling', 6, 6))     # two categories, 3 sheets each
        self.assertEqual(written['stage'], 'writing')
        self.assertEqual(progress.status(), {'state': 'idle'})

    def test_a_category_reports_its_cards_finished(self):
        import deck_build
        reports = []
        card_engine.PROGRESS = lambda done, total, phase='plan': reports.append((done, total, phase))
        document = '<html><head></head><body><div class="page"></div><script></script></body></html>'
        deck_build.generate_part({'datasets': []}, lambda *a, **k: {'card_count': 1, 'document': document}, {})
        self.assertEqual(reports, [(1, 3, 'finish'), (2, 3, 'finish')])

    def test_card_engine_reports_while_it_plans_cards(self):
        seen = []
        with progress.task('x'):
            card_engine.PROGRESS = lambda done, total: seen.append((done, total))
            card_engine.PROGRESS(0, 45)
        self.assertIsNone(card_engine.PROGRESS)
        self.assertEqual(seen, [(0, 45)])


if __name__ == '__main__':
    unittest.main()
