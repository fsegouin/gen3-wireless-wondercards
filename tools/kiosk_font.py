#!/usr/bin/env python3
"""The sender's two fonts, and the room its screens give the texts the
manifest supplies.

usage: tools/kiosk_font.py <tree>

Reads overlay/graphics/kiosk/font.png and heading.png and writes, in <tree>:

  include/kiosk_font.h     the room the screens give text, for C
  include/kiosk_glyphs.h   the glyphs, for kiosk_screen.c, which draws them

The card packer measures names with the same functions, so a name it accepts
is one the screen has room for.

font.png is the proportional font: 16 x 6 cells of 8x12 pixels for ASCII 32
to 127. In a cell, colour 2 is ink, colour 1 the glyph's width and colour 0
outside it; a cell with no colour 1 or 2 is a character the font does not
have. Rows 0-8 hold capitals (row 8 is the baseline), rows 9-10 descenders;
row 11 stays empty for the shadow. A glyph advances by its width plus one
column, which its shadow may use.

heading.png is the heading font: 16 x 4 cells of 8x8 pixels for ASCII 32 to
95, the glyph in each cell's top left 5x7 pixels. A heading draws each glyph
with its pixels doubled in a 16x16 cell, three pixels in and one down, with
an edge one pixel wide all round.
"""
import functools
import struct
import sys
import zlib
from pathlib import Path
from typing import NamedTuple

GRAPHICS = Path(__file__).resolve().parent.parent / 'overlay' / 'graphics' / 'kiosk'

FIRST_CHAR = 32
CHAR_COUNT = 96
CELL_WIDTH, CELL_HEIGHT = 8, 12
GLYPH_ROWS = 11
OUTSIDE, INSIDE, INK = 0, 1, 2

HEADING_CHAR_COUNT = 64
HEADING_CELL = 16          # a heading glyph's advance and height
HEADING_INK_LEFT = 3       # a doubled glyph's first column in its cell
HEADING_GLYPH = (5, 7)     # the glyph's pixels in heading.png

# The room the screens give text, in pixels from the screen's left edge. Text
# keeps 2 clear pixels from anything beside it, its shadow counted.
TEXT_GAP = 2
SHADOW = 1

# A menu row: the event's name from LIST_NAME_X, then the codes of the games
# it is for, each at its own column so they line up down the list.
LIST_NAME_X = 24
MARKS = (('BPR', 'FR', 186), ('BPG', 'LG', 202), ('BPE', 'E', 218))

# A heading is centred on the screen, from HEADING_LEFT up to but not
# including HEADING_RIGHT; the L and R button icons sit 4 pixels outside.
HEADING_LEFT, HEADING_RIGHT = 31, 209


def read_png(path):
    """(width, height, rows of colour indices) of an indexed or grey,
    non-interlaced PNG of up to 8 bits a pixel."""
    data = path.read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, idat = 8, b''
    while pos < len(data):
        length, kind = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b'IHDR':
            width, height, depth, colour_type, _, _, interlace = struct.unpack('>IIBBBBB', body)
        elif kind == b'IDAT':
            idat += body
    if colour_type not in (0, 3) or interlace or depth > 8:
        raise ValueError(f'{path}: must be an indexed or grey, non-interlaced PNG of up to 8 bits a pixel')
    raw = zlib.decompress(idat)
    stride = (width * depth + 7) // 8
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(height):
        kind, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            a = line[i - 1] if i else 0
            b, c = prev[i], prev[i - 1] if i else 0
            if kind == 1:
                line[i] = (line[i] + a) & 0xFF
            elif kind == 2:
                line[i] = (line[i] + b) & 0xFF
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        prev = line
        mask = (1 << depth) - 1
        rows.append([(line[x * depth // 8] >> (8 - depth - x * depth % 8)) & mask for x in range(width)])
    return width, height, rows


class Glyph(NamedTuple):
    width: int
    rows: tuple     # GLYPH_ROWS bit masks, bit x for column x


@functools.cache
def glyphs():
    """The proportional font's glyphs, by character."""
    path = GRAPHICS / 'font.png'
    width, height, pixels = read_png(path)
    if (width, height) != (16 * CELL_WIDTH, CHAR_COUNT // 16 * CELL_HEIGHT):
        raise ValueError(f'{path}: must be {16 * CELL_WIDTH}x{CHAR_COUNT // 16 * CELL_HEIGHT}')
    found = {}
    for i in range(CHAR_COUNT):
        cx, cy = i % 16 * CELL_WIDTH, i // 16 * CELL_HEIGHT
        cell = [row[cx:cx + CELL_WIDTH] for row in pixels[cy:cy + CELL_HEIGHT]]
        columns = [x for x in range(CELL_WIDTH) if any(row[x] != OUTSIDE for row in cell)]
        if not columns:
            continue
        glyph_width = len(columns)
        if columns != list(range(glyph_width)) or glyph_width == CELL_WIDTH or INK in cell[-1]:
            raise ValueError(f'{path}: the cell of {chr(FIRST_CHAR + i)!r} must start at its left edge, be at '
                             f'most {CELL_WIDTH - 1} pixels wide and leave its last row empty')
        found[chr(FIRST_CHAR + i)] = Glyph(glyph_width, tuple(
            sum(1 << x for x in range(glyph_width) if cell[y][x] == INK) for y in range(GLYPH_ROWS)))
    return found


def has(char):
    return char in glyphs()


def width(text):
    """The pixels text inks, from its first column to its last glyph's last,
    the shadow not counted. Every character must be one the font has."""
    if not text:
        return 0
    return sum(glyphs()[c].width + 1 for c in text) - 1


@functools.cache
def heading_glyphs():
    """The heading font's glyphs, by character: 16 rows of 16-bit masks, bit x
    for column x of the cell, the glyph doubled as headings draw it."""
    path = GRAPHICS / 'heading.png'
    width, height, pixels = read_png(path)
    if (width, height) != (16 * 8, HEADING_CHAR_COUNT // 16 * 8):
        raise ValueError(f'{path}: must be {16 * 8}x{HEADING_CHAR_COUNT // 16 * 8}')
    found = {}
    for i in range(HEADING_CHAR_COUNT):
        cx, cy = i % 16 * 8, i // 16 * 8
        rows = [0] * HEADING_CELL
        for gy in range(HEADING_GLYPH[1]):
            bits = sum(3 << (HEADING_INK_LEFT + 2 * gx)
                       for gx in range(HEADING_GLYPH[0]) if pixels[cy + gy][cx + gx])
            rows[1 + 2 * gy] = rows[2 + 2 * gy] = bits
        char = chr(FIRST_CHAR + i)
        if any(rows) or char == ' ':
            found[char] = tuple(rows)
    return found


def heading_has(char):
    return char in heading_glyphs()


def heading_width(text):
    """The pixels a heading takes, its edge counted: each glyph's cell is 16
    wide and its ink and edge keep 2 pixels clear on either side."""
    return HEADING_CELL * len(text) - 2 * (HEADING_INK_LEFT - 1)


def heading_room():
    return HEADING_RIGHT - HEADING_LEFT


def name_room(game_codes):
    """The pixels a menu row's name may take before the first of its games'
    codes, for an event with cards for the given games ('BPR', 'BPG', 'BPE')."""
    first = min(x for code, _, x in MARKS if code in game_codes)
    return first - TEXT_GAP - SHADOW - LIST_NAME_X


def marks(game_codes):
    """The codes a menu row ends with, as text."""
    return ' '.join(mark for code, mark, _ in MARKS if code in game_codes)


FONT_HEADER = '''\
/* Generated by tools/kiosk_font.py: the room the sender's screens give the
   manifest's names, which the card packer checks them against. */
#ifndef GUARD_KIOSK_FONT_H
#define GUARD_KIOSK_FONT_H

/* A menu row: the name from LIST_NAME_X, then the codes of the games the
   event is for, each at its own column. */
#define LIST_NAME_X {name_x}
#define LIST_MARK_X_FIRERED {mark_fr}
#define LIST_MARK_X_LEAFGREEN {mark_lg}
#define LIST_MARK_X_EMERALD {mark_e}

/* A heading, centred, stays from HEADING_LEFT up to HEADING_RIGHT. */
#define HEADING_LEFT {heading_left}
#define HEADING_RIGHT {heading_right}
#define HEADING_CELL {heading_cell}

#endif /* GUARD_KIOSK_FONT_H */
'''

GLYPHS_HEADER = '''\
/* Generated by tools/kiosk_font.py from graphics/kiosk/font.png and
   graphics/kiosk/heading.png: the sender's fonts. Included by kiosk_screen.c
   alone. */
#ifndef GUARD_KIOSK_GLYPHS_H
#define GUARD_KIOSK_GLYPHS_H

#include "kiosk_font.h"

#define FONT_FIRST_CHAR {first}
#define FONT_CHAR_COUNT {count}
#define FONT_ROWS {rows}        /* a glyph's rows, its shadow's included */
#define HEADING_CHAR_COUNT {heading_count}

/* Each glyph's width, 0 for a character the font does not have. */
static const u8 sFontWidths[FONT_CHAR_COUNT] = {{
{widths}
}};

/* Each glyph's rows pre-rendered as 4-bit pixels, the leftmost in the low
   nibble: 1 where the glyph inks, and where its shadow (one pixel right,
   down, and right and down) falls on no ink of its own. */
static const u32 sFontInk[FONT_CHAR_COUNT][FONT_ROWS] = {{
{ink}
}};
static const u32 sFontShadow[FONT_CHAR_COUNT][FONT_ROWS] = {{
{shadow}
}};

/* Text with an edge all round, one pixel wide: each glyph's rows from the
   one above it to the one below, from the column left of it, as 4-bit pixels
   in two words of 8: 1 where the glyph inks, and where its edge falls. */
#define EDGED_ROWS {edged_rows}
static const u32 sFontEdgedInk[FONT_CHAR_COUNT][EDGED_ROWS][2] = {{
{edged_ink}
}};
static const u32 sFontEdge[FONT_CHAR_COUNT][EDGED_ROWS][2] = {{
{edge}
}};

/* The heading font's glyphs, from ASCII 32, doubled in 16x16 cells and
   edged as above. */
#define HEADING_ROWS {heading_rows}
static const u32 sHeadingInk[HEADING_CHAR_COUNT][HEADING_ROWS][2] = {{
{heading_ink}
}};
static const u32 sHeadingEdge[HEADING_CHAR_COUNT][HEADING_ROWS][2] = {{
{heading_edge}
}};

#endif /* GUARD_KIOSK_GLYPHS_H */
'''


def nibbles(bits):
    return sum(1 << (4 * x) for x in range(8) if bits >> x & 1)


def edged(rows):
    """(ink, edge) of rows of bits drawn with an edge one pixel wide all
    round: a row more above and below, a column more on the left, each row as
    two words of 4-bit pixels."""
    rows = (0,) + tuple(r << 1 for r in rows) + (0,)
    ink, edge = [], []
    for r, bits in enumerate(rows):
        around = bits | (rows[r - 1] if r > 0 else 0) | (rows[r + 1] if r < len(rows) - 1 else 0)
        around = (around | around << 1 | around >> 1) & ~bits
        if (bits | around) >> 16:
            raise ValueError('an edged glyph must fit in 16 pixels')
        ink.append((nibbles(bits), nibbles(bits >> 8)))
        edge.append((nibbles(around), nibbles(around >> 8)))
    return ink, edge


def table(rows, fmt):
    return '\n'.join('    {' + ', '.join(fmt % v for v in row) + '},' for row in rows)


def pairs(glyphs):
    return '\n'.join('    {' + ', '.join('{0x%08X, 0x%08X}' % pair for pair in rows) + '},' for rows in glyphs)


def headers():
    """The text of kiosk_font.h and kiosk_glyphs.h."""
    font = glyphs()
    widths, ink, shadow, edged_ink, edge = [], [], [], [], []
    for i in range(CHAR_COUNT):
        glyph = font.get(chr(FIRST_CHAR + i), Glyph(0, (0,) * GLYPH_ROWS))
        rows = glyph.rows + (0,)
        above = (0,) + rows[:-1]
        widths.append(glyph.width)
        glyph_ink, glyph_edge = edged(glyph.rows)
        edged_ink.append(glyph_ink)
        edge.append(glyph_edge)
        ink.append([nibbles(r) for r in rows])
        shadow.append([nibbles(((r << 1) | a | (a << 1)) & ~r & 0xFF) for r, a in zip(rows, above)])
    headings = heading_glyphs()
    heading = [edged(headings.get(chr(FIRST_CHAR + i), (0,) * HEADING_CELL)) for i in range(HEADING_CHAR_COUNT)]
    font_header = FONT_HEADER.format(
        name_x=LIST_NAME_X, mark_fr=MARKS[0][2], mark_lg=MARKS[1][2], mark_e=MARKS[2][2],
        heading_left=HEADING_LEFT, heading_right=HEADING_RIGHT, heading_cell=HEADING_CELL)
    return font_header, GLYPHS_HEADER.format(
        first=FIRST_CHAR, count=CHAR_COUNT, rows=GLYPH_ROWS + 1, heading_count=HEADING_CHAR_COUNT,
        widths='\n'.join('    ' + ', '.join(str(w) for w in widths[i:i + 16]) + ','
                         for i in range(0, CHAR_COUNT, 16)),
        ink=table(ink, '0x%08X'), shadow=table(shadow, '0x%08X'),
        edged_rows=GLYPH_ROWS + 2, edged_ink=pairs(edged_ink), edge=pairs(edge),
        heading_rows=HEADING_CELL + 2, heading_ink=pairs(i for i, _ in heading),
        heading_edge=pairs(e for _, e in heading))


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__.strip())
    tree = Path(argv[1])
    if not (tree / 'include').is_dir():
        sys.exit(f'kiosk_font: {tree} is not a base tree (it has no include/)')
    try:
        font_header, glyphs_header = headers()
    except ValueError as error:
        sys.exit(f'kiosk_font: {error}')
    (tree / 'include' / 'kiosk_font.h').write_text(font_header)
    (tree / 'include' / 'kiosk_glyphs.h').write_text(glyphs_header)


if __name__ == '__main__':
    main(sys.argv)
