"""Tests for tools/pack_cards.py: the round trip against the combined card
tree the build packs (build/cards/wc3, which `gmake cards` makes), the
failures against small trees made from the cards submodule's files."""
import functools
import shutil
import struct
import sys
import tempfile
import unittest
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

import pack_cards  # noqa: E402

WC3_DIR = ROOT / 'external' / 'gblink-wondercards' / 'wc3'
CARDS_DIR = ROOT / 'build' / 'cards' / 'wc3'
MANIFEST = ROOT / 'cards' / 'events.tsv'


def lookup(index, blob, event, game_code, revision):
    """The ROM's lookup, reading only the index and the payload blob: the card
    and script an event sends to a game build, or None when it has none."""
    event_count, _, category_count = struct.unpack_from(pack_cards.INDEX_HEADER_FORMAT, index, 0)
    if event >= event_count:
        return None
    events_at = (struct.calcsize(pack_cards.INDEX_HEADER_FORMAT)
                 + category_count * struct.calcsize(pack_cards.CATEGORY_FORMAT))
    event_size = struct.calcsize(pack_cards.EVENT_FORMAT)
    variants_at = events_at + event_count * event_size
    variant_size = struct.calcsize(pack_cards.VARIANT_FORMAT)
    first, count, _, _ = struct.unpack_from(pack_cards.EVENT_FORMAT, index, events_at + event * event_size)
    for variant in range(first, first + count):
        code, rev, card_length, card_offset, script_offset, script_length = struct.unpack_from(
            pack_cards.VARIANT_FORMAT, index, variants_at + variant * variant_size)
        if code == game_code and rev == revision:
            return (blob[card_offset:card_offset + card_length],
                    blob[script_offset:script_offset + script_length])
    return None


def manifest_lines():
    return [line for line in MANIFEST.read_text(encoding='utf-8').splitlines()
            if line.strip() and not line.startswith('#')]


@functools.cache
def manifest_labels():
    return [unicodedata.normalize('NFC', line.split('\t')[2]) for line in manifest_lines()]


def event_number(label):
    return manifest_labels().index(label)


class RoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CARDS_DIR.is_dir():
            raise RuntimeError(f'{CARDS_DIR} is missing: run gmake cards')
        cls.events = pack_cards.load(CARDS_DIR, MANIFEST)
        cls.index, cls.blob, cls.distinct = pack_cards.pack(cls.events)

    def test_every_file_of_the_tree_round_trips(self):
        checked = 0
        for build in pack_cards.BUILDS:
            for path in sorted((CARDS_DIR / build.folder).glob('*.wc3')):
                label = unicodedata.normalize('NFC', path.stem)
                expected = pack_cards.read_wc3(path, build)
                found = lookup(self.index, self.blob, event_number(label),
                               build.code.encode('ascii'), build.revision)
                self.assertEqual(found, (expected.card, expected.script), f'{path}')
                checked += 1
        self.assertGreater(checked, 0)
        self.assertEqual(checked, sum(len(variants) for _, variants in self.events))

    def test_payload_sizes(self):
        for _, variants in self.events:
            for build, payload in variants:
                self.assertEqual(len(payload.card), 164 if build.japanese else 332)
                self.assertLessEqual(len(payload.script), pack_cards.RAM_SCRIPT_SIZE)

    def test_not_available_for_a_build_without_a_variant(self):
        roulette = event_number('Pocket Casino (Roulette)')
        self.assertIsNotNone(lookup(self.index, self.blob, roulette, b'BPEE', 0))
        self.assertIsNone(lookup(self.index, self.blob, roulette, b'BPRE', 0))
        rival = event_number('Rename Your Rival')
        self.assertIsNotNone(lookup(self.index, self.blob, rival, b'BPGJ', 1))
        self.assertIsNone(lookup(self.index, self.blob, rival, b'BPEJ', 0))
        # Revisions only the English and Japanese games have.
        self.assertIsNone(lookup(self.index, self.blob, rival, b'BPRF', 1))
        self.assertIsNone(lookup(self.index, self.blob, len(self.events), b'BPEE', 0))

    def test_identical_payloads_are_stored_once(self):
        payloads = {data for _, variants in self.events for _, payload in variants for data in payload if data}
        self.assertEqual(self.distinct, len(payloads))
        self.assertEqual(len(self.blob), sum(len(data) + -len(data) % 4 for data in payloads))

    def test_category_table(self):
        # The categories, in the order of their first event, each with the
        # events that follow it and its name in capitals; every event points
        # back at its category.
        header = struct.calcsize(pack_cards.INDEX_HEADER_FORMAT)
        _, _, count = struct.unpack_from(pack_cards.INDEX_HEADER_FORMAT, self.index, 0)
        size = struct.calcsize(pack_cards.CATEGORY_FORMAT)
        table = [struct.unpack_from(pack_cards.CATEGORY_FORMAT, self.index, header + i * size) for i in range(count)]
        names = []
        for line in manifest_lines():
            if line.split('\t')[0] not in names:
                names.append(line.split('\t')[0])
        self.assertEqual([name.rstrip(b'\0').decode() for _, _, name in table], [n.upper() for n in names])
        self.assertEqual(table[0][0], 0)
        self.assertEqual(sum(events for _, events, _ in table), len(self.events))
        events_at = header + count * size
        event_size = struct.calcsize(pack_cards.EVENT_FORMAT)
        for number, (first, events, _) in enumerate(table):
            for event in range(first, first + events):
                self.assertEqual(struct.unpack_from(pack_cards.EVENT_FORMAT, self.index,
                                                    events_at + event * event_size)[2], number)


class Failures(unittest.TestCase):
    """A small tree, one card in one build, broken in different ways."""

    LABEL = 'Master Ball'

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp)
        self.wc3 = self.temp / 'wc3'
        (self.wc3 / 'English' / 'Emerald').mkdir(parents=True)
        self.file = self.wc3 / 'English' / 'Emerald' / f'{self.LABEL}.wc3'
        shutil.copy(WC3_DIR / 'English' / 'Emerald' / f'{self.LABEL}.wc3', self.file)
        self.manifest = self.temp / 'events.tsv'
        self.write_manifest([f'items\tMaster Ball\t{self.LABEL}'])

    def write_manifest(self, lines):
        self.manifest.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def assert_fails(self, *fragments):
        with self.assertRaises(pack_cards.PackError) as caught:
            pack_cards.load(self.wc3, self.manifest)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))

    def corrupt(self, at, value):
        data = bytearray(self.file.read_bytes())
        data[at] = value
        self.file.write_bytes(data)

    def test_the_small_tree_packs(self):
        events = pack_cards.load(self.wc3, self.manifest)
        self.assertEqual(len(events), 1)

    def test_card_missing_from_manifest(self):
        shutil.copy(WC3_DIR / 'English' / 'Emerald' / 'Reusable TMs.wc3', self.wc3 / 'English' / 'Emerald')
        self.assert_fails(f'in {self.wc3} but not in {self.manifest}: Reusable TMs')

    def test_manifest_card_missing_from_tree(self):
        self.write_manifest([f'items\tMaster Ball\t{self.LABEL}', 'utilities\tReusable TMs\tReusable TMs'])
        self.assert_fails(f'in {self.manifest} but not in {self.wc3}: Reusable TMs')

    def test_bad_card_crc(self):
        self.corrupt(pack_cards.CARD_AT + 20, self.file.read_bytes()[pack_cards.CARD_AT + 20] ^ 1)
        self.assert_fails(str(self.file), 'card CRC16')

    def test_bad_script_crc(self):
        at = pack_cards.LAYOUTS[False].script_at + 4 + 10
        self.corrupt(at, self.file.read_bytes()[at] ^ 1)
        self.assert_fails(str(self.file), 'RAM script CRC16')

    def test_bad_script_header(self):
        self.corrupt(pack_cards.LAYOUTS[False].script_at + 4, 50)
        self.assert_fails(str(self.file), 'magic')

    def test_bad_size(self):
        self.file.write_bytes(self.file.read_bytes()[:-1])
        self.assert_fails(str(self.file), '1419 bytes')

    def test_japanese_file_in_an_international_folder(self):
        japanese = WC3_DIR / 'Japanese' / 'Emerald' / f'{self.LABEL}.wc3'
        self.file.write_bytes(japanese.read_bytes())
        self.assert_fails(str(self.file), '1252 bytes')

    def test_cards_sharing_a_flag_id(self):
        # Reusable TMs, given Master Ball's flag ID.
        other = self.wc3 / 'English' / 'Emerald' / 'Reusable TMs.wc3'
        data = bytearray((WC3_DIR / 'English' / 'Emerald' / 'Reusable TMs.wc3').read_bytes())
        flag = self.file.read_bytes()[pack_cards.CARD_AT:pack_cards.CARD_AT + 2]
        data[pack_cards.CARD_AT:pack_cards.CARD_AT + 2] = flag
        data[0:2] = pack_cards.crc16(data[pack_cards.CARD_AT:pack_cards.CARD_AT + 332]).to_bytes(2, 'little')
        other.write_bytes(data)
        self.write_manifest([f'items\tMaster Ball\t{self.LABEL}', 'utilities\tReusable TMs\tReusable TMs'])
        self.assert_fails('cards share a flag ID', f'English/Emerald: flag ID {int.from_bytes(flag, "little")} is '
                          "taken by 'Master Ball', 'Reusable TMs'")

    def test_card_the_games_refuse(self):
        data = bytearray(self.file.read_bytes())
        card = data[pack_cards.CARD_AT:pack_cards.CARD_AT + 332]
        card[9] = pack_cards.MAX_STAMP_CARD_STAMPS + 1
        data[pack_cards.CARD_AT:pack_cards.CARD_AT + 332] = card
        data[0:2] = pack_cards.crc16(card).to_bytes(2, 'little')
        self.file.write_bytes(data)
        self.assert_fails(str(self.file), 'stamp count')

    def test_unknown_game_folder(self):
        (self.wc3 / 'English' / 'Ruby').mkdir()
        self.assert_fails('English/Ruby')

    def test_category_the_heading_font_lacks(self):
        self.write_manifest([f'pokémon\tMaster Ball\t{self.LABEL}'])
        self.assert_fails(f'{self.manifest}:1', "'É'", "heading font does not have")
        self.write_manifest([f'\tMaster Ball\t{self.LABEL}'])
        self.assert_fails(f'{self.manifest}:1', 'the category is empty')

    def test_category_too_wide_for_the_heading(self):
        # A heading glyph takes 16 pixels, less the 4 its first and last
        # leave clear: 11 fit the 178 between the L and R buttons.
        self.write_manifest([f'{"c" * 11}\tMaster Ball\t{self.LABEL}'])
        pack_cards.load(self.wc3, self.manifest)
        self.write_manifest([f'{"c" * 12}\tMaster Ball\t{self.LABEL}'])
        self.assert_fails(f'{self.manifest}:1', "'cccccccccccc' is 10 pixels too wide for the menu's heading",
                          'room for 178')

    def test_category_listed_in_two_places(self):
        self.write_manifest(['items\tA\tA', 'tools\tB\tB', 'items\tC\tC'])
        self.assert_fails(f'{self.manifest}:3', "'items'", 'together')

    def test_more_categories_than_the_menu_shows(self):
        self.write_manifest([f'group {number}\tE{number}\tL{number}'
                             for number in range(pack_cards.MAX_CATEGORIES + 1)])
        self.assert_fails(str(self.manifest), f'{pack_cards.MAX_CATEGORIES + 1} categories')

    def test_more_events_than_a_category_numbers(self):
        self.write_manifest([f'items\tE{number}\tL{number}'
                             for number in range(pack_cards.MAX_CATEGORY_EVENTS + 1)])
        self.assert_fails(str(self.manifest), f'{pack_cards.MAX_CATEGORY_EVENTS + 1} events')

    def test_display_name_the_font_lacks_or_too_long(self):
        self.write_manifest([f'items\tPoké Ball\t{self.LABEL}'])
        self.assert_fails(f'{self.manifest}:1', "'é'", "screen's font does not have")
        self.write_manifest([f'items\t{"i" * pack_cards.NAME_SIZE}\t{self.LABEL}'])
        self.assert_fails(f'{self.manifest}:1', f'1 to {pack_cards.NAME_SIZE - 1} characters')

    def test_display_name_too_wide_for_its_row(self):
        # W is 7 pixels wide in font.png and i 1, each with a column after
        # it. An Emerald-only event's row has room for 191 before its E: 24
        # Ws fit, and an i more is 2 pixels too many.
        self.write_manifest([f'items\t{"W" * 24}\t{self.LABEL}'])
        pack_cards.load(self.wc3, self.manifest)
        self.write_manifest([f'items\t{"W" * 24}i\t{self.LABEL}'])
        self.assert_fails(str(self.manifest), 'is 2 pixels too wide for its menu row, which ends with E',
                          'room for 191')
        # With cards for all three games, the row ends with FR LG E: room for
        # 159, 20 Ws.
        for folder in ('FireRed 1.0', 'LeafGreen 1.0'):
            (self.wc3 / 'English' / folder).mkdir()
            shutil.copy(WC3_DIR / 'English' / folder / f'{self.LABEL}.wc3', self.wc3 / 'English' / folder)
        self.write_manifest([f'items\t{"W" * 20}\t{self.LABEL}'])
        pack_cards.load(self.wc3, self.manifest)
        self.write_manifest([f'items\t{"W" * 20}ii\t{self.LABEL}'])
        self.assert_fails('is 4 pixels too wide for its menu row, which ends with FR LG E', 'room for 159')


if __name__ == '__main__':
    unittest.main()
