"""The built sender ROM in an emulator (linkrig/host.py): pressing its buttons,
reading what its screen shows from the picture the emulator draws, and linking
it to receiving games frame by frame.

The screen is read as a player reads it. Text is found by matching its pixels
against the glyphs of the project's own fonts (tools/kiosk_font.py), in the
colour the design gives each kind of text; icons against
overlay/graphics/kiosk/icons.png. Where a thing is comes from the design:
the places below are the ones overlay/src/kiosk.c draws at.
"""
import ctypes
import functools
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
RIG = ROOT / 'linkrig'
sys.path[:0] = [str(RIG), str(ROOT / 'tools'), str(ROOT)]

import host  # noqa: E402
import kiosk_font  # noqa: E402
import pack_cards  # noqa: E402

SENDER_ROM = ROOT / 'build' / 'sender.gba'
SENDER_ELF = ROOT / 'build' / 'sender' / 'aurora_ticket.elf'
MANIFEST = ROOT / 'cards' / 'events.tsv'
# The card tree the build packed: the card maker's cards and GB-Link's
# (tools/combine_cards.py).
WC3 = ROOT / 'build' / 'cards' / 'wc3'

SCREEN_WIDTH, SCREEN_HEIGHT = 240, 160


def colour(r, g, b):
    """A colour of the screen's 15-bit palette, as Screen keeps them."""
    return r << 10 | g << 5 | b


# The design's colours
INK = colour(6, 4, 12)              # text in the windows
LIGHT = colour(29, 28, 31)          # text on the bands
WHITE = colour(30, 30, 31)          # the windows' fill; text on the adapter screen's bands
GOLD = colour(31, 25, 8)            # headings, the counter, the scroll arrows
DIM = colour(12, 10, 18)            # the adapter screen's second line
CURSOR = colour(27, 3, 3)
MARKS = {'FR': colour(22, 4, 3), 'LG': colour(3, 14, 4), 'E': colour(1, 12, 10)}
GAME_INKS = {'FireRed': MARKS['FR'], 'LeafGreen': MARKS['LG'], 'Emerald': MARKS['E']}
# The message box: its fill and its text in each of its colours
BOXES = {
    WHITE: ('plain', INK),
    colour(12, 26, 14): ('delivered', colour(1, 7, 2)),
    colour(31, 22, 8): ('warning', colour(11, 4, 0)),
    colour(20, 24, 31): ('info', colour(3, 5, 15)),
}
LAMPS = {colour(6, 4, 12): 'off', LIGHT: 'on', colour(12, 28, 14): 'delivered', colour(31, 22, 8): 'warning',
         colour(20, 24, 31): 'info'}
# The colours of the icons' pixels, by their index in icons.png, on the
# purple bands and on the adapter screen's orange ones
ICON_COLOURS = {
    False: {1: LIGHT, 2: colour(1, 0, 4), 3: GOLD, 4: colour(9, 3, 2), 5: colour(3, 1, 9), 6: colour(25, 17, 4)},
    True: {1: WHITE, 2: colour(6, 2, 0), 3: GOLD, 4: colour(9, 3, 2), 5: colour(8, 3, 0), 6: colour(25, 17, 4)},
}
# The icons the hints show, by the text they read as, and how far below the
# text's top each sits
ICONS = {'(A)': 0, '(B)': 1, '(SELECT)': 6, '•': 5}
ICON_DROP = {'•': 2}
ICON_SIZE = 16

# Where things are
HEAD_Y, HEAD_CENTRE = 12, 120
PIP_Y, PIP_SIZE = 3, 5
LIST_TOP, ROW_HEIGHT, LIST_ROWS = 40, 14, 7
CURSOR_X = 16
MARK_LEFT = min(x for _, _, x in kiosk_font.MARKS)
LIST_RIGHT = 231
UP_ARROW = (116, 28, 132, 36)       # the regions the arrows bob in
DOWN_ARROW = (116, 137, 132, 147)
HINT_Y = 147
PLATE_NAME_Y, PLATE_GAMES_Y = 39, 53
LAMP_X, LAMP_Y, LAMP_GAP = 16, 74, 24
COUNTER_CENTRE, COUNTER_Y = 198, 74  # the label's centre, and the count's top
COUNTER_RIGHT = 222                  # where the count's last cell ends
LABEL_Y = 92
LINE_X, LINE_Y = 16, (112, 126)
LINE_RIGHT = 224                    # where the message box's text must end
BOX_FILL_AT = (14, 110)
MORE = (217, 128, 233, 142)
WIRELESS = (211, 12, 240, 28)    # the wireless icon: the adapter plugged into a GBA, arcs above
NO_ADAPTER = (219, 9, 235, 17)   # the x above it when the adapter is missing, with its outline
NO_ADAPTER_RED = colour(31, 16, 16)
ADAPTER_SHELL = colour(26, 26, 29)  # the adapter's shell, lit; dimmed when it is missing
LIT_ARCS = colour(31, 30, 16)
UNLIT_ARCS = colour(21, 20, 28)
ADAPTER_Y = (62, 90, 104)

STATE_MENU, STATE_SENDING, STATE_STOPPING, STATE_NO_ADAPTER = range(4)

# The emulator's memory (gpSP): EWRAM from the start of its array, IWRAM
# 0x8000 bytes into its own.
EWRAM, IWRAM = 0x02000000, 0x03000000
IWRAM_OFFSET = 0x8000

# A press as the sender reads it: held for a frame it reads, then released.
PRESS_HOLD = 2
PRESS_RELEASE = 2
BOOT_FRAMES = 30
# The frames a press may take to show: the picture is drawn a part at a time
SETTLE_FRAMES = 12

NO_ADAPTER_OPTIONS = dict(host.CORE_OPTIONS, gpsp_serial='disabled')


@functools.lru_cache(maxsize=None)
def symbols():
    """The sender ELF's symbols, local ones included, by name."""
    elf = SENDER_ELF.read_bytes()
    shoff, = struct.unpack_from('<I', elf, 0x20)
    shentsize, shnum = struct.unpack_from('<HH', elf, 0x2E)
    sections = [struct.unpack_from('<10I', elf, shoff + i * shentsize) for i in range(shnum)]
    symtab = next(s for s in sections if s[1] == 2)  # SHT_SYMTAB
    names = sections[symtab[6]][4]                   # its string table's offset
    found = {}
    for at in range(symtab[4], symtab[4] + symtab[5], 16):
        name, value = struct.unpack_from('<II', elf, at)
        found.setdefault(elf[names + name:elf.index(b'\0', names + name)].decode(), value)
    return found


@functools.lru_cache(maxsize=None)
def in_c(expression):
    """The value of a constant expression of the sender's C, such as an
    offsetof of one of its structures, as the sender's compiler has it."""
    tree = SENDER_ELF.parent
    include = ['-I', 'include', '-I', 'tools/agbcc/include', '-iquote', 'include']
    headers = ['global.h', 'rfu.h', 'mg.h']
    source = ''.join(f'#include "{header}"\n' for header in headers) + f'const u32 value = {expression};\n'
    unit = subprocess.run(['arm-none-eabi-cpp', '-std=gnu17', '-nostdinc', '-undef', *include], cwd=tree,
                          input=source, capture_output=True, text=True, check=True).stdout
    assembly = subprocess.run(['tools/agbcc/bin/agbcc', '-mthumb-interwork', '-O2', '-o', '/dev/stdout'],
                              cwd=tree, input=unit, capture_output=True, text=True, check=True).stdout
    return int(re.search(r'^value:\s+\.word\s+(\w+)', assembly, re.MULTILINE).group(1), 0)


@functools.lru_cache(maxsize=None)
def loaded():
    """The manifest's events, each with its builds and payloads (pack_cards.load)."""
    return pack_cards.load(WC3, MANIFEST)


def events():
    return [event for event, _ in loaded()]


@functools.lru_cache(maxsize=None)
def categories():
    return pack_cards.categories(events())


def game_codes(event, japanese=False):
    """The games the event has a card for among those that find the sender
    in its language, Japanese or the international ones: 'BPR', 'BPG',
    'BPE'."""
    return {build.code[:3] for build, _ in loaded()[event][1] if build.japanese == japanese}


def marks(event, japanese=False):
    """The codes of the games the event is for, as its menu row ends."""
    return kiosk_font.marks(game_codes(event, japanese))


def games_line(event, japanese=False):
    """The games the event is for, as the plate under its name shows them:
    the three names, or the games it is only for."""
    names = {'BPR': 'FireRed', 'BPG': 'LeafGreen', 'BPE': 'Emerald'}
    games = [name for code, name in names.items() if code in game_codes(event, japanese)]
    if len(games) == len(names):
        return games
    return [' and '.join(games) + ' only']


@functools.lru_cache(maxsize=None)
def icon_pixels(icon, alert):
    """((x, y), colour) of each of an icon's pixels, its top left pixel's first."""
    _, _, pixels = kiosk_font.read_png(kiosk_font.GRAPHICS / 'icons.png')
    found = [((x, y), ICON_COLOURS[alert][pixels[icon * ICON_SIZE + y][x]])
             for y in range(ICON_SIZE) for x in range(ICON_SIZE) if pixels[icon * ICON_SIZE + y][x]]
    left = min(x for (x, _), _ in found)
    return tuple(sorted(found, key=lambda pixel: (pixel[0][0] != left, pixel[0])))


# The wireless icon's frames in adapter.png, 32x16 one under the other,
# lighting 0 to 3 arcs; the lit arcs in colour 8, which the sender draws in
# LIT_ARCS, the unlit ones in colour 10, UNLIT_ARCS.
WIRELESS_FRAMES, WIRELESS_FRAME_SIZE, LIT_ARC, UNLIT_ARC = 4, (32, 16), 8, 10


@functools.lru_cache(maxsize=None)
def wireless_frames():
    """Each frame's arcs: (its lit pixels, its unlit pixels), each a set of
    (x, y) in the icon."""
    _, _, pixels = kiosk_font.read_png(kiosk_font.GRAPHICS / 'adapter.png')
    width, height = WIRELESS_FRAME_SIZE

    def where(frame, slot):
        return frozenset((x, y) for y in range(height) for x in range(width) if pixels[frame * height + y][x] == slot)
    return [(where(frame, LIT_ARC), where(frame, UNLIT_ARC)) for frame in range(WIRELESS_FRAMES)]


def icon_width(icon):
    return max(x for (x, _), _ in icon_pixels(icon, False)) + 1


class Text(NamedTuple):
    text: str
    left: int        # its first column and the one after its last
    right: int


class Screen:
    """What the sender's screen shows in one frame, read from its pixels."""

    def __init__(self, frame):
        data, _, _, pitch = frame
        self._data = bytes(data[:SCREEN_HEIGHT * pitch])
        self._pitch = pitch
        self._rows = {}
        self._masks = {}
        self._titles = {}

    def __repr__(self):
        return f'<Screen {self.title()!r}>'

    def row(self, y):
        """The row's pixels, as colour() gives them."""
        if y not in self._rows:
            row = struct.unpack_from(f'<{SCREEN_WIDTH}H', self._data, y * self._pitch)
            self._rows[y] = [(p >> 11) << 10 | ((p >> 6) & 0x1F) << 5 | (p & 0x1F) for p in row]
        return self._rows[y]

    def at(self, x, y):
        return self.row(y)[x]

    def count(self, region, colours):
        left, top, right, bottom = region
        return sum(p in colours for y in range(top, bottom) for p in self.row(y)[left:right])

    def ink_rows(self, y, height, ink):
        """Each row from y as a mask of the pixels of the ink, bit x for column x."""
        key = y, height, ink
        if key not in self._masks:
            self._masks[key] = tuple(sum(1 << x for x, p in enumerate(self.row(r)) if p == ink)
                                     if 0 <= r < SCREEN_HEIGHT else 0 for r in range(y, y + height))
        return self._masks[key]

    # --- Text -------------------------------------------------------------

    def glyph_at(self, x, y, ink):
        """The character whose glyph the ink draws with its cell at (x, y):
        all its ink, and none in the column after it."""
        rows = self.ink_rows(y, kiosk_font.GLYPH_ROWS, ink)
        for char, glyph in kiosk_font.glyphs().items():
            mask = (1 << (glyph.width + 1)) - 1
            if glyph.rows != (0,) * kiosk_font.GLYPH_ROWS and all(
                    (row >> x) & mask == bits for row, bits in zip(rows, glyph.rows)):
                return char
        return None

    def icon_at(self, x, y, alert):
        """The icon whose leftmost column is column x, as the text it reads
        as, or None."""
        for name, icon in ICONS.items():
            pixels = icon_pixels(icon, alert)
            (dx, dy), first = pixels[0]
            x0, y = x - dx, y + ICON_DROP.get(name, 0)
            if self.at(x, y + dy) == first and all(
                    0 <= x0 + px < SCREEN_WIDTH and y + py < SCREEN_HEIGHT and self.at(x0 + px, y + py) == c
                    for (px, py), c in pixels):
                return name
        return None

    def texts(self, y, ink, left=0, right=SCREEN_WIDTH, alert=None):
        """The texts in the ink between the columns, with the glyphs' tops on
        row y, each with its extent. Glyphs a space apart are one text; a
        wider gap starts another. With alert given (True on the adapter
        screen's bands), the icons are read too: (A), (B), (SELECT) and the
        status bullet, •."""
        rows = self.ink_rows(y, kiosk_font.GLYPH_ROWS, ink)
        space = kiosk_font.glyphs()[' '].width + 1
        found, x = [], left
        current, start, end = '', None, None
        while x < right:
            inked = any(row >> x & 1 for row in rows)
            icon = alert is not None and self.icon_at(x, y, alert)
            char = not icon and inked and self.glyph_at(x, y, ink)
            if not (icon or inked):
                x += 1
                continue
            blank = x - end if end is not None else 0
            if current and blank > 2 * space:
                found.append(Text(current.strip(), start, end))
                current = ''
            if not current:
                start = x
            elif blank:
                current += ' ' * round(blank / space)
            if icon:
                current += icon
                end = x + icon_width(ICONS[icon]) - icon_pixels(ICONS[icon], alert)[0][0][0]
            elif char:
                current += char
                end = x + kiosk_font.glyphs()[char].width
            else:
                current += '?'      # ink that is no glyph of the font
                end = x + 1
            x = end
        if current:
            found.append(Text(current.strip(), start, end))
        return found

    def text(self, y, ink, left=0, right=SCREEN_WIDTH):
        """The text in the ink on the row, '' if none: texts a wide gap
        apart are joined by two spaces."""
        return '  '.join(t.text for t in self.texts(y, ink, left, right))

    def heading_texts(self, start, y, ink, left_bound, right_bound):
        """The text in the heading font whose first cell starts at
        start(length), '' if none: no other ink of its colour may show
        between the bounds."""
        bounds = ((1 << right_bound) - 1) & ~((1 << left_bound) - 1)
        rows = tuple(row & bounds for row in self.ink_rows(y, kiosk_font.HEADING_CELL, ink))
        if not any(rows):
            return ''
        glyphs = kiosk_font.heading_glyphs()
        for length in range(1, SCREEN_WIDTH // kiosk_font.HEADING_CELL + 1):
            left = start(length)
            text = ''
            for cell in range(length):
                x = left + cell * kiosk_font.HEADING_CELL
                cell_rows = tuple((row >> x if x >= 0 else row << -x) & 0xFFFF for row in rows)
                text += next((c for c, bits in glyphs.items() if bits == cell_rows), '?')
            outside = ~(((1 << length * kiosk_font.HEADING_CELL) - 1) << left) if left >= 0 else 0
            if '?' not in text and text.strip() == text and not any(row & outside for row in rows):
                return text
        return '?'

    # --- Every screen ------------------------------------------------------

    def alert(self):
        """Whether the screen is the adapter screen's, its heading in white."""
        return bool(self.title(WHITE))

    def title(self, ink=None):
        """The heading, in gold, or in white on the adapter screen."""
        ink = ink or (WHITE if self.alert() else GOLD)
        if ink not in self._titles:
            self._titles[ink] = self.heading_texts(
                lambda length: HEAD_CENTRE - length * kiosk_font.HEADING_CELL // 2, HEAD_Y, ink,
                kiosk_font.HEADING_LEFT, kiosk_font.HEADING_RIGHT)
        return self._titles[ink]

    def hints(self):
        """The button hints under the windows: ['No. 01 of 16', '(A) Start sending', '(SELECT) ENG']."""
        alert = self.alert()
        return [t.text for t in self.texts(HINT_Y, WHITE if alert else LIGHT, alert=alert)]

    def hint_margins(self):
        """The columns clear of the hint line left and right of it: its text,
        shadow and icons."""
        colours = set(ICON_COLOURS[self.alert()].values())
        columns = [x for y in range(HINT_Y, SCREEN_HEIGHT) for x, p in enumerate(self.row(y)) if p in colours]
        return min(columns), SCREEN_WIDTH - 1 - max(columns)

    def wireless(self):
        """The wireless icon right of the heading: 'pulse' (the adapter lit),
        'missing' (the x above it), or None."""
        if self.count(NO_ADAPTER, {NO_ADAPTER_RED}):
            return 'missing'
        return 'pulse' if self.count(WIRELESS, {ADAPTER_SHELL}) else None

    def wireless_arcs(self):
        """How many of the wireless icon's arcs are lit: the frame of
        adapter.png its arcs are, lit and unlit; None if they are none of
        them, or the icon is not pulsing."""
        if self.wireless() != 'pulse':
            return None
        left, top, right, bottom = WIRELESS
        lit = frozenset((x - left, y - top) for y in range(top, bottom)
                        for x in range(left, right) if self.at(x, y) == LIT_ARCS)
        for frame, (frame_lit, frame_unlit) in enumerate(wireless_frames()):
            # The frame's lit arcs, and its unlit ones in their own light colour
            if lit == frame_lit and all(self.at(left + x, top + y) == UNLIT_ARCS for x, y in frame_unlit):
                return frame
        return None

    # --- The menu -----------------------------------------------------------

    def pips(self):
        """The category markers left to right: True for the one shown."""
        found, last = [], -10
        for x in range(SCREEN_WIDTH):
            p = self.at(x, PIP_Y + 2)
            if p in (GOLD, LIGHT):
                if x - last > PIP_SIZE - 1:
                    found.append(p == GOLD)
                last = x
        return found

    def rows(self):
        """The list window's rows: (name, the games' codes), the codes as
        'FR LG E'; ('', '') for a row with no event. A dimmed name reads
        as one in ink (dimmed() says which)."""
        found = []
        for row in range(LIST_ROWS):
            y = LIST_TOP + row * ROW_HEIGHT
            name = self.texts(y, INK, kiosk_font.LIST_NAME_X, MARK_LEFT) or \
                self.texts(y, DIM, kiosk_font.LIST_NAME_X, MARK_LEFT)
            codes = []
            for _, mark, x in kiosk_font.MARKS:
                code = self.texts(y, MARKS[mark], MARK_LEFT, LIST_RIGHT)
                codes += [t.text for t in code if t.left == x]
            found.append((name[0].text if name else '', ' '.join(codes)))
        return found

    def names(self):
        return [name for name, _ in self.rows() if name]

    def dimmed(self):
        """The rows whose event's name is dimmed: no game that finds the
        sender has a card for it."""
        return [row for row in range(LIST_ROWS)
                if self.texts(LIST_TOP + row * ROW_HEIGHT, DIM, kiosk_font.LIST_NAME_X, MARK_LEFT)]

    def cursor(self):
        """The row the cursor points at, or None."""
        for row in range(LIST_ROWS):
            top = LIST_TOP + row * ROW_HEIGHT
            if self.count((CURSOR_X, top, CURSOR_X + 8, top + 12), {CURSOR}):
                return row
        return None

    def arrows(self):
        """Whether the scroll arrows show: (above, below)."""
        return bool(self.count(UP_ARROW, {GOLD})), bool(self.count(DOWN_ARROW, {GOLD}))

    # --- Sending ------------------------------------------------------------

    def plate(self):
        """The event's name and the games under it, as games_line gives them."""
        name = self.text(PLATE_NAME_Y, INK)
        games = []
        for game, ink in GAME_INKS.items():
            games += self.texts(PLATE_GAMES_Y, ink)
        return name, [t.text for t in sorted(games, key=lambda t: t.left)]

    def plate_games_extent(self):
        """The leftmost and rightmost columns of the games under the name."""
        games = [t for ink in GAME_INKS.values() for t in self.texts(PLATE_GAMES_Y, ink)]
        return min(t.left for t in games), max(t.right for t in games)

    def players(self):
        """'PLAYERS 2/4', '' if not shown."""
        return self.text(LABEL_Y, LIGHT, 0, COUNTER_CENTRE - 30)

    def counter_label(self):
        return self.text(LABEL_Y, LIGHT, COUNTER_CENTRE - 30)

    def counter_label_right(self):
        """The column after the label's last."""
        return self.texts(LABEL_Y, LIGHT, COUNTER_CENTRE - 30)[-1].right

    def counter(self):
        """The count, read right-aligned on COUNTER_RIGHT."""
        return self.heading_texts(lambda length: COUNTER_RIGHT - length * kiosk_font.HEADING_CELL, COUNTER_Y, GOLD,
                                  COUNTER_RIGHT - 5 * kiosk_font.HEADING_CELL, SCREEN_WIDTH)

    def counter_right(self):
        """The column after the count's last pixel of ink."""
        rows = self.ink_rows(COUNTER_Y, kiosk_font.HEADING_CELL, GOLD)
        left = COUNTER_RIGHT - 5 * kiosk_font.HEADING_CELL
        return max(x for x in range(left, SCREEN_WIDTH) if any(row >> x & 1 for row in rows)) + 1

    def lamps(self):
        """Each player's lamp: 'off', 'on', 'delivered', 'warning' or 'info',
        None where none shows."""
        return [LAMPS.get(self.at(LAMP_X + i * LAMP_GAP + 7, LAMP_Y + 8)) for i in range(4)]

    def _box(self):
        """(colour, ink) of the sending screen's message box, or None."""
        if self.title() != 'NOW SENDING':
            return None
        return BOXES.get(self.at(*BOX_FILL_AT))

    def box(self):
        """The message box's colour: 'plain', 'delivered', 'warning' or
        'info'; None with no message box."""
        found = self._box()
        return found[0] if found else None

    def _lines(self):
        """The message box's two lines, as texts; the second stops at the
        marker that more results wait, in the same ink, when it shows."""
        found = self._box()
        if not found:
            return [[], []]
        second_right = MORE[0] if self.more() else SCREEN_WIDTH
        return [self.texts(LINE_Y[0], found[1], LINE_X), self.texts(LINE_Y[1], found[1], LINE_X, second_right)]

    def message(self):
        """The message box's two lines."""
        return ['  '.join(t.text for t in line) for line in self._lines()]

    def message_extents(self):
        """The column after the last of each of the message box's lines."""
        return [max((t.right for t in line), default=LINE_X) for line in self._lines()]

    def more(self):
        """Whether the marker that more results wait shows."""
        found = self._box()
        return bool(found) and bool(self.count(MORE, {found[1]}))

    def ribbon(self):
        """(kind, first line, second line) of the result shown, or None."""
        kind = self.box()
        if kind in (None, 'plain'):
            return None
        return (kind, *self.message())

    # --- The adapter screen --------------------------------------------------

    def adapter(self):
        """The adapter screen's three lines."""
        return [self.text(ADAPTER_Y[0], INK), self.text(ADAPTER_Y[1], DIM), self.text(ADAPTER_Y[2], INK)]

    def centre_of(self, y, ink):
        """The middle column of the ink's text on the row."""
        found = self.texts(y, ink)
        return (found[0].left + found[-1].right) / 2


class Sender:
    """The sender ROM, or the copy of it rom, running in an emulator of its own."""

    def __init__(self, options=host.CORE_OPTIONS, rom=SENDER_ROM):
        self.core = host.Core(str(rom), options=options)
        self._ewram = (ctypes.c_uint8 * 0x40000).in_dll(self.core.lib, 'ewram')
        self._iwram = (ctypes.c_uint8 * 0x10000).in_dll(self.core.lib, 'iwram')
        self.pending = []   # buttons to press, one after the other
        self._step = []     # what is left of the press under way
        self.frames = 0

    def close(self):
        self.core.close()

    def _memory(self, symbol, offset):
        """symbol is a variable's name or an address."""
        address = (symbols()[symbol] if isinstance(symbol, str) else symbol) + offset
        if address >= IWRAM:
            return self._iwram, IWRAM_OFFSET + address - IWRAM
        return self._ewram, address - EWRAM

    def read_bytes(self, symbol, size, offset=0):
        """size bytes from offset past the variable's start."""
        memory, at = self._memory(symbol, offset)
        return bytes(memory[at:at + size])

    def write_bytes(self, symbol, data, offset=0):
        memory, at = self._memory(symbol, offset)
        memory[at:at + len(data)] = list(data)

    def read(self, symbol, size=1):
        return int.from_bytes(self.read_bytes(symbol, size), 'little')

    def write(self, symbol, value, size=1):
        self.write_bytes(symbol, value.to_bytes(size, 'little'))

    @property
    def state(self):
        return self.read('sState')

    @property
    def selected_event(self):
        return self.read('gSelectedEvent', 2)

    @property
    def picture(self):
        """Which of its two pictures the sender shows: it changes when a new
        one is complete, which the next frame draws."""
        return self.read('sBack')

    def queue(self, *buttons):
        self.pending += buttons

    def frame(self):
        """Run a frame, pressing the next queued button if any."""
        if not self._step and self.pending and self.frames >= BOOT_FRAMES:
            mask = host.InputScript._mask(self.pending.pop(0))
            self._step = [mask] * PRESS_HOLD + [0] * PRESS_RELEASE
        self.core.run_frame(self._step.pop(0) if self._step else 0)
        self.frames += 1

    def run(self, frames):
        for _ in range(frames):
            self.frame()

    def settle(self):
        """Run until every queued button is pressed and what it changed is
        on the screen."""
        while self.pending or self._step or self.frames < BOOT_FRAMES:
            self.frame()
        self.run(SETTLE_FRAMES)

    def run_until(self, condition, limit):
        """Run until condition() holds, failing after limit frames."""
        for _ in range(limit):
            if condition():
                return
            self.frame()
        raise AssertionError(f'the sender did not get there in {limit} frames')

    def press(self, *buttons):
        self.queue(*buttons)
        self.settle()

    def screen(self):
        return Screen(self.core.frame)

    def write_png(self, path):
        self.core.write_png(str(path))


def sending_hints(japanese=False, stopping=False):
    """The sending screen's hints: B's, and which games find the sender."""
    return ['Stopping...' if stopping else '(B) Stop',
            '• For Japanese games' if japanese else '• For international games']


def menu_presses(event):
    """The buttons that take the menu from its state at power on (each
    category on its first event, the first category shown) to the event."""
    index = next(i for i, c in enumerate(categories()) if c.first <= event < c.first + c.count)
    position = event - categories()[index].first
    return ['R'] * index + ['RIGHT'] * (position // LIST_ROWS) + ['DOWN'] * (position % LIST_ROWS)


def run_linked(sender, receivers, scripts, out_dir, on_frame=None, paused=()):
    """Link the sender to the receiving cores and run them all frame by frame,
    as host.run does, until the longest receiver script (host.InputScript)
    ends. The sender presses what is queued on it. on_frame(frame), if given,
    runs after each frame; a receiver in paused (which it may change) stands
    still until taken out, as a game switched off, its script running on
    without it (presses made then are lost). Returns each picture the sender
    showed, in order (Screen)."""
    host.Link([sender.core] + receivers)
    timelines = [script.timeline() for script in scripts]
    frames = max(len(t) for t in timelines) - 1
    seen, picture, new = [], sender.picture, False
    for frame in range(frames + 1):
        for core, timeline in zip(receivers, timelines):
            for name in timeline[frame][0] if frame < len(timeline) else []:
                core.write_png(os.path.join(out_dir, name + '.png'))
        if frame == frames:
            break
        sender.frame()
        for core, timeline in zip(receivers, timelines):
            if core not in paused:
                core.run_frame((timeline[frame][1] if frame < len(timeline) else None) or 0)
        if new:
            seen.append(sender.screen())
        new = sender.picture != picture
        picture = sender.picture
        if on_frame:
            on_frame(frame)
    return seen
