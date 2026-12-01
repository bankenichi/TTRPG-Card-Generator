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
        self.assertAlmostEqual(progress.status()['fraction'], round(3 * share / 4, 4))
        progress.complete('big')
        progress.complete('small')
        self.assertEqual(progress.status()['fraction'], 1.0)

    def test_tasks_in_other_processes_report_through_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'part.out.progress')
            progress.begin({'worker': 1.0})
            progress.watch('worker', path)
            self.assertEqual(progress.status()['fraction'], 0)
            progress.file_reporter(path)(40, 40)
            self.assertAlmostEqual(progress.status()['fraction'], progress.PLANNED)
            progress.complete('worker')
            self.assertEqual(progress.status()['fraction'], 1.0)

    def test_a_second_deck_at_once_is_refused_but_the_same_request_may_replan(self):
        progress.begin({0: 1.0})
        progress.begin({(0, (0, 2)): 0.5, (0, (1, 2)): 0.5})     # Android's runner, same thread
        refused = []
        thread = threading.Thread(target=lambda: refused.append(self.assertRaises(RuntimeError, progress.begin, {0: 1.0})))
        thread.start(); thread.join()
        self.assertEqual(len(refused), 1)

    def test_card_engine_reports_while_it_plans_cards(self):
        seen = []
        with progress.task('x'):
            card_engine.PROGRESS = lambda done, total: seen.append((done, total))
            card_engine.PROGRESS(0, 45)
        self.assertIsNone(card_engine.PROGRESS)
        self.assertEqual(seen, [(0, 45)])


if __name__ == '__main__':
    unittest.main()
