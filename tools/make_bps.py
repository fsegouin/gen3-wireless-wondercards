#!/usr/bin/env python3
"""Create and apply BPS patches.

A BPS patch is "BPS1", the source, target and metadata sizes as variable-length
numbers, the metadata, a list of actions that write the target from start to
end, then the CRC32 of the source, of the target and of the patch before this
last field, each 4 bytes little-endian. Each action is a number whose low two
bits are its kind and the rest its length minus one:

- SourceRead: the source's bytes at the same offset as the target's.
- TargetRead: the bytes that follow in the patch.
- SourceCopy: source bytes from anywhere: a signed offset moves the source
  cursor, which then moves past the bytes copied.
- TargetCopy: target bytes already written, the same way with a target
  cursor. The copy may overlap what it writes, which repeats a pattern.

  make_bps.py create SOURCE TARGET PATCH   check the patch, then write it
  make_bps.py apply SOURCE PATCH OUTPUT    apply a patch, checking its CRCs
"""
import argparse
import sys
import zlib
from pathlib import Path

MAGIC = b'BPS1'
SOURCE_READ, TARGET_READ, SOURCE_COPY, TARGET_COPY = range(4)

# Moved data is found through an index of every BLOCK-byte block of the source
# and of the target written so far, which keeps up to DEPTH positions of each
# block (the source's first, the target's latest) and takes the one whose match
# is longest. Runs shorter than BLOCK are found when they stay in place
# (SourceRead) or move by as much as the last SourceCopy did, as code after an
# insertion does. The index's memory grows with the number of distinct blocks:
# creating the sender's patch peaks at about 150 MB, 4 MiB of unrelated random
# data near 2 GB.
BLOCK = 6
DEPTH = 16

# The largest file apply makes: the GBA's 32 MiB cartridge space. A damaged or
# hostile patch can claim any size and would otherwise have apply ask for that
# much memory.
MAX_SIZE = 32 * 1024 * 1024


def encode_number(value):
    """The variable-length encoding: 7 bits a byte, low first, the last byte
    flagged by its top bit, and each further byte meaning one more than it
    would, so that every number has exactly one encoding."""
    if value < 0:
        raise ValueError(f'Cannot encode a negative number: {value}')
    out = bytearray()
    while True:
        low = value & 0x7F
        value >>= 7
        if value == 0:
            out.append(0x80 | low)
            return bytes(out)
        out.append(low)
        value -= 1


def decode_number(data, offset):
    """The number at data[offset], and the offset after it."""
    value, shift = 0, 1
    while True:
        if offset >= len(data):
            raise ValueError('The patch is truncated')
        byte = data[offset]
        offset += 1
        value += (byte & 0x7F) * shift
        if byte & 0x80:
            return value, offset
        shift <<= 7
        if shift > 1 << 64:
            raise ValueError('The patch is damaged: it holds a number too large')
        value += shift


def encode_offset(delta):
    return encode_number(abs(delta) << 1 | (delta < 0))


def encode_action(kind, length):
    return encode_number((length - 1) << 2 | kind)


def common_length(a, i, b, j):
    """How many bytes a[i:] and b[j:] have in common from their start,
    comparing growing slices, then halving into the first that differs."""
    limit = min(len(a) - i, len(b) - j)
    if limit <= 0 or a[i] != b[j]:
        return 0
    known, step = 0, 16
    while known < limit:
        n = min(step, limit - known)
        if a[i + known:i + known + n] == b[j + known:j + known + n]:
            known += n
            step *= 2
            continue
        bad = known + n
        while bad - known > 1:
            mid = (known + bad) // 2
            if a[i + known:i + mid] == b[j + known:j + mid]:
                known = mid
            else:
                bad = mid
        break
    return known


def match_cost(kind, start, length, source_cursor, target_cursor):
    """The patch bytes an action costs, its offset included: a match is worth
    taking when it is longer than this."""
    cost = len(encode_action(kind, length))
    if kind == SOURCE_COPY:
        cost += len(encode_offset(start - source_cursor))
    elif kind == TARGET_COPY:
        cost += len(encode_offset(start - target_cursor))
    return cost


def index_source(source):
    """The first DEPTH positions of each BLOCK-byte block of the source."""
    index = {}
    for position in range(len(source) - BLOCK + 1):
        starts = index.setdefault(source[position:position + BLOCK], [])
        if len(starts) < DEPTH:
            starts.append(position)
    return index


def longest_match(data, starts, target, position):
    """The start among starts whose bytes in data match the most of
    target[position:], and that length."""
    best_start, best_length = None, 0
    for start in starts:
        length = common_length(data, start, target, position)
        if length > best_length:
            best_start, best_length = start, length
    return best_start, best_length


def create(source, target, metadata=b''):
    """A BPS patch that turns source into target. At each position it takes
    the match that saves the most patch bytes, unless the best one starting a
    byte later saves more even after paying for this byte as a TargetRead; a
    byte no match saves anything on goes to a TargetRead."""
    source, target = bytes(source), bytes(target)
    patch = bytearray(MAGIC)
    patch += encode_number(len(source)) + encode_number(len(target))
    patch += encode_number(len(metadata)) + metadata

    source_index = index_source(source)
    target_index = {}         # the latest DEPTH positions of each block before `indexed`
    indexed = 0
    source_cursor = target_cursor = 0
    source_shift = 0          # source minus target position of the last SourceCopy
    literal_start = 0         # where the TargetRead waiting to be written starts

    def best_match(position):
        """(bytes saved, kind, start, length) of the best action at position,
        or None when no match saves anything."""
        candidates = [(SOURCE_READ, position, common_length(source, position, target, position))]
        shifted = position + source_shift
        if 0 <= shifted < len(source):
            candidates.append((SOURCE_COPY, shifted,
                               common_length(source, shifted, target, position)))
        block = target[position:position + BLOCK]
        for kind, data, index in ((SOURCE_COPY, source, source_index),
                                  (TARGET_COPY, target, target_index)):
            starts = index.get(block)
            if starts:
                candidates.append((kind, *longest_match(data, starts, target, position)))
        best = None
        for kind, start, length in candidates:
            if length == 0:
                continue
            saved = length - match_cost(kind, start, length, source_cursor, target_cursor)
            if saved > 0 and (best is None or saved > best[0]):
                best = (saved, kind, start, length)
        return best

    position = 0
    while position < len(target):
        while indexed < position and indexed + BLOCK <= len(target):
            starts = target_index.setdefault(target[indexed:indexed + BLOCK], [])
            starts.append(indexed)
            if len(starts) > DEPTH:
                del starts[0]
            indexed += 1

        match = best_match(position)
        if match is not None:
            later = best_match(position + 1)
            if later is not None and later[0] > match[0] + 1:
                match = None
        if match is None:
            position += 1
            continue

        _, kind, start, length = match
        if position > literal_start:
            patch += encode_action(TARGET_READ, position - literal_start)
            patch += target[literal_start:position]
        patch += encode_action(kind, length)
        if kind == SOURCE_COPY:
            patch += encode_offset(start - source_cursor)
            source_cursor = start + length
            source_shift = start - position
        elif kind == TARGET_COPY:
            patch += encode_offset(start - target_cursor)
            target_cursor = start + length
        position = literal_start = position + length

    if literal_start < len(target):
        patch += encode_action(TARGET_READ, len(target) - literal_start)
        patch += target[literal_start:]

    patch += zlib.crc32(source).to_bytes(4, 'little')
    patch += zlib.crc32(target).to_bytes(4, 'little')
    patch += zlib.crc32(patch).to_bytes(4, 'little')
    return bytes(patch)


def apply(source, patch):
    """The target a BPS patch makes from source. Raises ValueError when the
    patch is damaged, when source is not the file it was made from, or when
    the result does not have the target's CRC."""
    source, patch = bytes(source), bytes(patch)
    if len(patch) < len(MAGIC) + 15 or not patch.startswith(MAGIC):
        raise ValueError('Not a BPS patch')
    footer = len(patch) - 12
    source_crc, target_crc, patch_crc = (int.from_bytes(patch[n:n + 4], 'little')
                                         for n in range(footer, len(patch), 4))
    if zlib.crc32(patch[:-4]) != patch_crc:
        raise ValueError('The patch is damaged: its CRC32 does not match')

    offset = len(MAGIC)
    source_size, offset = decode_number(patch, offset)
    target_size, offset = decode_number(patch, offset)
    metadata_size, offset = decode_number(patch, offset)
    offset += metadata_size
    if len(source) != source_size or zlib.crc32(source) != source_crc:
        raise ValueError(f'Wrong source file: the patch needs a {source_size}-byte file '
                         f'with CRC32 {source_crc:08x}, this one has {len(source)} bytes '
                         f'and CRC32 {zlib.crc32(source):08x}')

    if target_size > MAX_SIZE:
        raise ValueError(f'The patch makes a {target_size}-byte file, more than the '
                         f'{MAX_SIZE}-byte limit')
    target = bytearray(target_size)
    written = source_cursor = target_cursor = 0
    while offset < footer:
        action, offset = decode_number(patch, offset)
        kind, length = action & 3, (action >> 2) + 1
        end = written + length
        if end > target_size:
            raise ValueError('The patch writes past the end of the target')
        if kind == SOURCE_READ:
            if end > len(source):
                raise ValueError('The patch reads past the end of the source')
            target[written:end] = source[written:end]
        elif kind == TARGET_READ:
            if offset + length > footer:
                raise ValueError('The patch is truncated')
            target[written:end] = patch[offset:offset + length]
            offset += length
        else:
            delta, offset = decode_number(patch, offset)
            delta = -(delta >> 1) if delta & 1 else delta >> 1
            if kind == SOURCE_COPY:
                source_cursor += delta
                if source_cursor < 0 or source_cursor + length > len(source):
                    raise ValueError('The patch copies from outside the source')
                target[written:end] = source[source_cursor:source_cursor + length]
                source_cursor += length
            else:
                target_cursor += delta
                if target_cursor < 0 or target_cursor >= written:
                    raise ValueError('The patch copies target bytes not yet written')
                if target_cursor + length <= written:
                    target[written:end] = target[target_cursor:target_cursor + length]
                else:
                    # Bytes being written repeat with a period of the distance back.
                    period = target[target_cursor:written]
                    target[written:end] = (period * (length // len(period) + 1))[:length]
                target_cursor += length
        written = end

    if offset != footer or written != target_size:
        raise ValueError('The patch does not write the whole target')
    if zlib.crc32(target) != target_crc:
        raise ValueError('The result does not have the target CRC32 the patch expects')
    return bytes(target)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Create and apply BPS patches.')
    commands = parser.add_subparsers(dest='command', required=True)
    create_parser = commands.add_parser('create', help='write a patch from SOURCE to TARGET, once '
                                        'applying it to SOURCE gives TARGET')
    create_parser.add_argument('source', type=Path)
    create_parser.add_argument('target', type=Path)
    create_parser.add_argument('patch', type=Path)
    apply_parser = commands.add_parser('apply', help='apply PATCH to SOURCE, writing OUTPUT')
    apply_parser.add_argument('source', type=Path)
    apply_parser.add_argument('patch', type=Path)
    apply_parser.add_argument('output', type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == 'create':
            source, target = args.source.read_bytes(), args.target.read_bytes()
            patch = create(source, target)
            if apply(source, patch) != target:
                raise ValueError(f'The patch made from {args.source} does not give {args.target}: '
                                 'nothing written')
            args.patch.write_bytes(patch)
            print(f'Wrote {args.patch}: {len(patch):,} bytes. Applied to {args.source}, '
                  f'it gives {args.target} byte for byte.')
        else:
            args.output.write_bytes(apply(args.source.read_bytes(), args.patch.read_bytes()))
            print(f'Wrote {args.output}')
    except (OSError, ValueError) as error:
        print(f'make_bps.py: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
