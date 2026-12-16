"""The emulated screens side by side, as record.py films them, and a live
window that shows them while a run goes (--watch on scenario.py and
pickup.py).

The window is ffplay (it comes with ffmpeg), fed the screens as raw RGB565
frames on its standard input. By default the run is held to the GBA's own
speed so a person can follow it; with fast, the emulators run as fast as
they can and the window shows about one frame in every 1/60 s of wall time.
Closing the window does not stop the run: it goes on without the window, at
full speed, and still reports its checks.
"""

import shutil
import subprocess
import sys
import time

WIDTH, HEIGHT = 240, 160
GAP = 4                    # black pixels between two screens, at the GBA's scale
MAX_WINDOW_WIDTH = 1280    # the window's scale is the largest that fits in this
MAX_SCALE = 4
BLANK = (bytes(2 * WIDTH * HEIGHT), WIDTH, HEIGHT, 2 * WIDTH)


def width(count):
    """Width in pixels of count screens side by side."""
    return count * WIDTH + (count - 1) * GAP


def side_by_side(cores):
    """The cores' last frames side by side, GAP black pixels apart, as rows
    of little endian RGB565 pixels; black for a core that has drawn nothing
    yet."""
    gap = bytes(2 * GAP)
    frames = [core.frame or BLANK for core in cores]
    return b"".join(gap.join(data[y * pitch:y * pitch + 2 * WIDTH] for data, _, _, pitch in frames)
                    for y in range(HEIGHT))


def add_options(parser):
    """Add --watch and --fast to an entry point's argument parser."""
    parser.add_argument("--watch", action="store_true",
                        help="show the screens in a live window during the run (needs ffplay)")
    parser.add_argument("--fast", action="store_true",
                        help="with --watch, run as fast as the emulators go instead of at the GBA's speed")


def check_options(parser, args):
    """Exit with a usage error for --fast without --watch, or --watch without
    ffplay, before the run starts."""
    if args.fast and not args.watch:
        parser.error("--fast goes with --watch")
    if args.watch and shutil.which("ffplay") is None:
        parser.error("--watch needs ffplay, which comes with ffmpeg: brew install ffmpeg")


def ffplay(size, fps, title):
    """The command that shows raw frames of size (width, height) from its
    standard input in a window, scaled up with nearest neighbour sampling,
    and exits when they end."""
    scale = max(1, min(MAX_SCALE, MAX_WINDOW_WIDTH // size[0]))
    return ["ffplay", "-hide_banner", "-loglevel", "error", "-window_title", title,
            "-fflags", "nobuffer", "-autoexit",
            "-f", "rawvideo", "-pixel_format", "rgb565le", "-video_size", f"{size[0]}x{size[1]}",
            "-framerate", repr(fps), "-vf", f"scale=iw*{scale}:ih*{scale}:flags=neighbor", "-"]


class Viewer:
    """A live window on the cores' screens. Pass show as host.run's on_frame,
    and close it when the run ends. player replaces the ffplay command (it
    gets the frames on its standard input)."""

    def __init__(self, cores, title, fast=False, player=None):
        self.cores = cores
        fps, _ = cores[0].av_info()
        self.period = 1 / fps
        self.fast = fast
        self.due = 0.0
        self.player = subprocess.Popen(player or ffplay((width(len(cores)), HEIGHT), fps, title),
                                       stdin=subprocess.PIPE)

    def show(self):
        """Send the frame the cores just drew, at the GBA's speed or, fast,
        when it is time for the window's next one."""
        if self.player is None:
            return
        now = time.monotonic()
        if self.fast:
            if now < self.due:
                return
            self.due = now + self.period
        else:
            if now < self.due:
                time.sleep(self.due - now)
            self.due = max(self.due, now) + self.period
        try:
            self.player.stdin.write(side_by_side(self.cores))
            self.player.stdin.flush()
        except BrokenPipeError:
            print("the window was closed: the run goes on without it", file=sys.stderr)
            self._stop()

    def close(self):
        """Let the window show what it was sent, then wait for it to exit."""
        if self.player is not None:
            self._stop()

    def _stop(self):
        player, self.player = self.player, None
        try:
            player.stdin.close()
        except BrokenPipeError:
            pass
        try:
            player.wait(timeout=10)
        except subprocess.TimeoutExpired:
            player.kill()
            player.wait()
