"""Where pick-ups start (linkrig/pickup.py, DELIVERYMAN), checked against the
maps of the decompiled games linkrig/setup.sh puts in linkrig/third_party:
the player stands on a floor tile, across the counter from the Mystery Gift
man. Needs no ROM. Part of `gmake link-test`."""
import json
import re
import unittest

from sender import RIG  # also puts linkrig/ on the path
import pickup

DECOMPS = RIG / 'third_party'
# Per family: the decomp, the number of metatiles in a primary tileset
# (NUM_METATILES_IN_PRIMARY, include/fieldmap.h), and the bytes and behavior
# mask of a metatile's attributes (include/global.fieldmap.h, src/fieldmap.c).
GAMES = {
    'emerald': ('pokeemerald', 512, 2, 0xFF),
    'frlg': ('pokefirered', 640, 4, 0x1FF),
}
# A map's blocks (MAPGRID_*, include/global.fieldmap.h).
METATILE_ID_MASK = 0x03FF
COLLISION_MASK, COLLISION_SHIFT = 0x0C00, 10
MB_COUNTER = 0x80  # include/constants/metatile_behaviors.h
MYSTERY_GIFT_MAN = 'CableClub_EventScript_MysteryGiftMan'


def setUpModule():
    for decomp, *_ in GAMES.values():
        if not (DECOMPS / decomp / 'data' / 'maps' / 'map_groups.json').exists():
            raise unittest.SkipTest(f'{DECOMPS / decomp} is missing: run linkrig/setup.sh')


def read_json(path):
    with open(path) as f:
        return json.load(f)


class Map:
    """A map of a decomp, found by its group and number as the game finds it."""

    def __init__(self, family, group, num):
        decomp, self.primary_count, self.attribute_size, self.behavior_mask = GAMES[family]
        self.root = DECOMPS / decomp
        groups = read_json(self.root / 'data' / 'maps' / 'map_groups.json')
        self.name = groups[groups['group_order'][group]][num]
        self.map = read_json(self.root / 'data' / 'maps' / self.name / 'map.json')
        layouts = read_json(self.root / 'data' / 'layouts' / 'layouts.json')['layouts']
        layout = next(layout for layout in layouts if layout.get('id') == self.map['layout'])
        self.width = layout['width']
        self.blocks = (self.root / layout['blockdata_filepath']).read_bytes()
        self.attributes = [self.metatile_attributes(layout['primary_tileset']),
                           self.metatile_attributes(layout['secondary_tileset'])]

    def metatile_attributes(self, tileset):
        """The metatile attributes of a tileset, through its header
        (src/data/tilesets/headers.h) and their INCBIN (metatiles.h)."""
        tilesets = self.root / 'src' / 'data' / 'tilesets'
        headers = (tilesets / 'headers.h').read_text()
        header = re.search(rf'\b{tileset} =\s*\{{(.*?)\}};', headers, re.S).group(1)
        name = re.search(r'\.metatileAttributes = (\w+)', header).group(1)
        metatiles = (tilesets / 'metatiles.h').read_text()
        path = re.search(rf'\b{name}\[\] = INCBIN_U\d+\("([^"]+)"\)', metatiles).group(1)
        return (self.root / path).read_bytes()

    def block(self, x, y):
        offset = 2 * (y * self.width + x)
        return int.from_bytes(self.blocks[offset:offset + 2], 'little')

    def collision(self, x, y):
        return (self.block(x, y) & COLLISION_MASK) >> COLLISION_SHIFT

    def behavior(self, x, y):
        metatile = self.block(x, y) & METATILE_ID_MASK
        if metatile < self.primary_count:
            attributes, index = self.attributes[0], metatile
        else:
            attributes, index = self.attributes[1], metatile - self.primary_count
        offset = index * self.attribute_size
        value = int.from_bytes(attributes[offset:offset + self.attribute_size], 'little')
        return value & self.behavior_mask


class TestDeliveryman(unittest.TestCase):
    def test_the_player_faces_the_mystery_gift_man_across_the_counter(self):
        for family, (group, num, x, y) in pickup.DELIVERYMAN.items():
            with self.subTest(family=family):
                place = Map(family, group, num)
                self.assertTrue(place.name.endswith('_PokemonCenter_2F'), place.name)
                men = [(event['x'], event['y']) for event in place.map['object_events']
                       if event['script'] == MYSTERY_GIFT_MAN]
                self.assertEqual(men, [(x, y - 2)])
                self.assertEqual(place.behavior(x, y - 1), MB_COUNTER)
                self.assertEqual(place.collision(x, y), 0)


if __name__ == '__main__':
    unittest.main()
