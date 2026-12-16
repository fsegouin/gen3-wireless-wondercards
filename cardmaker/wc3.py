"""The .wc3 file: the Wonder Card and its RAM script, as the project's packer
(tools/pack_cards.py) reads them."""

import struct

from . import text

CARD_AT = 4
RAM_SCRIPT_MAGIC = 51
RAM_SCRIPT_DATA_SIZE = 1000
NO_MAP = b'\xff\xff\xff'
CARD_TYPE_GIFT = 0
SEND_TYPE_ALLOWED_ALWAYS = 2
# (file size, card size, WonderCardMetadata.iconSpecies, RAM script CRC) and
# the card's eight text fields: title, subtitle, four body and two footer
# lines.
LAYOUTS = {False: (0x58C, 332, 0x15A, 0x1A0, [40] * 8),
           True: (0x4E4, 164, 0xB2, 0xF8, [18, 13, 20, 20, 20, 20, 20, 20])}


def crc16(data):
    """The games' CalcCRC16WithTable."""
    crc = 0x1121
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return ~crc & 0xFFFF


def card_bytes(card, japanese):
    """struct WonderCard for the card's texts in one charset."""
    _, size, _, _, fields = LAYOUTS[japanese]
    texts = card.texts[japanese]
    lines = [texts.title, texts.subtitle, *texts.body, *[''] * (4 - len(texts.body)),
             *texts.footer, *[''] * (2 - len(texts.footer))]
    out = bytearray(struct.pack('<HHIBB', card.flag_id, card.icon, card.id_number,
                                CARD_TYPE_GIFT | card.background << 2 | SEND_TYPE_ALLOWED_ALWAYS << 6, 0))
    for line, room in zip(lines, fields):
        encoded = text.encode(line, japanese)
        out += encoded + bytes((text.EOS,)) * (room - len(encoded))
    return bytes(out) + bytes(size - len(out))


def wc3_bytes(card, build, script):
    file_size, _, icon_at, script_at, _ = LAYOUTS[build.japanese]
    out = bytearray(file_size)
    body = card_bytes(card, build.japanese)
    struct.pack_into('<I', out, 0, crc16(body))
    out[CARD_AT:CARD_AT + len(body)] = body
    struct.pack_into('<H', out, icon_at, card.icon)
    ram = bytes((RAM_SCRIPT_MAGIC,)) + NO_MAP + script
    ram += bytes(RAM_SCRIPT_DATA_SIZE - len(ram))
    struct.pack_into('<I', out, script_at, crc16(ram))
    out[script_at + 4:script_at + 4 + RAM_SCRIPT_DATA_SIZE] = ram
    return bytes(out)
