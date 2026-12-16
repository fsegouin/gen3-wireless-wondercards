"""Read and edit Generation III Pokemon save files (128 KB flash images).

Layout, checksums and offsets follow the pret decompilations
(include/save.h, src/save.c, include/global.h, src/util.c).
"""

import struct

SECTOR_SIZE = 0x1000
SECTOR_DATA_SIZE = 3968
SECTOR_SIGNATURE = 0x08012025
SECTORS_PER_SLOT = 14
NUM_SLOTS = 2
SAVEBLOCK1_SECTORS = range(1, 5)  # SECTOR_ID_SAVEBLOCK1_START .. END

# Offsets inside SaveBlock1 (include/global.h), the Mystery Gift enable flag
# and FLAG_SYS_POKEMON_GET, which puts POKEMON in the START menu
# (include/constants/flags.h), by ROM game code.
_FRLG = {"flags": 0x0EE0, "mystery_gift": 0x3120, "ram_script": 0x361C, "mystery_gift_flag": 0x800 + 0x39,
         "pokemon_get_flag": 0x800 + 0x28}
_EMERALD = {"flags": 0x1270, "mystery_gift": 0x322C, "ram_script": 0x3728, "mystery_gift_flag": 0x860 + 0x7B,
            "pokemon_get_flag": 0x860 + 0x0}
GAMES = {"BPRE": ("FireRed", _FRLG), "BPGE": ("LeafGreen", _FRLG), "BPEE": ("Emerald", _EMERALD)}

# More of the same, for reading the party and the bag and for doing to the
# save what receiving a WONDER CARD does. SaveBlock1: party, bag pockets
# (offset, slots), vars, continueGameWarp, money, coins. SaveBlock2:
# encryptionKey, the e-Reader trainer, Emerald's Battle Frontier points. Flags and vars: what ClearMysteryGiftFlags and
# ClearMysteryGiftVars (src/event_data.c) clear.
_FRLG.update({
    "family": "frlg",
    "party_count": 0x0034, "party": 0x0038, "vars": 0x1000, "continue_game_warp": 0x000C,
    "pockets": {"items": (0x0310, 42), "key_items": (0x03B8, 30), "poke_balls": (0x0430, 13),
                "tm_hm": (0x0464, 58), "berries": (0x054C, 43)},
    "encryption_key": 0x0F20, "ereader_trainer": 0x04A0,
    "money": 0x0290, "coins": 0x0294, "battle_points": None,
    "mystery_gift_done": 0x3D8, "mystery_gift_flags": range(0x3D8, 0x3E8),
    "mystery_gift_vars": (*range(0x40B5, 0x40BD), 0x4024),
})
_EMERALD.update({
    "family": "emerald",
    "party_count": 0x0234, "party": 0x0238, "vars": 0x139C, "continue_game_warp": 0x000C,
    "pockets": {"items": (0x0560, 30), "key_items": (0x05D8, 30), "poke_balls": (0x0650, 16),
                "tm_hm": (0x0690, 64), "berries": (0x0790, 46)},
    "encryption_key": 0x00AC, "ereader_trainer": 0x0BEC,
    "money": 0x0490, "coins": 0x0494, "battle_points": 0x0EB8,
    "mystery_gift_done": 0x1E4, "mystery_gift_flags": range(0x1E4, 0x1F4),
    "mystery_gift_vars": tuple(range(0x40DD, 0x40E5)),
})
# Japanese Emerald (BPEJ). There is no decompilation of it: these come from
# the ROM, by finding the English build's functions in it (same code with
# literals and branches left out) and reading their literals. SaveBlock1 and
# SaveBlock2 hold everything at the English offsets (GetFlagPointer,
# GetVarPointer, SavePlayerParty, SetBagItemsPointers,
# ApplyNewEncryptionKeyToAllEncryptedData, TakeFrontierBattlePoints,
# ClearSavedWonderCardAndRelated, ClearRamScript, GetSavedRamScriptIfValid,
# InitRamScript_NoObjectEvent, GetSetPokedexFlag, ClearMysteryGiftFlags,
# ClearMysteryGiftVars, EnableMysteryGift all match with the same literals and
# immediates), except inside struct MysteryGiftSave, at the same 0x322C but
# 0x1E8 bytes long (ClearMysteryGift fills 0x7A words) because the Japanese
# WONDER NEWS and WONDER CARD hold shorter text: news 0xE0 bytes, card 0xA4
# (GetSavedWonderCard returns +0xE8 and ClearSavedWonderCard clears 0x29
# words from its CRC at +0xE4), card metadata CRC at +0x18C
# (ClearSavedWonderCardMetadata), trainer ids at +0x1C0
# (ClearSavedTrainerIds). A Japanese .wc3 is 1252 bytes with its RAM script
# at 0xF8. check_layout.py confirms them: when the game itself discards a
# card put in the save this way, it clears exactly these ranges.
_EMERALD_JP = dict(_EMERALD, language="Japanese", inputs="emerald_jp",
                   card_crc=0xE4, card=0xE8, card_size=0xA4,
                   card_metadata_crc=0x18C, card_metadata=0x190, trainer_ids=0x1C0,
                   wc3_size=1252, wc3_ram_script=0xF8)
_FRLG.update({"language": "English", "inputs": "frlg"})
_EMERALD.update({"language": "English", "inputs": "emerald"})
GAMES["BPEJ"] = ("Emerald", _EMERALD_JP)
VARS_START = 0x4000
SAVEBLOCK2_SECTOR = 0
# SaveBlock2 (same in all three games): playerName, playerGender,
# specialSaveWarpFlags, playerTrainerId, the Pokedex's owned and seen flags
# (struct Pokedex at 0x18).
PLAYER_NAME = 0x00
PLAYER_GENDER = 0x08
SPECIAL_SAVE_WARP_FLAGS = 0x09
CONTINUE_GAME_WARP = 1 << 0
PLAYER_TRAINER_ID = 0x0A
POKEDEX_OWNED = 0x18 + 0x10
POKEDEX_SEEN = 0x18 + 0x44
EREADER_TRAINER_SIZE = 0xBC   # sizeof(struct BattleTowerEReaderTrainer)
# A .wc3 file: card CRC (u32), card, card metadata CRC, card metadata, ...,
# then at 0x1A0 the RAM script CRC (u32) and its data.
WC3_SIZE = 0x58C
WC3_RAM_SCRIPT = 0x1A0
# Versions (include/constants/global.h)
VERSIONS = {"BPRE": 4, "BPGE": 5, "BPEE": 3, "BPEJ": 3}
# The language byte of a Pokemon (include/constants/global.h)
LANGUAGE_JAPANESE = 1

PARTY_SIZE = 6
POKEMON_SIZE = 100
# GetSubstruct (src/pokemon.c): for personality % 24, where substructures
# 0 (growth), 1 (attacks), 2 (EVs and contest), 3 (misc) sit.
_SUBSTRUCT_POSITIONS = [
    (0, 1, 2, 3), (0, 1, 3, 2), (0, 2, 1, 3), (0, 3, 1, 2), (0, 2, 3, 1), (0, 3, 2, 1),
    (1, 0, 2, 3), (1, 0, 3, 2), (2, 0, 1, 3), (3, 0, 1, 2), (2, 0, 3, 1), (3, 0, 2, 1),
    (1, 2, 0, 3), (1, 3, 0, 2), (2, 1, 0, 3), (3, 1, 0, 2), (2, 3, 0, 1), (3, 2, 0, 1),
    (1, 2, 3, 0), (1, 3, 2, 0), (2, 1, 3, 0), (3, 1, 2, 0), (2, 3, 1, 0), (3, 2, 1, 0),
]
# The English games' characters (charmap.txt) that names use.
_CHARS = {0x00: " ", 0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xB8: ",", 0xBA: "/"}
_CHARS.update({0xA1 + i: str(i) for i in range(10)})
_CHARS.update({0xBB + i: chr(ord("A") + i) for i in range(26)})
_CHARS.update({0xD5 + i: chr(ord("a") + i) for i in range(26)})
# The Japanese games' characters: kana from 0x01 (charmap.txt), and the same
# digits, letters and punctuation as full-width characters, as PKHeX shows them.
_CHARS_JP = {0x00: "\u3000", 0xAB: "！", 0xAC: "？", 0xAD: "。", 0xAE: "ー", 0xBA: "／"}
_CHARS_JP.update({0x01 + i: c for i, c in enumerate(
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
    "ぁぃぅぇぉゃゅょがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽっ"
    "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン"
    "ァィゥェォャュョガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポッ")})
_CHARS_JP.update({0xA1 + i: chr(0xFF10 + i) for i in range(10)})
_CHARS_JP.update({0xBB + i: chr(0xFF21 + i) for i in range(26)})
_CHARS_JP.update({0xD5 + i: chr(0xFF41 + i) for i in range(26)})

# struct MysteryGiftSave: newsCrc, news (WonderNews, 0x1BC bytes), cardCrc, card
CARD_CRC_OFFSET = 4 + 0x1BC
CARD_OFFSET = CARD_CRC_OFFSET + 4
CARD_SIZE = 0x14C            # sizeof(struct WonderCard), padding included
# struct RamScriptData: magic, mapGroup, mapNum, objectId, script[995]. The
# game's compiler rounds struct sizes up to a multiple of 4, so its sizeof,
# which the game's CRC16 covers, is 1000.
RAM_SCRIPT_DATA_SIZE = 1000
RAM_SCRIPT_LENGTH = 995
RAM_SCRIPT_MAGIC = 51
# struct MysteryGiftSave after the card: cardMetadataCrc, cardMetadata
# (iconSpecies at 6), questionnaireWords, newsMetadata, trainerIds[2][5].
CARD_METADATA_CRC_OFFSET = CARD_OFFSET + CARD_SIZE
CARD_METADATA_OFFSET = CARD_METADATA_CRC_OFFSET + 4
CARD_METADATA_SIZE = 0x24
TRAINER_IDS_OFFSET = 0x344
TRAINER_IDS_SIZE = 40


def game_layout(rom_path):
    """Return (game name, SaveBlock1 layout) for the ROM's game code."""
    with open(rom_path, "rb") as f:
        f.seek(0xAC)
        code = f.read(4).decode("ascii", "replace")
    if code not in GAMES:
        raise ValueError(f"{rom_path}: unsupported game code {code!r}")
    return GAMES[code]


def _crc16_table():
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
        table.append(crc)
    return table


_CRC16_TABLE = _crc16_table()


def crc16(data):
    """CalcCRC16WithTable (src/util.c)."""
    crc = 0x1121
    for byte in data:
        crc = (crc >> 8) ^ _CRC16_TABLE[(crc ^ byte) & 0xFF]
    return ~crc & 0xFFFF


def sector_checksum(data):
    """CalculateChecksum (src/save.c). The game sums only the block's own
    size, but it zeroes the rest of the sector, so summing all of it is the same."""
    total = sum(struct.unpack_from(f"<{SECTOR_DATA_SIZE // 4}I", data)) & 0xFFFFFFFF
    return ((total >> 16) + total) & 0xFFFF


class Save:
    def __init__(self, data):
        if len(data) < NUM_SLOTS * SECTORS_PER_SLOT * SECTOR_SIZE:
            raise ValueError("save file is too small")
        self.data = bytearray(data)
        self.sectors = self._active_slot()

    def _sector(self, index):
        base = index * SECTOR_SIZE
        sector_id, checksum, signature, counter = struct.unpack_from("<HHII", self.data, base + 0xFF4)
        return base, sector_id, checksum, signature, counter

    def _active_slot(self):
        """Map sector id to its offset in the newest slot whose sectors are all
        valid, as the game picks it when loading (GetSaveValidStatus)."""
        best = None
        for slot in range(NUM_SLOTS):
            sectors, counters = {}, set()
            for i in range(SECTORS_PER_SLOT):
                base, sector_id, checksum, signature, counter = self._sector(slot * SECTORS_PER_SLOT + i)
                if signature != SECTOR_SIGNATURE or sector_id >= SECTORS_PER_SLOT:
                    break
                if sector_checksum(self.data[base:base + SECTOR_DATA_SIZE]) != checksum:
                    break
                sectors[sector_id] = base
                counters.add(counter)
            if len(sectors) == SECTORS_PER_SLOT and len(counters) == 1:
                counter = counters.pop()
                if best is None or counter > best[0]:
                    best = (counter, sectors)
        if best is None:
            raise ValueError("no valid save slot")
        return best[1]

    def saveblock1(self):
        return b"".join(bytes(self.data[self.sectors[i]:self.sectors[i] + SECTOR_DATA_SIZE])
                        for i in SAVEBLOCK1_SECTORS)

    def write_saveblock1(self, block):
        for n, sector_id in enumerate(SAVEBLOCK1_SECTORS):
            base = self.sectors[sector_id]
            chunk = block[n * SECTOR_DATA_SIZE:(n + 1) * SECTOR_DATA_SIZE]
            self.data[base:base + SECTOR_DATA_SIZE] = chunk
            struct.pack_into("<H", self.data, base + 0xFF6, sector_checksum(chunk))

    def saveblock2(self):
        base = self.sectors[SAVEBLOCK2_SECTOR]
        return bytes(self.data[base:base + SECTOR_DATA_SIZE])

    def write_saveblock2(self, block):
        base = self.sectors[SAVEBLOCK2_SECTOR]
        self.data[base:base + SECTOR_DATA_SIZE] = block
        struct.pack_into("<H", self.data, base + 0xFF6, sector_checksum(block))

    def counter(self):
        """The active slot's save counter, which each save increments."""
        return self._sector(self.sectors[SAVEBLOCK2_SECTOR] // SECTOR_SIZE)[4]


def flag_is_set(block, layout, flag):
    return bool(block[layout["flags"] + flag // 8] & (1 << (flag % 8)))


def set_flag(block, layout, flag):
    block = bytearray(block)
    block[layout["flags"] + flag // 8] |= 1 << (flag % 8)
    return bytes(block)


def card_layout(layout):
    """(card CRC, card, card size, card metadata CRC, card metadata, trainer
    ids) offsets in struct MysteryGiftSave for a game, and its .wc3 size and
    RAM script offset."""
    return (layout.get("card_crc", CARD_CRC_OFFSET), layout.get("card", CARD_OFFSET),
            layout.get("card_size", CARD_SIZE), layout.get("card_metadata_crc", CARD_METADATA_CRC_OFFSET),
            layout.get("card_metadata", CARD_METADATA_OFFSET), layout.get("trainer_ids", TRAINER_IDS_OFFSET),
            layout.get("wc3_size", WC3_SIZE), layout.get("wc3_ram_script", WC3_RAM_SCRIPT))


def mystery_gift_data(block, layout):
    """Return (card CRC, card, RAM script CRC, RAM script data) from SaveBlock1."""
    mg = layout["mystery_gift"]
    crc_at, card_at, size = card_layout(layout)[:3]
    card_crc, = struct.unpack_from("<I", block, mg + crc_at)
    card = block[mg + card_at:mg + card_at + size]
    rs = layout["ram_script"]
    script_crc, = struct.unpack_from("<I", block, rs)
    script = block[rs + 4:rs + 4 + RAM_SCRIPT_DATA_SIZE]
    return card_crc, card, script_crc, script


def clear_flag(block, layout, flag):
    block = bytearray(block)
    block[layout["flags"] + flag // 8] &= ~(1 << (flag % 8)) & 0xFF
    return bytes(block)


def get_var(block, layout, var):
    return struct.unpack_from("<H", block, layout["vars"] + 2 * (var - VARS_START))[0]


def set_var(block, layout, var, value):
    block = bytearray(block)
    struct.pack_into("<H", block, layout["vars"] + 2 * (var - VARS_START), value)
    return bytes(block)


def decode_text(data, japanese=False):
    """A name in the games' text, up to its terminator; a character outside
    the letters, digits and punctuation (and in Japanese the kana) shows as
    {XX}."""
    chars = _CHARS_JP if japanese else _CHARS
    out = []
    for byte in data:
        if byte == 0xFF:
            break
        out.append(chars.get(byte, f"{{{byte:02X}}}"))
    return "".join(out)


def player_trainer_id(block2):
    return struct.unpack_from("<I", block2, PLAYER_TRAINER_ID)[0]


def player_name(block2, japanese=False):
    return decode_text(block2[PLAYER_NAME:PLAYER_NAME + 8], japanese)


def player_gender(block2):
    return block2[PLAYER_GENDER]


def money(block, block2, layout):
    """Money and coins (SaveBlock1, XORed with SaveBlock2's encryptionKey, the
    coins with its low half) and Emerald's Battle Frontier points (None in
    FireRed and LeafGreen)."""
    key = struct.unpack_from("<I", block2, layout["encryption_key"])[0]
    cash = struct.unpack_from("<I", block, layout["money"])[0] ^ key
    coins = struct.unpack_from("<H", block, layout["coins"])[0] ^ (key & 0xFFFF)
    points = None
    if layout["battle_points"] is not None:
        points = struct.unpack_from("<H", block2, layout["battle_points"])[0]
    return {"money": cash, "coins": coins, "battle_points": points}


def pokedex_flags(block2, national_number):
    """(seen, owned) for a National Pokedex number."""
    byte, bit = (national_number - 1) // 8, (national_number - 1) % 8
    return (bool(block2[POKEDEX_SEEN + byte] & (1 << bit)),
            bool(block2[POKEDEX_OWNED + byte] & (1 << bit)))


def decode_pokemon(data):
    """The fields of a party Pokemon (struct Pokemon, include/pokemon.h), its
    substructures decrypted and put in order."""
    personality, ot_id = struct.unpack_from("<II", data, 0)
    japanese = data[0x12] == LANGUAGE_JAPANESE
    key = personality ^ ot_id
    secure = b"".join(struct.pack("<I", word ^ key) for word in struct.unpack_from("<12I", data, 0x20))
    checksum = sum(struct.unpack("<24H", secure)) & 0xFFFF
    positions = _SUBSTRUCT_POSITIONS[personality % 24]
    growth, attacks, _, misc = (secure[12 * positions[t]:12 * positions[t] + 12] for t in range(4))
    species, held_item, experience = struct.unpack_from("<HHI", growth, 0)
    friendship = growth[9]
    moves = list(struct.unpack_from("<4H", attacks, 0))
    met_location = misc[1]
    origin, = struct.unpack_from("<H", misc, 2)
    iv_egg_ability, ribbons = struct.unpack_from("<II", misc, 4)
    return {
        "personality": personality,
        "ot_id": ot_id & 0xFFFF,
        "secret_id": ot_id >> 16,
        "nickname": decode_text(data[0x08:0x12], japanese),
        "language": data[0x12],
        "egg_flag_box": bool(data[0x13] & 0x04),
        "ot_name": decode_text(data[0x14:0x1B], japanese),
        "checksum_ok": checksum == struct.unpack_from("<H", data, 0x1C)[0],
        "species": species,
        "held_item": held_item,
        "experience": experience,
        "friendship": friendship,
        "moves": moves,
        "met_location": met_location,
        "met_level": origin & 0x7F,
        "met_game": (origin >> 7) & 0xF,
        "ball": (origin >> 11) & 0xF,
        "ot_gender": origin >> 15,
        "ivs": iv_egg_ability & 0x3FFFFFFF,
        "egg": bool(iv_egg_ability >> 30 & 1),
        "ability_num": iv_egg_ability >> 31,
        "ribbons": ribbons & 0x7FFFFFFF,
        "fateful": bool(ribbons >> 31),
        "level": data[0x54],
    }


def party(block, layout):
    """The decoded party Pokemon in SaveBlock1."""
    count = block[layout["party_count"]]
    base = layout["party"]
    return [decode_pokemon(block[base + i * POKEMON_SIZE:base + (i + 1) * POKEMON_SIZE])
            for i in range(min(count, PARTY_SIZE))]


def bag(block, block2, layout):
    """{pocket: [(item, quantity), ...]} of the bag's filled slots. The game
    keeps quantities XORed with the low half of SaveBlock2's encryptionKey."""
    key = struct.unpack_from("<I", block2, layout["encryption_key"])[0] & 0xFFFF
    pockets = {}
    for name, (offset, slots) in layout["pockets"].items():
        items = []
        for i in range(slots):
            item, quantity = struct.unpack_from("<HH", block, offset + 4 * i)
            if item:
                items.append((item, quantity ^ key))
        pockets[name] = items
    return pockets


def receive_wc3(save, layout, wc3):
    """Put a .wc3 file's WONDER CARD and RAM script in the save as a wireless
    receive does: SaveWonderCard (ClearSavedWonderCardAndRelated, then the
    card, its CRC and the metadata's iconSpecies; src/mystery_gift.c) and
    InitRamScript_NoObjectEvent (src/script.c). Returns the card."""
    crc_at, card_at, size, meta_crc_at, meta_at, ids_at, wc3_size, wc3_script = card_layout(layout)
    if len(wc3) != wc3_size:
        raise ValueError(f"a .wc3 for this game has {wc3_size} bytes, this one {len(wc3)}")
    card = wc3[4:4 + size]
    if crc16(card) != struct.unpack_from("<H", wc3, 0)[0]:
        raise ValueError("the .wc3's card does not match its CRC16")
    script = wc3[wc3_script + 4:wc3_script + 4 + RAM_SCRIPT_DATA_SIZE]

    block = bytearray(save.saveblock1())
    mg = layout["mystery_gift"]
    # ClearSavedWonderCard, ClearSavedWonderCardMetadata, ClearSavedTrainerIds
    block[mg + crc_at:mg + card_at + size] = bytes(4 + size)
    block[mg + meta_crc_at:mg + meta_at + CARD_METADATA_SIZE] = bytes(4 + CARD_METADATA_SIZE)
    block[mg + ids_at:mg + ids_at + TRAINER_IDS_SIZE] = bytes(TRAINER_IDS_SIZE)
    # ClearRamScript
    rs = layout["ram_script"]
    block[rs:rs + 4 + RAM_SCRIPT_DATA_SIZE] = bytes(4 + RAM_SCRIPT_DATA_SIZE)
    block = bytes(block)
    # ClearMysteryGiftFlags, ClearMysteryGiftVars
    for flag in layout["mystery_gift_flags"]:
        block = clear_flag(block, layout, flag)
    for var in layout["mystery_gift_vars"]:
        block = set_var(block, layout, var, 0)
    block = bytearray(block)
    # the card, its CRC, and iconSpecies copied into the metadata
    block[mg + card_at:mg + card_at + size] = card
    struct.pack_into("<I", block, mg + crc_at, crc16(card))
    block[mg + meta_at + 6:mg + meta_at + 8] = card[2:4]
    # the RAM script: header for no map or object, the script, its CRC16
    if script[0] == RAM_SCRIPT_MAGIC:
        data = bytes([RAM_SCRIPT_MAGIC, 0xFF, 0xFF, 0xFF]) + script[4:4 + RAM_SCRIPT_LENGTH]
        data += bytes(RAM_SCRIPT_DATA_SIZE - len(data))
        block[rs + 4:rs + 4 + RAM_SCRIPT_DATA_SIZE] = data
        struct.pack_into("<I", block, rs, crc16(data))
    save.write_saveblock1(bytes(block))

    # ClearEReaderTrainer
    block2 = bytearray(save.saveblock2())
    er = layout["ereader_trainer"]
    block2[er:er + EREADER_TRAINER_SIZE] = bytes(EREADER_TRAINER_SIZE)
    save.write_saveblock2(bytes(block2))
    return bytes(card)


def set_continue_warp(save, layout, map_group, map_num, x, y):
    """Make the game, when continued, warp the player to (x, y) of a map, as
    it does after saving in a link room: SaveBlock1.continueGameWarp (struct
    WarpData: mapGroup, mapNum, warpId, x, y; warpId -1 for a position) and
    CONTINUE_GAME_WARP in SaveBlock2.specialSaveWarpFlags (src/load_save.c)."""
    block = bytearray(save.saveblock1())
    struct.pack_into("<bbbxhh", block, layout["continue_game_warp"], map_group, map_num, -1, x, y)
    save.write_saveblock1(bytes(block))
    block2 = bytearray(save.saveblock2())
    block2[SPECIAL_SAVE_WARP_FLAGS] |= CONTINUE_GAME_WARP
    save.write_saveblock2(bytes(block2))
