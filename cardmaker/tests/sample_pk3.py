"""An invented Pokemon for the tests of exact gifts (a gift given byte for
byte from a .pk3 file): an Eevee built here field by field rather than taken
from a game, so the project holds no Pokemon file and no card of it. The
tests write it, and a card giving it, to a temporary folder.
"""

import struct

from cardmaker import pk3, text

# Eevee's base stats: HP, Attack, Defense, Speed, Sp. Atk, Sp. Def.
EEVEE_BASE_STATS = (55, 55, 50, 55, 45, 65)

# The Pokemon.
EEVEE = {
    'pid': 0x5A3C9E17,
    'trainer_id': 12345, 'secret_id': 54321,
    'nickname': 'SPARKY',                   # a nickname of its own, so FF-padded as the naming screen pads it
    'language': 2,                          # English
    'ot_name': 'CARDMKR',
    'species': 133,                         # Eevee (national and internal number)
    'held_item': 139,                       # Oran Berry
    'level': 20,
    'experience': 8000,                     # level 20 in Eevee's Medium Fast group: 20 ** 3
    'friendship': 120,
    'moves': [33, 39, 270, 28],             # Tackle, Tail Whip, Helping Hand, Sand-Attack
    'pp': [35, 30, 20, 15],
    'met_location': 101,                    # Route 1 in FireRed and LeafGreen (MAPSEC 0x65)
    'met_level': 20,
    'met_game': 4,                          # FireRed
    'ball': 4,                              # Poke Ball
    'ot_gender': 1,                         # female
    'ivs': [21, 8, 30, 15, 26, 3],          # HP, Attack, Defense, Speed, Sp. Atk, Sp. Def
    'ability': 0,
}


def _name(value, size):
    return text.name_bytes(value, False, size)


def plain(mon=EEVEE):
    """The Pokemon's 80 bytes, its blocks in G, A, E, M order, unencrypted."""
    header = struct.pack('<II', mon['pid'], mon['trainer_id'] | mon['secret_id'] << 16)
    header += _name(mon['nickname'], 10) + bytes((mon['language'], 0x02))   # 0x02: has a species
    header += _name(mon['ot_name'], 7) + bytes((0,))                         # markings
    header += bytes(4)                                                        # checksum, unused
    growth = struct.pack('<HHIBBH', mon['species'], mon['held_item'], mon['experience'], 0,
                         mon['friendship'], 0)
    attacks = struct.pack('<4H4B', *mon['moves'], *mon['pp'])
    evs = bytes(12)
    origins = mon['met_level'] | mon['met_game'] << 7 | mon['ball'] << 11 | mon['ot_gender'] << 15
    ivs = sum(iv << (5 * i) for i, iv in enumerate(mon['ivs'])) | mon['ability'] << 31
    misc = struct.pack('<BBHII', 0, mon['met_location'], origins, ivs, 0)
    return header + growth + attacks + evs + misc


def stats(mon=EEVEE):
    """HP, Attack, Defense, Speed, Sp. Atk, Sp. Def as CalculateMonStats
    works them out: no EVs, the nature (PID % 25) raising one stat by a
    tenth and lowering another."""
    level, ivs = mon['level'], mon['ivs']
    nature = mon['pid'] % 25
    raised, lowered = nature // 5, nature % 5          # in Attack, Defense, Speed, Sp. Atk, Sp. Def order
    hp = (2 * EEVEE_BASE_STATS[0] + ivs[0]) * level // 100 + level + 10
    others = []
    for i in range(5):
        value = (2 * EEVEE_BASE_STATS[i + 1] + ivs[i + 1]) * level // 100 + 5
        if raised != lowered:
            value = value * 110 // 100 if i == raised else value * 90 // 100 if i == lowered else value
        others.append(value)
    return [hp, *others]


def party_file(mon=EEVEE):
    """The 100-byte party form, encrypted: the box Pokemon, then status,
    level, mail (none), current HP and the stats."""
    hp, *others = stats(mon)
    party = struct.pack('<IBBH6H', 0, mon['level'], 0xFF, hp, hp, *others)
    return pk3.encode(plain(mon)) + party


def card(pk3_name):
    """A card description giving the Pokemon in `pk3_name`, a .pk3 file
    beside it, in every game."""
    return f'''label = "Exact Gift Test"
[card]
title = "EXACT GIFT TEST"
body = ["A POKéMON given byte for byte."]
icon = "Eevee"
flag_id = 1999
[card.japanese]
title = "テスト"
[[gift]]
pk3 = "{pk3_name}"
'''
