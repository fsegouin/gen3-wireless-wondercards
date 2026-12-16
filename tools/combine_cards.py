#!/usr/bin/env python3
"""Combine two card trees into the one the packer reads.

usage: tools/combine_cards.py <out> <first tree> <second tree>

Each tree is laid out as wc3/<Language>/<Game>/<card label>.wc3. <out> is
made afresh with a link to every card of the first tree, and to every card of
the second that no card of the first rebuilds. A card of the first tree
rebuilds a card of the second when it takes its flag ID: the rebuild must keep
that flag ID in every build both have, so a game that holds the original card
is told it has it. The rebuilt card is then left out of every build, even
those its rebuild is not made for. Two cards, one from each tree, may not
share a label.

Nothing is copied: <out> holds symbolic links to the trees' files.
"""
import os
import shutil
import struct
import sys
import unicodedata
from pathlib import Path

FLAG_ID_AT = 4      # the card's flag ID, after the file's CRC16 and padding


class CombineError(Exception):
    pass


def read_tree(root):
    """{label: {build folder: path}} of a tree, labels in Unicode NFC."""
    cards = {}
    for path in sorted(root.glob('*/*/*.wc3')):
        folder = path.parent.relative_to(root).as_posix()
        label = unicodedata.normalize('NFC', path.stem)
        cards.setdefault(label, {})[folder] = path
    if not cards:
        raise CombineError(f'{root} holds no .wc3 cards')
    return cards


def flag_ids(builds):
    """{build folder: flag ID} of a card's files."""
    return {folder: struct.unpack_from('<H', path.read_bytes(), FLAG_ID_AT)[0] for folder, path in builds.items()}


def combine(first, second):
    """{label: {build folder: path}} of the combined tree, and the second
    tree's labels left out: {label: the label of the card that rebuilds it}."""
    ours, theirs = read_tree(first), read_tree(second)
    taken = {}
    for label, builds in ours.items():
        for flag in set(flag_ids(builds).values()):
            taken.setdefault(flag, label)
    problems, rebuilt = [], {}
    for label, builds in theirs.items():
        flags = flag_ids(builds)
        rebuilds = {taken[flag] for flag in flags.values() if flag in taken}
        if not rebuilds:
            if label in ours:
                problems.append(f'  {label!r} is a card of both {first} and {second}')
            continue
        if len(rebuilds) > 1:
            problems.append(f'  {label!r} of {second} shares its flag IDs with several cards of {first}: '
                            f'{", ".join(sorted(rebuilds))}')
            continue
        rebuild = rebuilds.pop()
        mine = flag_ids(ours[rebuild])
        for folder in sorted(set(flags) & set(mine)):
            if mine[folder] != flags[folder]:
                problems.append(f'  {rebuild!r} has flag ID {mine[folder]} in {folder}, where {label!r}, which it '
                                f'rebuilds, has {flags[folder]}')
        rebuilt[label] = rebuild
    if problems:
        raise CombineError('the card trees cannot be combined:\n' + '\n'.join(problems))
    combined = dict(ours)
    combined.update((label, builds) for label, builds in theirs.items() if label not in rebuilt)
    return combined, rebuilt


def write(out, combined):
    shutil.rmtree(out, ignore_errors=True)
    for builds in combined.values():
        for folder, path in builds.items():
            link = out / folder / path.name
            link.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(path.resolve(), link)


def main(argv):
    if len(argv) != 4:
        sys.exit(__doc__.split('\n\n')[1])
    out, first, second = map(Path, argv[1:])
    try:
        combined, rebuilt = combine(first, second)
    except CombineError as error:
        sys.exit(f'combine_cards.py: {error}')
    write(out, combined)
    print(f'{out}: {len(combined)} cards, {sum(map(len, combined.values()))} files; '
          f'{len(rebuilt)} cards of {second} left out for their rebuilds')


if __name__ == '__main__':
    main(sys.argv)
