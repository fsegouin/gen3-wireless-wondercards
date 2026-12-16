"""Generation III Pokemon files (.pk3): the 80 bytes the games keep in a box,
or those and the 20 of a party Pokemon. The 48 bytes of data after the
header are four 12-byte blocks. The games keep them shuffled by the PID and
encrypted with PID ^ OT id; a decrypted file keeps them in order, unencrypted.
Files come both ways, so a file is read whichever way its checksum fits."""

import struct

BOX_SIZE = 80
PARTY_SIZE = 100
ORDERS = ['GAEM', 'GAME', 'GEAM', 'GEMA', 'GMAE', 'GMEA', 'AGEM', 'AGME', 'AEGM', 'AEMG', 'AMGE', 'AMEG',
          'EGAM', 'EGMA', 'EAGM', 'EAMG', 'EMGA', 'EMAG', 'MGAE', 'MGEA', 'MAGE', 'MAEG', 'MEGA', 'MEAG']


class Pk3Error(ValueError):
    pass


def _crypt(data, key):
    return b''.join(struct.pack('<I', struct.unpack_from('<I', data, i)[0] ^ key) for i in range(0, len(data), 4))


def checksum(blocks):
    return sum(struct.unpack('<24H', blocks)) & 0xFFFF


def _unshuffle(data, pid):
    order = ORDERS[pid % 24]
    return b''.join(data[order.index(block) * 12:][:12] for block in 'GAEM')


def _shuffle(blocks, pid):
    order = ORDERS[pid % 24]
    return b''.join(blocks['GAEM'.index(block) * 12:][:12] for block in order)


def decode(raw):
    """(plain, encrypted) 80-byte forms of a .pk3's box Pokemon: `plain` with
    the blocks in G, A, E, M order and unencrypted, `encrypted` as the game
    keeps it. Raises Pk3Error when neither reading fits the checksum."""
    if len(raw) not in (BOX_SIZE, PARTY_SIZE):
        raise Pk3Error(f'{len(raw)} bytes; a .pk3 has {BOX_SIZE} or {PARTY_SIZE}')
    raw = bytes(raw[:BOX_SIZE])
    pid, otid = struct.unpack_from('<II', raw)
    stored = struct.unpack_from('<H', raw, 28)[0]
    if pid == 0 and otid == 0 and not any(raw[32:]):
        raise Pk3Error('the file is empty')
    header, data = raw[:32], raw[32:]
    # A decrypted file (as PKHeX writes them) has its blocks in G, A, E, M
    # order; the game's form has them shuffled, then encrypted.
    readings = []
    for blocks in (data, _unshuffle(_crypt(data, pid ^ otid), pid)):
        if checksum(blocks) == stored:
            readings.append(blocks)
    if not readings:
        raise Pk3Error('its checksum fits neither the encrypted nor the decrypted reading')
    if len(readings) == 2 and readings[0] != readings[1]:
        raise Pk3Error('its checksum fits both the encrypted and the decrypted reading, so it is unclear which it is')
    blocks = readings[0]
    plain = header + blocks
    encrypted = header + _crypt(_shuffle(blocks, pid), pid ^ otid)
    return plain, encrypted


def encode(plain):
    """The game's form of an 80-byte plain box Pokemon, its checksum set."""
    pid, otid = struct.unpack_from('<II', plain)
    blocks = plain[32:80]
    header = bytearray(plain[:32])
    struct.pack_into('<H', header, 28, checksum(blocks))
    return bytes(header) + _crypt(_shuffle(blocks, pid), pid ^ otid)


def fields(plain):
    """What a plain box Pokemon holds, by name."""
    pid, otid = struct.unpack_from('<II', plain)
    g, a, e, m = (plain[32 + 12 * i:44 + 12 * i] for i in range(4))
    species, item, exp = struct.unpack_from('<HHI', g)
    moves = list(struct.unpack_from('<4H', a))
    origins, ivs, ribbons = struct.unpack_from('<HII', m, 2)
    return {
        'pid': pid, 'trainer_id': otid & 0xFFFF, 'secret_id': otid >> 16,
        'nickname': plain[8:18], 'language': plain[18], 'egg_name': bool(plain[19] & 4),
        'ot_name': plain[20:27],
        'species': species, 'held_item': item, 'experience': exp, 'friendship': g[9],
        'moves': moves, 'met_location': m[1],
        'met_level': origins & 0x7F, 'met_game': (origins >> 7) & 0xF, 'ball': (origins >> 11) & 0xF,
        'ot_gender': origins >> 15,
        'ivs': [(ivs >> (5 * i)) & 31 for i in range(6)], 'egg': bool(ivs & (1 << 30)),
        'ability': ivs >> 31, 'ribbons': ribbons & 0x7FFFFFFF, 'fateful': bool(ribbons >> 31),
    }
