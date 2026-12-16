#!/usr/bin/env python3
"""Pack the .wc3 Wonder Card files into data the sender ROM links.

usage: tools/pack_cards.py <wc3 dir> <manifest> <tree>

Reads <wc3 dir>/<Language>/<Game>/<card label>.wc3 and the event manifest,
checks every file, and writes into the base tree <tree>:

  data/wondercards.s              puts the two binaries below in .rodata
  data/wondercards/index.bin      the event and variant tables
  data/wondercards/payloads.bin   every distinct card and RAM script, once
  include/wondercards.h           their layout and constants, for C

docs/development.md describes the format.
"""
import struct
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

import kiosk_font


class PackError(Exception):
    pass


def fail(where, message):
    raise PackError(f'{where}: {message}')


class Build(NamedTuple):
    folder: str      # where its cards are, under the wc3 directory
    code: str        # the four-character game code the game reports
    revision: int    # the software revision byte it reports
    japanese: bool


# A folder per language and in it one per game, with both revisions of
# FireRed and LeafGreen for English and Japanese, the only ones that have two.
LANGUAGES = [('E', 'English'), ('F', 'French'), ('D', 'German'), ('I', 'Italian'),
             ('S', 'Spanish'), ('J', 'Japanese')]


def _builds():
    builds = []
    for letter, language in LANGUAGES:
        games = [('Emerald', 'BPE', 0)]
        if letter in 'EJ':
            games += [('FireRed 1.0', 'BPR', 0), ('FireRed 1.1', 'BPR', 1),
                      ('LeafGreen 1.0', 'BPG', 0), ('LeafGreen 1.1', 'BPG', 1)]
        else:
            games += [('FireRed', 'BPR', 0), ('LeafGreen', 'BPG', 0)]
        builds += [Build(f'{language}/{game}', prefix + letter, revision, letter == 'J')
                   for game, prefix, revision in games]
    return builds


BUILDS = _builds()


class Layout(NamedTuple):
    file_size: int
    card_size: int
    icon_at: int     # WonderCardMetadata.iconSpecies
    script_at: int   # the RAM script's CRC16, then its 1000 bytes


# A .wc3 starts with the card's CRC16 (in a 32-bit word) and the card. The
# Japanese games' cards have shorter texts.
LAYOUTS = {False: Layout(0x58c, 332, 0x15a, 0x1a0), True: Layout(0x4e4, 164, 0xb2, 0xf8)}
CARD_AT = 4

# struct RamScriptData: magic, map group, map number, object, then the script,
# padded to 1000 bytes. The game sends only the script, at most 995 bytes.
RAM_SCRIPT_DATA_SIZE = 1000
RAM_SCRIPT_MAGIC = 51
NO_MAP = b'\xff\xff\xff'
RAM_SCRIPT_SIZE = 995

# The games' ValidateWonderCard limits.
CARD_TYPE_COUNT = 3
SEND_TYPE_COUNT = 3
NUM_WONDER_BGS = 8
MAX_STAMP_CARD_STAMPS = 7

# Every card sent can be passed on by whoever receives it, as the sender sets
# struct WonderCard byte 8's sendType (bits 6-7) to SEND_TYPE_ALLOWED_ALWAYS.
SEND_TYPE_ALLOWED_ALWAYS = 2

ICON_NONE = 0xffff
ICON_SPECIES_MAX = 512


def _crc_table():
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0x8408 if c & 1 else c >> 1
        table.append(c)
    return table


CRC_TABLE = _crc_table()


def crc16(data):
    """The games' CalcCRC16WithTable."""
    crc = 0x1121
    for byte in data:
        crc = (crc >> 8) ^ CRC_TABLE[(crc ^ byte) & 0xff]
    return ~crc & 0xffff


def u16(data, at):
    return data[at] | data[at + 1] << 8


def plausible_icon(icon):
    return icon == ICON_NONE or 0 < icon <= ICON_SPECIES_MAX


class Payload(NamedTuple):
    card: bytes
    script: bytes


def read_wc3(path, build):
    """What a .wc3 sends to a game of `build`: the card and the RAM script."""
    data = path.read_bytes()
    layout = LAYOUTS[build.japanese]
    if len(data) != layout.file_size:
        fail(path, f'has {len(data)} bytes; a .wc3 for {build.folder} has {layout.file_size}')

    card = bytearray(data[CARD_AT:CARD_AT + layout.card_size])
    if crc16(card) != u16(data, 0):
        fail(path, f'its card CRC16 is {u16(data, 0):#06x} but the card gives {crc16(card):#06x}')
    if u16(card, 0) == 0:
        fail(path, 'its card has flag ID 0, which the games refuse')
    for name, value, count in (('type', card[8] & 3, CARD_TYPE_COUNT),
                               ('background', card[8] >> 2 & 0xf, NUM_WONDER_BGS),
                               ('send type', card[8] >> 6, SEND_TYPE_COUNT),
                               ('stamp count', card[9], MAX_STAMP_CARD_STAMPS + 1)):
        if value >= count:
            fail(path, f'its card {name} is {value}; the games accept at most {count - 1}')

    region = data[layout.script_at:layout.script_at + 4 + RAM_SCRIPT_DATA_SIZE]
    ram = region[4:]
    if ram[0] == RAM_SCRIPT_MAGIC:
        if ram[1:4] != NO_MAP:
            fail(path, f'its RAM script header names map {ram[1]}.{ram[2]}, object {ram[3]}; '
                       'a Mystery Gift script has 255 for each')
        if crc16(ram) != u16(region, 0):
            fail(path, f'its RAM script CRC16 is {u16(region, 0):#06x} but the script gives {crc16(ram):#06x}')
        script = ram[4:4 + RAM_SCRIPT_SIZE].rstrip(b'\0')
    elif any(region):
        fail(path, f'its RAM script header starts with {ram[0]}, not the magic {RAM_SCRIPT_MAGIC}')
    else:
        script = b''

    # A card without a usable icon takes the one the save's metadata keeps.
    if not plausible_icon(u16(card, 2)) and plausible_icon(u16(data, layout.icon_at)):
        card[2:4] = data[layout.icon_at:layout.icon_at + 2]
    card[8] = card[8] & 0x3f | SEND_TYPE_ALLOWED_ALWAYS << 6
    return Payload(bytes(card), bytes(script))


NAME_SIZE = 32
CATEGORY_NAME_SIZE = 16

# What the sender's menu can show, beyond the room its fonts' widths leave
# (tools/kiosk_font.py): a marker per category fits across the top of the
# screen, and events are numbered with up to three digits.
MAX_CATEGORIES = 15
MAX_CATEGORY_EVENTS = 999


class Event(NamedTuple):
    category: str
    name: str
    label: str


class Category(NamedTuple):
    name: str        # as the manifest writes it
    first: int       # its first event
    count: int       # its events follow the first


def categories(events):
    """The menu's categories, in the order their events come."""
    found = []
    for number, event in enumerate(events):
        if found and found[-1].name == event.category:
            found[-1] = found[-1]._replace(count=found[-1].count + 1)
        else:
            found.append(Category(event.category, number, 1))
    return found


def heading(category):
    """A category's name as the menu shows it."""
    return category.upper()


def read_manifest(path):
    """The menu's events, in order. A category's events are listed together;
    the categories come in the order of their first event."""
    events = []
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        where = f'{path}:{number}'
        fields = line.split('\t')
        if len(fields) != 3:
            fail(where, 'needs three tab-separated fields: category, display name, card label')
        category, name, label = fields
        label = unicodedata.normalize('NFC', label)
        missing = ''.join(sorted({c for c in heading(category) if not kiosk_font.heading_has(c)}))
        if not category:
            fail(where, 'the category is empty')
        if missing:
            fail(where, f'category {category!r} uses {missing!r}, which the menu\'s heading font does not have')
        excess = kiosk_font.heading_width(heading(category)) - kiosk_font.heading_room()
        if excess > 0:
            fail(where, f'category {category!r} is {excess} pixels too wide for the menu\'s heading, which has '
                        f'room for {kiosk_font.heading_room()}')
        if events and events[-1].category != category and any(e.category == category for e in events):
            fail(where, f'category {category!r} has events earlier in the manifest: list them together')
        missing = ''.join(sorted({c for c in name if not kiosk_font.has(c)}))
        if not 0 < len(name) < NAME_SIZE:
            fail(where, f'display name {name!r} must be 1 to {NAME_SIZE - 1} characters')
        if missing:
            fail(where, f'display name {name!r} uses {missing!r}, which the screen\'s font does not have')
        if any(label == event.label for event in events):
            fail(where, f'card {label!r} is listed twice')
        if any(name == event.name for event in events):
            fail(where, f'display name {name!r} is used twice')
        events.append(Event(category, name, label))
    found = categories(events)
    if len(found) > MAX_CATEGORIES:
        fail(path, f'has {len(found)} categories; the menu shows at most {MAX_CATEGORIES}')
    for category in found:
        if category.count > MAX_CATEGORY_EVENTS:
            fail(path, f'category {category.name!r} has {category.count} events; '
                       f'the menu numbers at most {MAX_CATEGORY_EVENTS}')
    return events


def entries(directory):
    return sorted(p for p in directory.iterdir() if not p.name.startswith('.'))


def read_cards(wc3_dir):
    """Every card in the tree, by label: its builds and payloads, in build order."""
    folders = {build.folder for build in BUILDS}
    for language in entries(wc3_dir):
        for game in entries(language) if language.is_dir() else [language]:
            if not game.is_dir() or game.relative_to(wc3_dir).as_posix() not in folders:
                fail(game, 'is not one of the game folders the cards are built for')
    cards = {}
    for build in BUILDS:
        folder = wc3_dir / build.folder
        if not folder.is_dir():
            continue
        for path in entries(folder):
            if path.suffix != '.wc3' or not path.is_file():
                fail(path, 'is not a .wc3 file')
            label = unicodedata.normalize('NFC', path.stem)
            cards.setdefault(label, []).append((build, read_wc3(path, build)))
    return cards


def load(wc3_dir, manifest_path):
    """The manifest's events, each with its variants: [(event, [(build, payload)])]."""
    events = read_manifest(manifest_path)
    cards = read_cards(wc3_dir)
    listed = {event.label for event in events}
    problems = [f'  in {manifest_path} but not in {wc3_dir}: {event.label}'
                for event in events if event.label not in cards]
    problems += [f'  in {wc3_dir} but not in {manifest_path}: {label}'
                 for label in sorted(cards) if label not in listed]
    if problems:
        raise PackError('the manifest and the card tree disagree:\n' + '\n'.join(problems))
    # A game knows a card by its flag ID: two cards with one would each be
    # taken for the other.
    for build in BUILDS:
        holders = {}
        for label, variants in cards.items():
            for variant_build, payload in variants:
                if variant_build == build:
                    holders.setdefault(u16(payload.card, 0), []).append(label)
        problems += [f'  {build.folder}: flag ID {flag} is taken by {", ".join(map(repr, sorted(labels)))}'
                     for flag, labels in sorted(holders.items()) if len(labels) > 1]
    if problems:
        raise PackError('cards share a flag ID:\n' + '\n'.join(problems))
    for event in events:
        games = {build.code[:3] for build, _ in cards[event.label]}
        excess = kiosk_font.width(event.name) - kiosk_font.name_room(games)
        if excess > 0:
            fail(manifest_path, f'display name {event.name!r} is {excess} pixels too wide for its menu row, which '
                                f'ends with {kiosk_font.marks(games)} and has room for {kiosk_font.name_room(games)}')
    return [(event, cards[event.label]) for event in events]


CATEGORY_FORMAT = f'<HH{CATEGORY_NAME_SIZE}s'
EVENT_FORMAT = f'<HBB{NAME_SIZE}s'
VARIANT_FORMAT = '<4sBxHIIHxx'
INDEX_HEADER_FORMAT = '<HHHxx'


def pack(events):
    """The index, the payload blob and how many distinct payloads it holds."""
    blob = bytearray()
    offsets = {}

    def store(data):
        if not data:
            return 0
        if data not in offsets:
            offsets[data] = len(blob)
            blob.extend(data + bytes(-len(data) % 4))
        return offsets[data]

    found = categories([event for event, _ in events])
    category_table = b''.join(struct.pack(CATEGORY_FORMAT, category.first, category.count,
                                          heading(category.name).encode('ascii'))
                              for category in found)
    numbers = {category.name: number for number, category in enumerate(found)}
    event_table = bytearray()
    variant_table = bytearray()
    variant_count = 0
    for event, variants in events:
        event_table += struct.pack(EVENT_FORMAT, variant_count, len(variants),
                                   numbers[event.category], event.name.encode('ascii'))
        for build, payload in variants:
            variant_table += struct.pack(VARIANT_FORMAT, build.code.encode('ascii'), build.revision,
                                         len(payload.card), store(payload.card),
                                         store(payload.script), len(payload.script))
            variant_count += 1
    index = (struct.pack(INDEX_HEADER_FORMAT, len(events), variant_count, len(found))
             + category_table + event_table + variant_table)
    return index, bytes(blob), len(offsets)


ASSEMBLY = '''\
@ Generated by tools/pack_cards.py: the Wonder Card index and payloads that
@ include/wondercards.h describes.
	.section .rodata
	.align 2, 0
	.global gWonderCardIndex
gWonderCardIndex:
	.incbin "data/wondercards/index.bin"
	.align 2, 0
	.global gWonderCardData
gWonderCardData:
	.incbin "data/wondercards/payloads.bin"
'''

HEADER = '''\
/* Generated by tools/pack_cards.py from the event manifest and the .wc3 files:
   the layout of the Wonder Card index and payloads in data/wondercards.s. */
#ifndef GUARD_WONDERCARDS_H
#define GUARD_WONDERCARDS_H

#include "gba/types.h"

#define WONDERCARD_EVENT_COUNT {event_count}
#define WONDERCARD_VARIANT_COUNT {variant_count}
#define WONDERCARD_DATA_SIZE {data_size}

#define WONDERCARD_CATEGORY_COUNT {category_count}

#define WONDERCARD_NAME_SIZE {name_size}
#define WONDERCARD_CATEGORY_NAME_SIZE {category_name_size}

#define WONDERCARD_CARD_SIZE {card_size}
#define WONDERCARD_CARD_SIZE_JAPANESE {japanese_card_size}
#define WONDERCARD_SCRIPT_MAX_SIZE {script_size}

/* A group of the menu, in manifest order: its events are events[firstEvent]
   onwards. */
struct WonderCardCategory
{{
    u16 firstEvent;
    u16 eventCount;
    u8 name[WONDERCARD_CATEGORY_NAME_SIZE];  /* capitals, 0-terminated and 0-padded */
}};

/* A menu entry, in manifest order. */
struct WonderCardEvent
{{
    u16 firstVariant;   /* its first variant in variants[]; the rest follow it */
    u8 variantCount;
    u8 category;        /* its index in categories[] */
    u8 name[WONDERCARD_NAME_SIZE];  /* ASCII, 0-terminated and 0-padded */
}};

/* What an event sends to one game build. Offsets are into gWonderCardData
   and multiples of 4. */
struct WonderCardVariant
{{
    u8 gameCode[4];     /* as the game reports it, such as "BPRE"; not 0-terminated */
    u8 revision;        /* as the game reports it: 0 for 1.0, 1 for 1.1 */
    u8 padding;
    u16 cardLength;     /* WONDERCARD_CARD_SIZE, or _JAPANESE for a Japanese game */
    u32 cardOffset;
    u32 scriptOffset;   /* 0 when scriptLength is 0 */
    u16 scriptLength;   /* 0 when the card has no RAM script */
    u16 padding2;
}};

struct WonderCardIndex
{{
    u16 eventCount;     /* WONDERCARD_EVENT_COUNT */
    u16 variantCount;   /* WONDERCARD_VARIANT_COUNT */
    u16 categoryCount;  /* WONDERCARD_CATEGORY_COUNT */
    u16 padding;
    struct WonderCardCategory categories[WONDERCARD_CATEGORY_COUNT];
    struct WonderCardEvent events[WONDERCARD_EVENT_COUNT];
    struct WonderCardVariant variants[WONDERCARD_VARIANT_COUNT];
}};

/* The packer writes these layouts byte for byte: a compiler that would lay
   them out otherwise stops here. */
typedef char WonderCardCategorySizeCheck[sizeof(struct WonderCardCategory) == {category_size} ? 1 : -1];
typedef char WonderCardEventSizeCheck[sizeof(struct WonderCardEvent) == {event_size} ? 1 : -1];
typedef char WonderCardVariantSizeCheck[sizeof(struct WonderCardVariant) == {variant_size} ? 1 : -1];
typedef char WonderCardIndexSizeCheck[sizeof(struct WonderCardIndex) == {index_size} ? 1 : -1];

extern const struct WonderCardIndex gWonderCardIndex;
extern const u8 gWonderCardData[];

#endif /* GUARD_WONDERCARDS_H */
'''


def write(tree, events, index, blob):
    data = tree / 'data' / 'wondercards'
    data.mkdir(parents=True, exist_ok=True)
    (data / 'index.bin').write_bytes(index)
    (data / 'payloads.bin').write_bytes(blob)
    (tree / 'data' / 'wondercards.s').write_text(ASSEMBLY)
    (tree / 'include' / 'wondercards.h').write_text(HEADER.format(
        event_count=len(events),
        variant_count=sum(len(variants) for _, variants in events),
        data_size=len(blob),
        category_count=len(categories([event for event, _ in events])),
        name_size=NAME_SIZE,
        category_name_size=CATEGORY_NAME_SIZE,
        category_size=struct.calcsize(CATEGORY_FORMAT),
        card_size=LAYOUTS[False].card_size,
        japanese_card_size=LAYOUTS[True].card_size,
        script_size=RAM_SCRIPT_SIZE,
        event_size=struct.calcsize(EVENT_FORMAT),
        variant_size=struct.calcsize(VARIANT_FORMAT),
        index_size=len(index)))


def main(argv):
    if len(argv) != 4:
        sys.exit(__doc__.strip())
    wc3_dir, manifest, tree = map(Path, argv[1:])
    if not (tree / 'include').is_dir() or not (tree / 'data').is_dir():
        sys.exit(f'pack_cards: {tree} is not a base tree (it has no include/ and data/)')
    try:
        events = load(wc3_dir, manifest)
    except PackError as error:
        sys.exit(f'pack_cards: {error}')
    index, blob, distinct = pack(events)
    write(tree, events, index, blob)
    variants = sum(len(variants) for _, variants in events)
    print(f'pack_cards: {len(events)} events, {variants} variants, {distinct} distinct payloads, '
          f'{len(blob)} bytes of payloads, {len(index)} bytes of index')


if __name__ == '__main__':
    main(sys.argv)
