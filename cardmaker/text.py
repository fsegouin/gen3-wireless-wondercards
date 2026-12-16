"""The games' character sets, and how wide a text is drawn on a Wonder Card or
in a message box."""

import unicodedata

from .tables import WIDTHS

# The international games' characters (the games' character map), as a player
# types them. ¶ starts a new message box and a line break a new line.
INTERNATIONAL = {
    ' ': 0x00, 'À': 0x01, 'Á': 0x02, 'Â': 0x03, 'Ç': 0x04, 'È': 0x05, 'É': 0x06, 'Ê': 0x07, 'Ë': 0x08,
    'Ì': 0x09, 'Î': 0x0B, 'Ï': 0x0C, 'Ò': 0x0D, 'Ó': 0x0E, 'Ô': 0x0F, 'Œ': 0x10, 'Ù': 0x11, 'Ú': 0x12,
    'Û': 0x13, 'Ñ': 0x14, 'ß': 0x15, 'à': 0x16, 'á': 0x17, 'ç': 0x19, 'è': 0x1A, 'é': 0x1B, 'ê': 0x1C,
    'ë': 0x1D, 'ì': 0x1E, 'î': 0x20, 'ï': 0x21, 'ò': 0x22, 'ó': 0x23, 'ô': 0x24, 'œ': 0x25, 'ù': 0x26,
    'ú': 0x27, 'û': 0x28, 'ñ': 0x29, 'º': 0x2A, 'ª': 0x2B, '&': 0x2D, '+': 0x2E, '=': 0x35, ';': 0x36,
    '¿': 0x51, '¡': 0x52, 'Í': 0x5A, '%': 0x5B, '(': 0x5C, ')': 0x5D, 'â': 0x68, 'í': 0x6F, '<': 0x85,
    '>': 0x86, '!': 0xAB, '?': 0xAC, '.': 0xAD, '-': 0xAE, '·': 0xAF, '…': 0xB0, '“': 0xB1, '”': 0xB2,
    '‘': 0xB3, '’': 0xB4, "'": 0xB4, '♂': 0xB5, '♀': 0xB6, '¥': 0xB7, ',': 0xB8, '×': 0xB9, '/': 0xBA,
    ':': 0xF0, 'Ä': 0xF1, 'Ö': 0xF2, 'Ü': 0xF3, 'ä': 0xF4, 'ö': 0xF5, 'ü': 0xF6, '¶': 0xFB, '\n': 0xFE,
}
INTERNATIONAL.update({str(i): 0xA1 + i for i in range(10)})
INTERNATIONAL.update({chr(65 + i): 0xBB + i for i in range(26)})
INTERNATIONAL.update({chr(97 + i): 0xD5 + i for i in range(26)})

# The Japanese games' characters: kana, and the full-width marks, digits and
# letters of their fonts, for which ASCII ones may stand.
HIRAGANA = ('あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん'
            'ぁぃぅぇぉゃゅょがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽっ')
KATAKANA = ('アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン'
            'ァィゥェォャュョガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポッ')
JAPANESE = {
    '　': 0x00, ' ': 0x00, '！': 0xAB, '!': 0xAB, '？': 0xAC, '?': 0xAC, '。': 0xAD, 'ー': 0xAE,
    '-': 0xAE, '・': 0xAF, '‥': 0xB0, '『': 0xB1, '』': 0xB2, '「': 0xB3, '」': 0xB4, '♂': 0xB5,
    '♀': 0xB6, '円': 0xB7, '．': 0xB8, '.': 0xB8, '×': 0xB9, '／': 0xBA, '/': 0xBA, '：': 0xF0,
    ':': 0xF0, '¶': 0xFB, '\n': 0xFE,
}
JAPANESE.update({c: 0x01 + i for i, c in enumerate(HIRAGANA)})
JAPANESE.update({c: 0x51 + i for i, c in enumerate(KATAKANA)})
for _i in range(10):
    JAPANESE[str(_i)] = JAPANESE[chr(0xFF10 + _i)] = 0xA1 + _i
for _i in range(26):
    JAPANESE[chr(65 + _i)] = JAPANESE[chr(0xFF21 + _i)] = 0xBB + _i
    JAPANESE[chr(97 + _i)] = JAPANESE[chr(0xFF41 + _i)] = 0xD5 + _i

EOS = 0xFF
NEWLINE = 0xFE
NEW_BOX = 0xFB
PLACEHOLDER = 0xFD
# The game's placeholders, filled in when a message is shown, and the most
# characters each stands for: a name the player chose, a Pokemon's name.
PLACEHOLDERS = {'PLAYER': (0x01, 7), 'STR_VAR_1': (0x02, 10)}

# Drawing areas, in pixels (Emerald src/mystery_gift_view.c, FireRed
# src/mystery_gift_show_card.c, the games' message windows).
TITLE_WIDTH = 200
SUBTITLE_WIDTH = 160            # the card's id number is drawn from x = 166
BODY_WIDTH = 224
MESSAGE_WIDTH = {'emerald': 216, 'frlg': 208}
JAPANESE_GLYPH = 11             # 10 pixels and a pixel apart
MESSAGE_LINES = 2


class TextError(ValueError):
    pass


def encode(text, japanese, placeholders=False):
    """The game's bytes for `text`, without a terminator. {PLAYER} and
    {STR_VAR_1} stand for the game's placeholders where `placeholders`."""
    charset = JAPANESE if japanese else INTERNATIONAL
    out = bytearray()
    rest = unicodedata.normalize('NFC', text)
    while rest:
        if rest[0] == '{':
            end = rest.find('}')
            name = rest[1:end] if end > 0 else rest
            if not placeholders or name not in PLACEHOLDERS:
                allowed = ', '.join('{%s}' % p for p in PLACEHOLDERS) if placeholders else 'none here'
                raise TextError(f'unknown placeholder {{{name}}} (allowed: {allowed})')
            out += bytes((PLACEHOLDER, PLACEHOLDERS[name][0]))
            rest = rest[end + 1:]
            continue
        c = rest[0]
        if c not in charset:
            game = 'Japanese' if japanese else 'international'
            raise TextError(f'the {game} games have no character {c!r}')
        out.append(charset[c])
        rest = rest[1:]
    return bytes(out)


def width(encoded, font):
    """How many pixels an international text is drawn across, in one of
    widths.tsv's fonts. A placeholder counts as its longest name in the
    widest capital."""
    widest = max(WIDTHS[font][code] for code in range(0xBB, 0xBB + 26))
    total, i = 0, 0
    while i < len(encoded):
        if encoded[i] == PLACEHOLDER:
            total += widest * next(n for code, n in PLACEHOLDERS.values() if code == encoded[i + 1])
            i += 2
            continue
        total += WIDTHS[font][encoded[i]]
        i += 1
    return total


def japanese_width(encoded):
    total, i = 0, 0
    while i < len(encoded):
        if encoded[i] == PLACEHOLDER:
            code = encoded[i + 1]
            total += JAPANESE_GLYPH * next(n for c, n in PLACEHOLDERS.values() if c == code)
            i += 2
        else:
            total += JAPANESE_GLYPH
            i += 1
    return total


def lines(encoded):
    """The message boxes of an encoded message, each a list of lines."""
    boxes = [[]]
    line = bytearray()
    for b in encoded:
        if b in (NEWLINE, NEW_BOX):
            boxes[-1].append(bytes(line))
            line = bytearray()
            if b == NEW_BOX:
                boxes.append([])
        else:
            line.append(b)
    boxes[-1].append(bytes(line))
    return boxes


def check_message(text, japanese):
    """Encodes a message box text, or raises TextError when a line would not
    fit the box of every game it is shown in."""
    encoded = encode(text, japanese, placeholders=True)
    for box in lines(encoded):
        if len(box) > MESSAGE_LINES:
            raise TextError(f'a message box holds {MESSAGE_LINES} lines; start another with ¶')
        for line in box:
            if japanese:
                fonts = {'the Japanese games': (japanese_width(line), MESSAGE_WIDTH['frlg'])}
            else:
                fonts = {'Emerald': (width(line, 'emerald_message'), MESSAGE_WIDTH['emerald']),
                         'FireRed and LeafGreen': (width(line, 'frlg'), MESSAGE_WIDTH['frlg'])}
            for game, (drawn, room) in fonts.items():
                if drawn > room:
                    raise TextError(f'line {decode_line(line, japanese)!r} is {drawn} pixels wide in '
                                    f'{game}, {drawn - room} more than the {room} of a message box')
    return encoded


def check_card_line(text, japanese, room, limit):
    """Encodes one line of the card, or raises TextError when it has more
    than `limit` bytes or is wider than `room` pixels."""
    encoded = encode(text, japanese)
    if NEWLINE in encoded or NEW_BOX in encoded:
        raise TextError('a card line cannot hold a line break')
    if len(encoded) > limit:
        raise TextError(f'{len(encoded)} characters, {len(encoded) - limit} more than the {limit} it holds')
    if not japanese:
        for game, font in (('Emerald', 'emerald_card'), ('FireRed and LeafGreen', 'frlg')):
            drawn = width(encoded, font)
            if drawn > room:
                raise TextError(f'{drawn} pixels wide in {game}, {drawn - room} more than the {room} it has')
    return encoded


def decode_line(encoded, japanese):
    reverse = {}
    for c, b in (JAPANESE if japanese else INTERNATIONAL).items():
        reverse.setdefault(b, c)
    out = []
    i = 0
    while i < len(encoded):
        if encoded[i] == PLACEHOLDER:
            out.append('{%s}' % next(n for n, (c, _) in PLACEHOLDERS.items() if c == encoded[i + 1]))
            i += 2
            continue
        out.append(reverse.get(encoded[i], '?'))
        i += 1
    return ''.join(out)


def decode(encoded, japanese):
    """A game string up to its terminator, as text."""
    end = encoded.find(bytes((EOS,)))
    return decode_line(encoded if end < 0 else encoded[:end], japanese)


def name_bytes(text, japanese, size, padding=EOS):
    """A name field of `size` bytes: the name, its terminator if there is
    room, then `padding`."""
    encoded = encode(text, japanese)
    if len(encoded) > size:
        raise TextError(f'{text!r} has {len(encoded)} characters, {len(encoded) - size} more than the {size} it holds')
    if len(encoded) < size:
        encoded += bytes((EOS,))
    return encoded + bytes((padding,)) * (size - len(encoded))
