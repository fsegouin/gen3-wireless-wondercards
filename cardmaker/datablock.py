"""The data block asm/giftmon.s reads (its layout is documented there), for
one card in one build, and the routine's parts that data needs."""

import struct

from . import tables, text
from .description import CALL_RULES, DAYCARE_LOCATION, RIBBONS, RECEIVING, CardError, MAIL_AUTHOR_SIZE
from .roms import LANGUAGES, VERSIONS

LANGUAGE_NUMBERS = dict(LANGUAGES.values())
JAPANESE_EGG_NAME = 'タマゴ'
NICKNAME_SIZE = 10
OT_NAME_SIZE = 7
EVENT_LOCATION = 255
# The Day Care's map section, where an Egg it makes is met: Route 117 in
# Emerald, Four Island in FireRed and LeafGreen (PKHeX HatchLocationRSE and
# HatchLocationFRLG).
DAYCARE_MAPSECS = {'emerald': 32, 'frlg': 146}
ITEM_GANLON_BERRY, ITEM_SALAC_BERRY = 169, 170
UNOWN = 201
# MYSTRY Mew (PKHeX MystryMew): the seed whose Mew were not given but its
# second, and the place of that one.
MYSTRY_RELEASED_SEED, MYSTRY_RELEASED_PLACE = 0x6065, 2

# MON_DATA_* fields (include/constants/pokemon.h, the same in both games).
NICKNAME, LANGUAGE, OT_NAME, HELD_ITEM, FRIENDSHIP = 2, 3, 7, 12, 32
MET_LOCATION, MET_LEVEL, MET_GAME, POKEBALL, IS_EGG, OT_GENDER, FATEFUL = 35, 36, 37, 38, 45, 49, 80

HEADER_SIZE = 16                # then a byte per gift: its offset / 2
GIFT_POKEDEX, GIFT_MOVES, GIFT_EXACT, GIFT_MAIL = 1, 2, 4, 8
END, COMMON_NEXT = 0xFF, 0xFE
VALUE_REGISTER, VALUE_BY_REGISTER, VALUE_PICK = 0, 1, 2
POST_KEEPS = {'D3': 2, 'S3': 3, 'S7': 1, 'SG15': 4}
FEATURE_POSTS = {1: 'F_POST_BIT7_INVERTED', 2: 'F_POST_DIV3', 3: 'F_POST_BIT3', 4: 'F_POST_BIT15'}
# Per PKHeX method, the routine's parts (asm/giftmon.s): its method, its
# PID, and the calls before the PID and between the PID and the IVs.
METHODS = {
    'game': (('F_GAME',), 0, 0),
    'DayCare': (('F_GAME', 'F_PID_DAYCARE'), 0, 0),
    'BACD_R': (('F_GBA',), 0, 0),
    'BACD_R_A': (('F_GBA', 'F_PID_ANTI_ADD'), 0, 0),
    'BACD_U': (('F_GBA', 'F_SEED32'), 0, 0),
    'BACD_U_AX': (('F_GBA', 'F_SEED32', 'F_PID_ANTI_XOR'), 0, 0),
    'BACD_RBCD': (('F_GBA', 'F_BERRY_FIX', 'F_PID_SHINY'), 0, 0),
    'BACD_M': (('F_GBA', 'F_MYSTRY', 'F_PID_ANTI_ADD', 'F_CALLS'), 0, 0),
    'BACD_TA': (('F_GBA', 'F_PID_ANTI_ADD', 'F_CALLS'), 2, 0),          # the table's two calls, then BACD_R_A
    'Method_2': (('F_GBA', 'F_SEED32', 'F_PID_LOW_FIRST', 'F_CALLS'), 0, 1),   # a VBlank's call between
    'Channel': (('F_CHANNEL', 'F_GAMECUBE'), 0, 0),
    'CXD': (('F_CXD', 'F_GAMECUBE'), 0, 0),
    'Method_1': (('F_FIXED',), 0, 0),
    'Method_4': (('F_FIXED',), 0, 0),
}
# choice = "table": the table's two calls pick the gift, then BACD_R_A, or the
# shiny PID for Pichu's shiny entries (BACD_TS).
TABLE_FEATURES = ('F_GBA', 'F_TABLE', 'F_PID_ANTI_ADD', 'F_PID_SHINY')
LCG_MUL, LCG_ADD = 0x41C64E6D, 0x6073


def stored_pid_ivs(method, seed):
    """The PID and the IVs (packed as the game keeps them) that Method 1 or 4
    makes from a seed: the PID from calls 1 (low half) and 2, the IVs from
    call 3 and call 4 (Method 1) or 5 (Method 4)."""
    calls = []
    for _ in range(5):
        seed = (seed * LCG_MUL + LCG_ADD) & 0xFFFFFFFF
        calls.append(seed >> 16)
    second = calls[4] if method == 'Method_4' else calls[3]
    return calls[1] << 16 | calls[0], (calls[2] & 0x7FFF) | (second & 0x7FFF) << 15


def gift_language(gift, build):
    return build.language if gift.language == RECEIVING else gift.language


def _name_bytes(path, where, value, japanese, size, padding):
    try:
        return text.name_bytes(value, japanese, size, padding)
    except text.TextError as error:
        raise CardError(f'{path}: {where}: {error}')


def _trimmed(name):
    """A name up to its terminator, if it has one."""
    end = name.find(text.EOS)
    return name if end < 0 else name[:end + 1]


def _resolve(path, where, rule, language):
    """A Rule's value for a gift language, where it is one per language."""
    if rule.kind != 'language':
        return rule
    if language not in rule.value:
        raise CardError(f'{path}: {where}: has no entry for {language}, a language this card is built for '
                        '(add one, or leave the language out of `languages`)')
    return type(rule)('fixed', value=rule.value[language])


class _Fields:
    """A gift's SetMonData fields, and what the routine needs for them."""

    def __init__(self):
        self.records = []
        self.features = set()

    def literal(self, field, payload):
        self.records.append(bytes((field, len(payload))) + payload)

    def rule(self, field, rule, encode, size):
        """`rule`'s value(s), each `size` bytes once encoded."""
        if rule.kind == 'fixed':
            self.literal(field, encode(rule.value))
        elif rule.kind == 'pick':
            self.features.add('F_VALUE_PICK')
            table = bytes((len(rule.values), sum(rule.weights), *rule.weights))
            entries = b''.join(encode(v) for v in rule.values)
            self._typed(field, bytes((VALUE_PICK, size)) + table + entries)
        elif rule.kind == 'call':
            register, _ = CALL_RULES[rule.by]
            self.by_register(field, register, [encode(v) for v in rule.values], size)

    def by_register(self, field, register, entries, size):
        if size == 1 and entries == [b'\x00', b'\x01']:
            self._typed(field, bytes((VALUE_REGISTER, register)))
        else:
            self.features.add('F_VALUE_BY_REGISTER')
            self._typed(field, bytes((VALUE_BY_REGISTER, register, size, 0)) + b''.join(entries))

    def _typed(self, field, payload):
        self.records.append(bytes((field, 0x80 | len(payload))) + payload)


def _recipe_fields(card, gift, number, build):
    path = card.path
    where = f'gift {number}'
    language = gift_language(gift, build)
    japanese = language == 'Japanese'
    # A GameCube gift's Japanese names are padded with zeros, as the GameCube writes them.
    padding = 0x00 if gift.method == 'CXD' and japanese else text.EOS
    fields = _Fields()

    if gift.trainer_name is not None:
        rule = _resolve(path, f'{where}.trainer.name', gift.trainer_name, language)
        fields.rule(OT_NAME, rule, lambda v: _name_bytes(path, f'{where}.trainer.name', v, japanese,
                                                         OT_NAME_SIZE, padding), OT_NAME_SIZE)
    if gift.trainer_gender is not None:
        fields.rule(OT_GENDER, gift.trainer_gender, lambda v: bytes((v,)), 1)
    if LANGUAGE_NUMBERS[language] != build.language_number:
        fields.literal(LANGUAGE, bytes((LANGUAGE_NUMBERS[language],)))
    # SetMonData copies all ten bytes of a nickname. A species name (or an
    # Egg's) stops at its terminator, and what follows it in the data block
    # fills the rest, as the stack's leftovers do when the game names a
    # Pokemon itself. A nickname of the card's own is padded as the naming
    # screen pads it.
    if gift.egg:
        nickname = _trimmed(text.name_bytes(JAPANESE_EGG_NAME, True, NICKNAME_SIZE))
    elif gift.nickname is not None:
        rule = _resolve(path, f'{where}.nickname', gift.nickname, language)
        nickname = _name_bytes(path, f'{where}.nickname', rule.value, japanese, NICKNAME_SIZE, padding)
    elif padding != text.EOS:
        nickname = _name_bytes(path, f'{where}.species', gift.species.names[language], japanese,
                               NICKNAME_SIZE, padding)
    elif gift.species.names[language] != gift.species.names[build.language]:
        nickname = _trimmed(_name_bytes(path, f'{where}.species', gift.species.names[language], japanese,
                                        NICKNAME_SIZE, padding))
    else:
        nickname = None                     # the game's own name for it is the one
    if nickname is not None:
        fields.literal(NICKNAME, nickname)
    if gift.held_item is not None:
        fields.rule(HELD_ITEM, gift.held_item, lambda v: struct.pack('<H', v), 2)
    met_location = gift.met_location
    if met_location == DAYCARE_LOCATION:
        met_location = DAYCARE_MAPSECS[build.family]
    fields.literal(MET_LOCATION, bytes((met_location,)))
    if gift.met_level != gift.level:
        fields.literal(MET_LEVEL, bytes((gift.met_level,)))
    if gift.origin != RECEIVING:
        fields.literal(MET_GAME, bytes((VERSIONS[gift.origin],)))
    if gift.ball != 4:
        fields.literal(POKEBALL, bytes((gift.ball,)))
    if gift.fateful:
        fields.literal(FATEFUL, b'\x01')
    for ribbon in gift.ribbons:
        fields.literal(RIBBONS[ribbon], b'\x01')
    if gift.egg:
        fields.literal(IS_EGG, b'\x01')
        fields.literal(FRIENDSHIP, bytes((gift.species.hatch_cycles,)))
    if gift.method == 'Channel':
        # PKHeX ChannelJirachi: registers 0 to 2 are the berry, the game and
        # the OT's gender bits.
        fields.by_register(HELD_ITEM, 0, [struct.pack('<H', ITEM_GANLON_BERRY),
                                          struct.pack('<H', ITEM_SALAC_BERRY)], 2)
        fields.by_register(MET_GAME, 1, [bytes((VERSIONS['Sapphire'],)), bytes((VERSIONS['Ruby'],))], 1)
        fields.by_register(OT_GENDER, 2, [b'\x00', b'\x01'], 1)
    return fields


def _mail_bytes(card, gift, number, build):
    """struct Mail for a gift's Mail: words, the author's name (a Japanese
    one is 0xFF-filled, as the Japanese games write it; the international
    games show a name shorter than six as Japanese), the author's trainer id,
    the holder's species (SpeciesToMailSpecies: itself, but for Unown) and
    the mail item; then the 2 bytes by which agbcc pads the struct to 36."""
    if gift.species.national == UNOWN:
        raise CardError(f'{card.path}: gift {number}.mail: an Unown\'s Mail keeps its form, which the card '
                        'maker does not work out')
    japanese = gift_language(gift, build) == 'Japanese'
    author = _name_bytes(card.path, f'gift {number}.mail.author', gift.mail.author, japanese, MAIL_AUTHOR_SIZE,
                         text.EOS)
    return (struct.pack('<9H', *gift.mail.words) + author
            + struct.pack('<IHH2x', gift.mail.author_id, gift.species.internal, gift.held_item.value))


def build(card, build):
    """(data.inc text, the routine's F_ symbols) for `card` in `build`."""
    features = set()
    recipes = [g for g in card.gifts if not g.exact]
    gift_fields = {}
    for number, gift in enumerate(card.gifts, 1):
        if not gift.exact:
            gift_fields[number] = _recipe_fields(card, gift, number, build)
            features |= gift_fields[number].features

    # Fields every recipe gift has, byte for byte, are listed once.
    common = []
    if recipes:
        lists = list(gift_fields.values())
        for record in lists[0].records:
            if all(record in other.records for other in lists[1:]):
                common.append(record)
        if len(lists) == 1:
            common = []

    first = recipes[0] if recipes else None
    method_features, before, between = METHODS[first.method] if first else ((), 0, 0)
    if card.choice == 'table':
        method_features, before = TABLE_FEATURES, 0
    calls = {}
    for gift in recipes:
        for rule in (gift.held_item, gift.trainer_name, gift.trainer_gender):
            if rule is not None and rule.kind == 'call':
                call, _ = CALL_RULES[rule.by]
                calls[call] = POST_KEEPS[rule.by]
    after = max(calls) + 1 if calls else 0
    keeps = [calls.get(i, 0) for i in range(2)]

    trainer_id = secret_id = ids = 0
    if first is None:
        pass
    elif first.trainer_id == 'player':
        features.add('F_OT_PLAYER')
    elif isinstance(first.trainer_id, tuple):
        low, high = first.trainer_id
        trainer_id, secret_id, ids = low, first.secret_id, high - low + 1
        if ids > 0xFFFF:
            raise CardError(f'{card.path}: gift 1.trainer.id: a range holds at most 65535 ids')
        features.add('F_OT_RANDOM')
    else:
        trainer_id, secret_id = first.trainer_id, first.secret_id
    features.update(method_features)
    features.update(FEATURE_POSTS[k] for k in keeps if k)
    if any(g.exact for g in card.gifts):
        features.add('F_EXACT')
    if len(card.gifts) > 1 and card.choice != 'table':
        features.add('F_RANDOM_GIFT' if card.choice == 'random' else 'F_CHOOSE')

    # The gifts: species, level, flags, then moves or the exact Pokemon, then fields.
    gifts = []
    for number, gift in enumerate(card.gifts, 1):
        if gift.exact:
            flags = GIFT_EXACT | (0 if gift.egg else GIFT_POKEDEX)
            gifts.append(struct.pack('<HBB', gift.species.internal, 0, flags) + gift.exact)
            continue
        flags = 0 if gift.egg else GIFT_POKEDEX
        body = b''
        if gift.seed is not None:
            body += struct.pack('<II', *stored_pid_ivs(gift.method, gift.seed))
        # Moves CreateMon gives anyway are left to it, to keep the card small.
        if gift.moves and gift.moves != tables.initial_moves(gift.species, gift.level, build.family):
            features.add('F_MOVES')
            flags |= GIFT_MOVES
            body += struct.pack('<4H', *(gift.moves + [0] * (4 - len(gift.moves))))
        if gift.mail is not None:
            features.add('F_MAIL')
            flags |= GIFT_MAIL
            body += _mail_bytes(card, gift, number, build)
        own = [r for r in gift_fields[number].records if r not in common]
        gifts.append(struct.pack('<HBB', gift.species.internal, gift.level, flags) + body
                     + b''.join(own) + bytes((COMMON_NEXT if common else END,)))

    # Lay out: header, gift offsets, the table (the pick table or the MYSTRY
    # seeds), common fields, gifts.
    if 'F_MYSTRY' in features and 'F_RANDOM_GIFT' in features:
        raise CardError(f'{card.path}: MYSTRY seeds make one Pokemon: give the card one gift')
    header_size = HEADER_SIZE + len(gifts)
    blob = bytearray()
    table_at = 0
    if 'F_RANDOM_GIFT' in features:
        weights = [g.weight for g in card.gifts]
        table_at = header_size
        blob += bytes((len(weights), sum(weights), *weights))
    if 'F_MYSTRY' in features:
        if (header_size + len(blob)) % 2:
            blob.append(0)                  # the seeds are read as halfwords
        table_at = header_size + len(blob)
        blob += struct.pack('<HBB', MYSTRY_RELEASED_SEED, MYSTRY_RELEASED_PLACE, len(tables.MYSTRY_SEEDS))
        blob += b''.join(struct.pack('<H', s) for s in tables.MYSTRY_SEEDS)
    common_at = header_size + len(blob)
    blob += b''.join(common) + bytes((END,))
    at = header_size + len(blob)
    offsets = []
    for record in gifts:
        if at % 2:
            blob.append(0)
            at += 1
        # A gift this far (past 510 bytes) makes the script longer than a
        # card holds, which the script's size check reports with its size.
        offsets.append(at // 2 & 0xFF)
        blob += record
        at += len(record)
    header = struct.pack('<BBHHBBHHHBB', len(gifts), after, table_at, common_at, before, between,
                         trainer_id, secret_id, ids, keeps[0], keeps[1])
    data = header + bytes(offsets) + bytes(blob)
    lines = ['    .byte ' + ', '.join(f'0x{b:02x}' for b in data[i:i + 16]) for i in range(0, len(data), 16)]
    return '\n'.join(lines) + '\n', features
