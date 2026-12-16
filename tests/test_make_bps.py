"""Tests for tools/make_bps.py: patches made and applied on synthetic data,
the checks that refuse a wrong source or a damaged patch, and the number
encoding. No ROM is needed."""
import contextlib
import io
import random
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

import make_bps  # noqa: E402


def random_bytes(seed, size):
    return random.Random(seed).randbytes(size)


def with_patch_crc(body):
    """body followed by its CRC32, the last field of a patch."""
    return body + zlib.crc32(body).to_bytes(4, 'little')


def parse_actions(patch):
    """The kinds of a patch's actions, in order, read independently of
    make_bps.apply."""
    offset = len(make_bps.MAGIC)
    _, offset = make_bps.decode_number(patch, offset)
    _, offset = make_bps.decode_number(patch, offset)
    metadata_size, offset = make_bps.decode_number(patch, offset)
    offset += metadata_size
    kinds = []
    while offset < len(patch) - 12:
        action, offset = make_bps.decode_number(patch, offset)
        kind, length = action & 3, (action >> 2) + 1
        kinds.append(kind)
        if kind == make_bps.TARGET_READ:
            offset += length
        elif kind != make_bps.SOURCE_READ:
            _, offset = make_bps.decode_number(patch, offset)
    return kinds


class NumberTest(unittest.TestCase):
    def test_known_encodings(self):
        # Each byte past the first counts one more than its bits alone.
        cases = {
            0: b'\x80', 1: b'\x81', 127: b'\xff',
            128: b'\x00\x80', 255: b'\x7f\x80', 16511: b'\x7f\xff',
            16512: b'\x00\x00\x80',
        }
        for value, encoded in cases.items():
            with self.subTest(value=value):
                self.assertEqual(make_bps.encode_number(value), encoded)
                self.assertEqual(make_bps.decode_number(encoded, 0), (value, len(encoded)))

    def test_round_trip(self):
        values = [0, 1, 2, 126, 127, 128, 129, 16510, 16511, 16512, 16513,
                  2_113_663, 2_113_664, 4 * 1024 * 1024, 2**32 - 1, 2**40 + 12345]
        for value in values:
            encoded = make_bps.encode_number(value)
            self.assertEqual(make_bps.decode_number(b'xx' + encoded + b'yy', 2),
                             (value, 2 + len(encoded)))

    def test_negative_refused(self):
        with self.assertRaises(ValueError):
            make_bps.encode_number(-1)

    def test_truncated_number_refused(self):
        with self.assertRaises(ValueError):
            make_bps.decode_number(b'\x00\x00', 0)

    def test_signed_offsets(self):
        self.assertEqual(make_bps.encode_offset(0), make_bps.encode_number(0))
        self.assertEqual(make_bps.encode_offset(5), make_bps.encode_number(10))
        self.assertEqual(make_bps.encode_offset(-5), make_bps.encode_number(11))


class RoundTripTest(unittest.TestCase):
    def assert_round_trip(self, source, target):
        patch = make_bps.create(source, target)
        self.assertEqual(make_bps.apply(source, patch), target)
        return patch

    def test_identical(self):
        data = random_bytes(1, 100_000)
        patch = self.assert_round_trip(data, data)
        self.assertLess(len(patch), 40)
        self.assertEqual(parse_actions(patch), [make_bps.SOURCE_READ])

    def test_small_edits(self):
        source = random_bytes(2, 50_000)
        target = bytearray(source)
        for position in (0, 10, 4_000, 25_000, 49_999):
            target[position] ^= 0xFF
        patch = self.assert_round_trip(source, bytes(target))
        self.assertLess(len(patch), 100)

    def test_insertion_shifts_the_rest(self):
        source = random_bytes(3, 60_000)
        target = source[:20_000] + random_bytes(4, 300) + source[20_000:]
        patch = self.assert_round_trip(source, target)
        self.assertLess(len(patch), 400)

    def test_deletion_shifts_the_rest(self):
        source = random_bytes(5, 60_000)
        target = source[:20_000] + source[20_500:]
        patch = self.assert_round_trip(source, target)
        self.assertLess(len(patch), 60)

    def test_shifted_data_with_scattered_changes(self):
        # Code moved by an insertion, whose pointers change every few bytes:
        # the runs between them follow the last SourceCopy's shift.
        source = random_bytes(6, 40_000)
        moved = bytearray(source[10_000:])
        for position in range(0, len(moved), 7):
            moved[position] ^= 0x55
        target = source[:10_000] + b'inserted' + bytes(moved)
        patch = self.assert_round_trip(source, target)
        self.assertLess(len(patch), len(target) // 2)

    def test_moved_blocks(self):
        blocks = [random_bytes(10 + n, 5_000) for n in range(6)]
        source = b''.join(blocks)
        target = b''.join(blocks[n] for n in (4, 0, 5, 2, 1, 3))
        patch = self.assert_round_trip(source, target)
        self.assertLess(len(patch), 100)
        self.assertIn(make_bps.SOURCE_COPY, parse_actions(patch))

    def test_repeats_within_the_target(self):
        source = random_bytes(20, 1_000)
        piece = random_bytes(21, 3_000)
        target = source + piece + b'\x00' * 10_000 + piece
        patch = self.assert_round_trip(source, target)
        self.assertLess(len(patch), 3_200)
        self.assertIn(make_bps.TARGET_COPY, parse_actions(patch))

    def test_target_longer(self):
        source = random_bytes(30, 10_000)
        target = source + random_bytes(31, 5_000) + source[:3_000]
        self.assert_round_trip(source, target)

    def test_target_shorter(self):
        source = random_bytes(32, 10_000)
        self.assert_round_trip(source, source[2_000:7_000])
        self.assert_round_trip(source, source[:10])

    def test_empty(self):
        data = random_bytes(33, 1_000)
        self.assert_round_trip(b'', b'')
        self.assert_round_trip(b'', data)
        self.assert_round_trip(data, b'')

    def test_unrelated(self):
        self.assert_round_trip(random_bytes(34, 5_000), random_bytes(35, 7_000))

    def test_tiny(self):
        for source, target in ((b'a', b'b'), (b'ab', b'ab'), (b'abc', b'cab'), (b'x', b'xxxxxxxxxx')):
            self.assert_round_trip(source, target)

    def test_metadata_is_skipped(self):
        source, target = random_bytes(36, 2_000), random_bytes(37, 2_000)
        patch = make_bps.create(source, target, metadata=b'<metadata/>')
        self.assertEqual(make_bps.apply(source, patch), target)

    def test_footer(self):
        source, target = random_bytes(38, 2_000), random_bytes(39, 3_000)
        patch = make_bps.create(source, target)
        self.assertTrue(patch.startswith(b'BPS1'))
        self.assertEqual(int.from_bytes(patch[-12:-8], 'little'), zlib.crc32(source))
        self.assertEqual(int.from_bytes(patch[-8:-4], 'little'), zlib.crc32(target))
        self.assertEqual(int.from_bytes(patch[-4:], 'little'), zlib.crc32(patch[:-4]))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.source = random_bytes(40, 20_000)
        self.target = self.source[:5_000] + b'new data' + self.source[5_000:]
        self.patch = make_bps.create(self.source, self.target)

    def test_wrong_source_refused(self):
        wrong = bytearray(self.source)
        wrong[12_345] ^= 1
        with self.assertRaisesRegex(ValueError, 'Wrong source'):
            make_bps.apply(bytes(wrong), self.patch)
        with self.assertRaisesRegex(ValueError, 'Wrong source'):
            make_bps.apply(self.source[:-1], self.patch)

    def test_damaged_patch_refused(self):
        for position in (0, 6, len(self.patch) // 2, len(self.patch) - 13, len(self.patch) - 1):
            damaged = bytearray(self.patch)
            damaged[position] ^= 0x10
            with self.subTest(position=position), self.assertRaises(ValueError):
                make_bps.apply(self.source, bytes(damaged))

    def test_truncated_patch_refused(self):
        for size in (0, 4, 18, len(self.patch) - 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                make_bps.apply(self.source, self.patch[:size])

    def test_wrong_target_crc_refused(self):
        # A patch whose own CRC is right but whose target CRC is not.
        body = bytearray(self.patch[:-4])
        body[-4:] = (zlib.crc32(self.target) ^ 1).to_bytes(4, 'little')
        patch = bytes(body) + zlib.crc32(body).to_bytes(4, 'little')
        with self.assertRaisesRegex(ValueError, 'target CRC32'):
            make_bps.apply(self.source, patch)

    def test_number_too_large_refused(self):
        # A source size whose bytes never end: refused once it passes 64 bits,
        # not summed into an ever larger number.
        patch = with_patch_crc(make_bps.MAGIC + b'\x00' * 100_000 + b'\x80' * 3 + bytes(8))
        with self.assertRaisesRegex(ValueError, 'too large'):
            make_bps.apply(b'', patch)

    def test_huge_target_refused(self):
        for target_size in (2**62, 2**70):
            with self.subTest(target_size=target_size):
                body = (make_bps.MAGIC + make_bps.encode_number(len(self.source))
                        + make_bps.encode_number(target_size) + make_bps.encode_number(0)
                        + zlib.crc32(self.source).to_bytes(4, 'little') + bytes(4))
                with self.assertRaisesRegex(ValueError, 'limit'):
                    make_bps.apply(self.source, with_patch_crc(body))

    def test_short_target_copies_from_far_back_are_fast(self):
        # Many 4-byte TargetCopy actions from the start of a 4 MiB target: each
        # must cost its 4 bytes, not a copy of everything written since.
        head = random_bytes(41, 4 * 1024 * 1024)
        copies = 100_000
        target = head + head[:4] * copies
        body = bytearray(make_bps.MAGIC + make_bps.encode_number(0)
                         + make_bps.encode_number(len(target)) + make_bps.encode_number(0))
        body += make_bps.encode_action(make_bps.TARGET_READ, len(head)) + head
        # The target cursor starts at 0 and ends each copy 4 bytes further on.
        body += make_bps.encode_action(make_bps.TARGET_COPY, 4) + make_bps.encode_offset(0)
        body += (make_bps.encode_action(make_bps.TARGET_COPY, 4)
                 + make_bps.encode_offset(-4)) * (copies - 1)
        body += zlib.crc32(b'').to_bytes(4, 'little') + zlib.crc32(target).to_bytes(4, 'little')
        start = time.monotonic()
        result = make_bps.apply(b'', with_patch_crc(bytes(body)))
        elapsed = time.monotonic() - start
        self.assertEqual(result, target)
        self.assertLess(elapsed, 2)


class CommandTest(unittest.TestCase):
    def test_create_then_apply(self):
        source = random_bytes(50, 8_000)
        target = source[:3_000] + b'changed' + source[3_500:]
        with tempfile.TemporaryDirectory() as directory, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            directory = Path(directory)
            (directory / 'source.bin').write_bytes(source)
            (directory / 'target.bin').write_bytes(target)
            self.assertEqual(make_bps.main(['create', str(directory / 'source.bin'),
                                            str(directory / 'target.bin'),
                                            str(directory / 'patch.bps')]), 0)
            self.assertEqual(make_bps.main(['apply', str(directory / 'source.bin'),
                                            str(directory / 'patch.bps'),
                                            str(directory / 'out.bin')]), 0)
            self.assertEqual((directory / 'out.bin').read_bytes(), target)
            # The wrong source fails, and writes nothing.
            (directory / 'wrong.bin').write_bytes(target)
            self.assertEqual(make_bps.main(['apply', str(directory / 'wrong.bin'),
                                            str(directory / 'patch.bps'),
                                            str(directory / 'wrong-out.bin')]), 1)
            self.assertFalse((directory / 'wrong-out.bin').exists())

    def test_create_writes_no_patch_that_fails_its_check(self):
        with tempfile.TemporaryDirectory() as directory, \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(make_bps, 'apply', return_value=b'not the target'):
            directory = Path(directory)
            (directory / 'source.bin').write_bytes(random_bytes(51, 2_000))
            (directory / 'target.bin').write_bytes(random_bytes(52, 2_000))
            self.assertEqual(make_bps.main(['create', str(directory / 'source.bin'),
                                            str(directory / 'target.bin'),
                                            str(directory / 'patch.bps')]), 1)
            self.assertFalse((directory / 'patch.bps').exists())


if __name__ == '__main__':
    unittest.main()
