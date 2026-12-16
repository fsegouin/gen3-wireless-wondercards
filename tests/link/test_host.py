"""The emulator host (linkrig/host.py) on its own. Part of `gmake link-test`."""
import ctypes
import os
import unittest

from sender import SENDER_ROM, host

CYCLES = 10


def loaded_images():
    """How many libraries the process has mapped (the core is a macOS
    library, so the rig runs on macOS)."""
    return ctypes.CDLL(None)._dyld_image_count()


def setUpModule():
    if not SENDER_ROM.exists():
        raise unittest.SkipTest(f'{SENDER_ROM} is missing: run gmake')
    if not os.path.exists(host.CORE_PATH):
        raise unittest.SkipTest(f'{host.CORE_PATH} is missing: run linkrig/setup.sh')


class TestCore(unittest.TestCase):
    def cycle(self):
        core = host.Core(str(SENDER_ROM))
        try:
            core.run_frame(0)
        finally:
            core.close()

    def test_closed_cores_give_their_memory_back(self):
        # Each core maps a private copy of the core library, with its own
        # globals: closing it must unmap that copy.
        self.cycle()
        before = loaded_images()
        for _ in range(CYCLES):
            self.cycle()
        self.assertEqual(loaded_images() - before, 0, f'{CYCLES} closed cores left their libraries mapped')


if __name__ == '__main__':
    unittest.main()
