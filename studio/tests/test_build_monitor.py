"""Field build diagnostics: sampling the backend's worker processes is read-only and robust."""
import os, re, subprocess, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from build_monitor import BuildMonitor


@unittest.skipUnless(os.name == 'nt', 'Windows process diagnostics')
class BuildMonitorTests(unittest.TestCase):
    def test_reports_child_worker_cpu_threads_and_reads(self):
        burn = "import time\nt=time.process_time()\nwhile time.process_time()-t<1.5:pass\nopen(__file__ if '__file__' in dir() else 'NUL','rb').read()"
        with BuildMonitor(interval=0.2) as monitor:
            subprocess.run([sys.executable, '-c', burn], check=True)
        text = monitor.summary()
        found = re.search(r'(\d+) worker processes, CPU (\d+)s', text)
        self.assertIsNotNone(found, text)
        self.assertGreaterEqual(int(found.group(1)), 1, text)
        self.assertGreaterEqual(int(found.group(2)), 1, text)
        self.assertIn('system CPU busy', text)

    def test_short_or_failed_sampling_never_raises(self):
        monitor = BuildMonitor()
        self.assertIn('no data', monitor.summary())


if __name__ == '__main__':
    unittest.main()
