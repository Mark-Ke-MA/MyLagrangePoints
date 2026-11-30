"""Exercise real flock contention, including a host that exits after its children."""
from pathlib import Path
import tempfile
import threading
import unittest

from lagrange_runtime import main_lifecycle as candidate
from lagrange_runtime.common import lock

class WaitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = dict(root=self.temp.name, runtime=dict(gui_owned=True))

    def test_candidate_waits_for_each_lock_then_returns(self):
        for name in ('runtime.lock', 'gui-cli.lock', 'gui-host.lock'):
            with self.subTest(lock=name):
                done = threading.Event()
                errors = []
                def wait():
                    try:
                        candidate.Lifecycle(self.config).wait_stopped(seconds=2)
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        done.set()
                with lock(Path(self.temp.name)/'state'/name):
                    thread = threading.Thread(target=wait)
                    thread.start()
                    early = done.wait(.05)
                thread.join(3)
                self.assertFalse(early, 'returned while a writer/host still held its lock')
                self.assertFalse(thread.is_alive())
                self.assertEqual(errors, [])

    def test_candidate_timeout_is_bounded(self):
        with lock(Path(self.temp.name)/'state/gui-host.lock'):
            with self.assertRaises(TimeoutError):
                candidate.Lifecycle(self.config).wait_stopped(seconds=.01)


if __name__ == '__main__':
    unittest.main()
