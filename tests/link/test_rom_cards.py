"""Every card the built ROM serves, read from the ROM itself, is byte for byte
the card its source makes: the card maker's, built here from its
descriptions (not read from the build's tree), or the GB-Link repository's
file. The packer's own changes to a card (docs/development.md: the send type,
and the icon of a card without one) are applied to the source's bytes, as
pack_cards.read_wc3 applies them.

Needs build/sender.gba and its ELF (gmake). Run with `gmake link-test`.
"""
import struct
import tempfile
import unicodedata
import unittest
from pathlib import Path

from sender import ROOT, SENDER_ELF, SENDER_ROM, symbols

import combine_cards  # noqa: E402
import pack_cards  # noqa: E402
from cardmaker import builder, description  # noqa: E402

ROM_BASE = 0x08000000
GBLINK_WC3 = ROOT / 'external' / 'gblink-wondercards' / 'wc3'
MANIFEST = ROOT / 'cards' / 'events.tsv'


def rom_index():
    """[(event name, {build folder: (card, script)})] as the ROM holds them."""
    rom = SENDER_ROM.read_bytes()
    found = symbols()
    index_at = found['gWonderCardIndex'] - ROM_BASE
    blob_at = found['gWonderCardData'] - ROM_BASE
    event_count, _, category_count = struct.unpack_from(pack_cards.INDEX_HEADER_FORMAT, rom, index_at)
    events_at = (index_at + struct.calcsize(pack_cards.INDEX_HEADER_FORMAT)
                 + category_count * struct.calcsize(pack_cards.CATEGORY_FORMAT))
    event_size = struct.calcsize(pack_cards.EVENT_FORMAT)
    variants_at = events_at + event_count * event_size
    variant_size = struct.calcsize(pack_cards.VARIANT_FORMAT)
    folders = {(build.code, build.revision): build.folder for build in pack_cards.BUILDS}
    events = []
    for event in range(event_count):
        first, count, _, name = struct.unpack_from(pack_cards.EVENT_FORMAT, rom, events_at + event * event_size)
        variants = {}
        for variant in range(first, first + count):
            code, revision, card_length, card_offset, script_offset, script_length = struct.unpack_from(
                pack_cards.VARIANT_FORMAT, rom, variants_at + variant * variant_size)
            card = rom[blob_at + card_offset:blob_at + card_offset + card_length]
            script = rom[blob_at + script_offset:blob_at + script_offset + script_length] if script_length else b''
            variants[folders[code.decode('ascii'), revision]] = (card, script)
        events.append((name.rstrip(b'\0').decode('ascii'), variants))
    return events


def served(data, build):
    """What the packer makes the sender serve from a .wc3's bytes."""
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'card.wc3'
        path.write_bytes(data)
        payload = pack_cards.read_wc3(path, build)
    return payload.card, payload.script


def card_maker_cards():
    """{label: {build folder: .wc3 bytes}} of every description the card
    maker has, built now."""
    cards = {}
    for folder in ('events', 'extras'):
        for path in sorted((ROOT / 'cardmaker' / folder).glob('*.toml')):
            card = description.load(path)
            label = unicodedata.normalize('NFC', card.label)
            cards[label] = {build_folder: data for build_folder, (_, data, _) in builder.build_card(card).items()}
    return cards


@unittest.skipUnless(SENDER_ROM.is_file() and SENDER_ELF.is_file(), 'the ROM is not built: run gmake')
class RomCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom = rom_index()
        cls.manifest = pack_cards.read_manifest(MANIFEST)
        cls.card_maker = card_maker_cards()
        cls.gblink = combine_cards.read_tree(GBLINK_WC3)
        cls.builds = {build.folder: build for build in pack_cards.BUILDS}

    def test_the_rom_lists_the_manifest(self):
        self.assertEqual([name for name, _ in self.rom], [event.name for event in self.manifest])

    def test_every_served_card_is_its_sources(self):
        from_card_maker = 0
        for event, (name, variants) in zip(self.manifest, self.rom):
            with self.subTest(name):
                if event.label in self.card_maker:
                    source = self.card_maker[event.label]
                    from_card_maker += 1
                else:
                    source = {folder: path.read_bytes() for folder, path in self.gblink[event.label].items()}
                # The builds the source has, no more and no fewer, each one
                # the source's bytes as the packer serves them.
                self.assertEqual(sorted(variants), sorted(source))
                for folder, data in source.items():
                    self.assertEqual(variants[folder], served(data, self.builds[folder]), folder)
        # Every description of the card maker is in the ROM.
        self.assertEqual(from_card_maker, len(self.card_maker))


if __name__ == '__main__':
    unittest.main()
