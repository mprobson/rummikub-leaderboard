import os
import sys
import time
import unittest

from rummikub.sandbox import Limits, cgroups_v2_available, make_cgroup, run_captured

ENV = {"PATH": "/usr/bin:/bin:/usr/local/bin"}


class TestRunCaptured(unittest.TestCase):
    def test_echo_roundtrip(self):
        res = run_captured(["bash", "-c", "cat"], cwd=".", env=ENV, input_text="hello",
                           limits=Limits(time_limit_seconds=5))
        self.assertFalse(res.timed_out)
        self.assertEqual(res.stdout, b"hello")
        self.assertEqual(res.returncode, 0)
        self.assertGreaterEqual(res.elapsed_ms, 0)

    def test_timeout_kills_process(self):
        lim = Limits(time_limit_seconds=0.3)
        t0 = time.monotonic()
        res = run_captured(["bash", "-c", "sleep 30"], cwd=".", env=ENV, input_text="", limits=lim)
        self.assertTrue(res.timed_out)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertLess(res.elapsed_ms, 5000)

    def test_timeout_kills_whole_process_group(self):
        # the child forks a grandchild; the kill must reach it via the process group
        lim = Limits(time_limit_seconds=0.3)
        res = run_captured(["bash", "-c", "sleep 30 & wait"], cwd=".", env=ENV,
                           input_text="", limits=lim)
        self.assertTrue(res.timed_out)

    def test_output_cap(self):
        lim = Limits(time_limit_seconds=5, max_output_bytes=1000)
        res = run_captured([sys.executable, "-c", "print('x' * 1000000)"], cwd=".", env=ENV,
                           input_text="", limits=lim)
        self.assertFalse(res.timed_out)
        self.assertLessEqual(len(res.stdout), 1000)


class TestCgroup(unittest.TestCase):
    def test_make_cgroup_safe_everywhere(self):
        cg = make_cgroup("unittest", Limits(max_cores=2))
        if cg.active:
            self.assertTrue(cgroups_v2_available())  # only on Linux with cgroups v2
            cg.attach(os.getpid())
        else:
            cg.attach(os.getpid())  # no-op, must not raise
        cg.destroy()


if __name__ == "__main__":
    unittest.main()
