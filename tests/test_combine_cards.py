"""Tests for tools/combine_cards.py: small trees made from the cards
submodule's files, and the real trees the build combines (the card maker's
cards in build/cards/cardmaker, which `gmake cards` makes)."""
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

import combine_cards  # noqa: E402
import pack_cards  # noqa: E402

WC3_DIR = ROOT / 'external' / 'gblink-wondercards' / 'wc3'
CARDMAKER_DIR = ROOT / 'build' / 'cards' / 'cardmaker'
REGISTRY = ROOT / 'cardmaker' / 'data' / 'flag_ids.tsv'

# The GB-Link cards the card maker rebuilds, by the label of their rebuild.
REBUILT = {
    'Jirachi (WISHMKR Event)': 'WISHMKR Jirachi 2004',
    'Celebi (10 ANIV Event)': 'Across America Celebi',
    'Party of the Decade - Kanto (10 ANIV Event)': 'Party of Decade Kanto',
    'Party of the Decade - Legends (10 ANIV Event)': 'Party of Decade Legends',
    'Party of the Decade - Johto & Hoenn (10 ANIV Event)': 'Party of Decade Johto+Hoenn',
    'Deoxys (DOEL Event)': 'DOEL Deoxys 2006',
    'Deoxys (SPACE C Event)': 'SPACE C Deoxys 2006',
    'Mew (Aura Event)': 'Aura Mew 2007',
    'Mew (MYSTRY Event)': 'MYSTRY Mew 2006',
    'Metang (ROCKS Event)': 'ROCKS Metang 2005',
    'Jirachi (Pokémon Channel Event)': 'Pokémon Channel Jirachi',
    'Pokémon Box Eggs (Special Moves)': 'Pokémon Box Eggs',
    'Pikachu (Japanese Colosseum Bonus Disc)': 'Colosseum Pikachu (JP)',
    'Celebi (Japanese Colosseum Bonus Disc)': 'Ageto Celebi (JP)',
    'Ho-Oh (Colosseum Mt. Battle Prize)': 'Mt. Battle Ho-Oh',
    'Starter Egg (Random First Partner)': 'Starter Egg (Random)',
}


def with_flag_id(data, flag):
    """A .wc3's bytes with its card's flag ID changed, and its CRC with it."""
    data = bytearray(data)
    struct.pack_into('<H', data, pack_cards.CARD_AT, flag)
    data[0:2] = pack_cards.crc16(data[pack_cards.CARD_AT:pack_cards.CARD_AT + 332]).to_bytes(2, 'little')
    return bytes(data)


def flag_id(path):
    return struct.unpack_from('<H', path.read_bytes(), pack_cards.CARD_AT)[0]


class SmallTrees(unittest.TestCase):
    """A first tree and a second, each with English Emerald and FireRed cards."""

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp)
        self.first, self.second = self.temp / 'first', self.temp / 'second'
        for label in ('Master Ball', 'Reusable TMs'):
            self.put(self.second, 'English/Emerald', label, (WC3_DIR / 'English/Emerald' / f'{label}.wc3').read_bytes())
            self.put(self.second, 'English/FireRed 1.0', label,
                     (WC3_DIR / 'English/FireRed 1.0' / f'{label}.wc3').read_bytes())
        self.master_ball = flag_id(self.second / 'English/Emerald' / 'Master Ball.wc3')

    def put(self, tree, folder, label, data):
        (tree / folder).mkdir(parents=True, exist_ok=True)
        (tree / folder / f'{label}.wc3').write_bytes(data)

    def rebuild(self, label, folders, flag):
        """A card of the first tree, made from the second's Reusable TMs, with
        the flag ID."""
        for folder in folders:
            data = (self.second / folder / 'Reusable TMs.wc3').read_bytes()
            self.put(self.first, folder, label, with_flag_id(data, flag))

    def assert_fails(self, *fragments):
        with self.assertRaises(combine_cards.CombineError) as caught:
            combine_cards.combine(self.first, self.second)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))

    def test_a_rebuild_replaces_the_card_in_every_build(self):
        # Made for Emerald only, it still takes the original's place in FireRed.
        self.rebuild('New Ball', ['English/Emerald'], self.master_ball)
        combined, rebuilt = combine_cards.combine(self.first, self.second)
        self.assertEqual(rebuilt, {'Master Ball': 'New Ball'})
        self.assertEqual(set(combined), {'New Ball', 'Reusable TMs'})
        self.assertEqual(set(combined['Reusable TMs']), {'English/Emerald', 'English/FireRed 1.0'})

    def test_cards_of_both_trees_are_linked(self):
        self.rebuild('New Card', ['English/Emerald'], 2000)
        combined, rebuilt = combine_cards.combine(self.first, self.second)
        self.assertEqual(rebuilt, {})
        out = self.temp / 'out'
        combine_cards.write(out, combined)
        links = sorted(p.relative_to(out).as_posix() for p in out.glob('*/*/*.wc3'))
        self.assertEqual(links, ['English/Emerald/Master Ball.wc3', 'English/Emerald/New Card.wc3',
                                 'English/Emerald/Reusable TMs.wc3', 'English/FireRed 1.0/Master Ball.wc3',
                                 'English/FireRed 1.0/Reusable TMs.wc3'])
        self.assertTrue(all(p.is_symlink() for p in out.glob('*/*/*.wc3')))

    def test_a_rebuild_must_keep_the_flag_id_in_every_build(self):
        self.rebuild('New Ball', ['English/Emerald'], self.master_ball)
        fire_red = flag_id(self.second / 'English/FireRed 1.0' / 'Master Ball.wc3')
        self.rebuild('New Ball', ['English/FireRed 1.0'], fire_red + 1)
        self.assert_fails(f"'New Ball' has flag ID {fire_red + 1} in English/FireRed 1.0, where 'Master Ball', "
                          f'which it rebuilds, has {fire_red}')

    def test_a_label_in_both_trees(self):
        self.rebuild('Master Ball', ['English/Emerald'], 2000)
        self.assert_fails(f"'Master Ball' is a card of both {self.first} and {self.second}")

    def test_a_card_rebuilt_by_two(self):
        tms = flag_id(self.second / 'English/Emerald' / 'Reusable TMs.wc3')
        self.rebuild('New Ball', ['English/Emerald'], self.master_ball)
        self.rebuild('New TMs', ['English/FireRed 1.0'], tms)
        self.put(self.second, 'English/Emerald', 'Both',
                 with_flag_id((self.second / 'English/Emerald' / 'Master Ball.wc3').read_bytes(), self.master_ball))
        self.put(self.second, 'English/FireRed 1.0', 'Both',
                 with_flag_id((self.second / 'English/FireRed 1.0' / 'Master Ball.wc3').read_bytes(), tms))
        self.assert_fails("'Both' of", 'shares its flag IDs with several cards', 'New Ball, New TMs')

    def test_an_empty_tree(self):
        (self.first / 'English').mkdir(parents=True)
        self.assert_fails(f'{self.first} holds no .wc3 cards')


class RealTrees(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CARDMAKER_DIR.is_dir():
            raise RuntimeError(f'{CARDMAKER_DIR} is missing: run gmake cards')
        cls.combined, cls.rebuilt = combine_cards.combine(CARDMAKER_DIR, WC3_DIR)

    def test_the_card_maker_rebuilds_the_gblink_event_cards(self):
        # Each keeps its flag ID in every build both have (combine checks it),
        # so a game holding the original is told it has the card.
        self.assertEqual(self.rebuilt, REBUILT)

    def test_flag_ids_follow_the_card_makers_registry(self):
        registry = {}
        for line in REGISTRY.read_text(encoding='utf-8').splitlines()[1:]:
            flag, card = line.split('\t')
            registry[int(flag)] = card
        cardmaker = combine_cards.read_tree(CARDMAKER_DIR)
        for label, builds in self.combined.items():
            flags = set(combine_cards.flag_ids(builds).values())
            with self.subTest(label):
                if label in cardmaker:
                    # One registered ID, in every build.
                    self.assertEqual(len(flags), 1)
                    self.assertNotIn('retired', registry[flags.pop()])
                else:
                    # GB-Link's items and utilities take none the registry gives out.
                    self.assertFalse(flags & set(registry), sorted(flags & set(registry)))
        self.assertEqual(len([label for label in self.combined if label in cardmaker]),
                         len([card for card in registry.values() if not card.startswith('retired')]))


if __name__ == '__main__':
    unittest.main()
