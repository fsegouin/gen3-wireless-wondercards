"""The live window of a run (linkrig/viewer.py, --watch), with a stand-in
for ffplay that counts the bytes it is sent, and the --watch and --fast
options, which need no ROM. Part of `gmake link-test`."""
import argparse
import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from sender import SENDER_ROM, host  # also puts linkrig/ on the path
import viewer

FRAMES = 30
FAST_FRAMES = 240
FRAME_SIZE = viewer.width(2) * viewer.HEIGHT * 2  # RGB565


class TestOptions(unittest.TestCase):
    def check(self, argv, ffplay='/usr/bin/ffplay'):
        """Parse argv as an entry point does and check the options, with
        ffplay found at ffplay (None: not found)."""
        parser = argparse.ArgumentParser()
        viewer.add_options(parser)
        with mock.patch.object(viewer.shutil, 'which', return_value=ffplay):
            viewer.check_options(parser, parser.parse_args(argv))

    def assert_usage_error(self, argv, ffplay='/usr/bin/ffplay'):
        """Check that argv is refused as a usage error; returns the message."""
        messages = io.StringIO()
        with contextlib.redirect_stderr(messages), self.assertRaises(SystemExit) as caught:
            self.check(argv, ffplay)
        self.assertEqual(caught.exception.code, 2)
        return messages.getvalue()

    def test_fast_without_watch_refused(self):
        self.assert_usage_error(['--fast'])

    def test_watch_without_ffplay_refused(self):
        self.assertIn('ffplay', self.assert_usage_error(['--watch'], ffplay=None))

    def test_watch_and_fast_with_ffplay_pass(self):
        self.check(['--watch', '--fast'])

    def test_no_watch_needs_no_ffplay(self):
        self.check([], ffplay=None)

    def test_window_scale(self):
        # Two screens fit 1280 pixels at twice their size, one at the most, 4.
        self.assertIn('scale=iw*2:ih*2:flags=neighbor',
                      viewer.ffplay((viewer.width(2), viewer.HEIGHT), 60, 't'))
        self.assertIn('scale=iw*4:ih*4:flags=neighbor',
                      viewer.ffplay((viewer.width(1), viewer.HEIGHT), 60, 't'))


class TestViewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SENDER_ROM.exists():
            raise unittest.SkipTest(f'{SENDER_ROM} is missing: run gmake')
        if not os.path.exists(host.CORE_PATH):
            raise unittest.SkipTest(f'{host.CORE_PATH} is missing: run linkrig/setup.sh')

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cores = [host.Core(str(SENDER_ROM)), host.Core(str(SENDER_ROM))]
        for core in self.cores:
            self.addCleanup(core.close)

    def wait_script(self, frames):
        """An input script that waits frames frames."""
        script = os.path.join(self.dir.name, 'wait.txt')
        with open(script, 'w') as f:
            f.write(f'wait {frames}\n')
        return host.InputScript(script)

    def run_cores(self, frames, window):
        """Run both cores for frames frames with the window as on_frame;
        returns how many frames ran and the seconds they took."""
        script = self.wait_script(frames)
        ran = []

        def on_frame():
            ran.append(1)
            window.show()

        start = time.monotonic()
        try:
            host.run(self.cores, [None, script], self.dir.name, on_frame)
        finally:
            window.close()
        return len(ran), time.monotonic() - start

    def counting_window(self, fast):
        """A Viewer whose player writes how many bytes it got to a file."""
        count = os.path.join(self.dir.name, 'count')
        player = [sys.executable, '-c',
                  'import sys; open(sys.argv[1], "w").write(str(len(sys.stdin.buffer.read())))', count]
        return viewer.Viewer(self.cores, 'test', fast, player), count

    def received(self, path):
        with open(path) as f:
            return int(f.read())

    def test_every_frame_at_the_gba_speed(self):
        window, count = self.counting_window(fast=False)
        frames, seconds = self.run_cores(FRAMES, window)
        self.assertEqual(frames, FRAMES)
        self.assertEqual(self.received(count), FRAMES * FRAME_SIZE)
        fps, _ = self.cores[0].av_info()
        self.assertGreaterEqual(seconds, (FRAMES - 1) / fps)

    def test_fast_sends_whole_frames_no_faster_than_the_gba(self):
        window, count = self.counting_window(fast=True)
        frames, seconds = self.run_cores(FAST_FRAMES, window)
        self.assertEqual(frames, FAST_FRAMES)
        sent, rest = divmod(self.received(count), FRAME_SIZE)
        self.assertEqual(rest, 0)
        fps, _ = self.cores[0].av_info()
        self.assertGreaterEqual(sent, 1)
        self.assertLessEqual(sent, seconds * fps + 1)

    def test_the_run_goes_on_when_the_window_closes(self):
        window = viewer.Viewer(self.cores, 'test', player=[sys.executable, '-c', 'pass'])
        messages = io.StringIO()
        with contextlib.redirect_stderr(messages):
            frames, _ = self.run_cores(FRAMES, window)
        self.assertEqual(frames, FRAMES)
        self.assertIn('the window was closed', messages.getvalue())

    def test_side_by_side_is_black_before_the_first_frame(self):
        self.assertEqual(viewer.side_by_side(self.cores), bytes(FRAME_SIZE))

    def test_side_by_side_puts_the_screens_in_their_places(self):
        host.run(self.cores, [None, self.wait_script(FRAMES)], self.dir.name)
        frames = [core.frame for core in self.cores]
        self.assertTrue(any(any(data) for data, _, _, _ in frames))
        screens = viewer.side_by_side(self.cores)
        row_size = 2 * viewer.width(2)
        screen_size, gap_size = 2 * viewer.WIDTH, 2 * viewer.GAP
        for y in (0, viewer.HEIGHT // 2, viewer.HEIGHT - 1):
            row = screens[y * row_size:(y + 1) * row_size]
            for i, (data, _, _, pitch) in enumerate(frames):
                start = i * (screen_size + gap_size)
                with self.subTest(y=y, screen=i):
                    self.assertEqual(row[start:start + screen_size],
                                     data[y * pitch:y * pitch + screen_size])
            self.assertEqual(row[screen_size:screen_size + gap_size], bytes(gap_size))


if __name__ == '__main__':
    unittest.main()
