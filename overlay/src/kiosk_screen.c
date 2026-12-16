#include "global.h"
#include "kiosk_screen.h"
#include "kiosk_glyphs.h"

// Video memory:
//   0x0000-0x4AFF  picture A's 600 tiles (BG0, character block 0)
//   0x8000-0xCAFF  picture B's 600 tiles (BG1, character block 2)
//   0xCC00-0xCFFF  the band tiles (BG2, character block 3, from tile 96)
//   0xE000, 0xE800, 0xF000  the tilemaps of BG0, BG1 and BG2 (screen blocks 28-30)
// A picture's tilemap gives the cell at column x, row y the tile y * 30 + x,
// so a tile's 32-bit word y holds its pixel row y, leftmost pixel lowest.
#define SCREEN_COLUMNS 30
#define MAP_WIDTH      32
#define TILE_WORDS     8
#define ROW_WORDS      (SCREEN_COLUMNS * TILE_WORDS)   // a row of cells' tiles
#define BAND_CHARS     3
#define BAND_FIRST_TILE 96
#define BAND_LOOP_ROWS 32   // 256 pixels, as tall as BG2's tilemap, so it wraps round

static u32 *const sPictureTiles[2] = {(u32 *)BG_CHAR_ADDR(0), (u32 *)BG_CHAR_ADDR(2)};
static u16 *const sPictureMaps[2] = {(u16 *)BG_SCREEN_ADDR(28), (u16 *)BG_SCREEN_ADDR(29)};
#define BAND_MAP 30

#define BANK_BAND_LOOP 3

// Sprite tiles: graphics/kiosk/sprites.png from tile 0, adapter.png after it,
// then lamp.png.
#define TILE_CURSOR     0
#define TILE_UP_ARROW   4
#define TILE_DOWN_ARROW 6
#define TILE_MORE       8
#define TILE_NO_ADAPTER 10  // the x above the missing adapter, 16x8
#define SPRITE_TILES    12
// The Wireless Adapter plugged into a GBA, 32x16: four frames lighting 0 to 3
// arcs above it, inner first, then the missing adapter, dimmed.
#define TILE_ADAPTER    SPRITE_TILES
#define ADAPTER_FRAME_TILES 8
#define ADAPTER_FRAMES  5
#define ADAPTER_MISSING 4
#define TILE_LAMP       (TILE_ADAPTER + ADAPTER_FRAMES * ADAPTER_FRAME_TILES)
#define SPRITE_PALETTE_LAMPS 1  // a bank per lamp colour, LAMP_OFF first

// Where the sprites rest
#define CURSOR_X       16
#define ARROW_X        116
#define UP_ARROW_Y     31
#define DOWN_ARROW_Y   139
#define MORE_X         217
#define MORE_Y         130
#define LAMP_X         16
#define LAMP_SPACING   24
#define LAMP_Y         74
#define WIRELESS_X     211
#define WIRELESS_Y     12
#define NO_ADAPTER_X   (WIRELESS_X + 8)     // the x, above the adapter, where the arcs were
#define NO_ADAPTER_Y   (WIRELESS_Y - 3)

enum
{
    SPRITE_CURSOR,
    SPRITE_UP_ARROW,
    SPRITE_DOWN_ARROW,
    SPRITE_MORE,
    SPRITE_WIRELESS,
    SPRITE_NO_ADAPTER,
    SPRITE_LAMPS,
    SPRITE_COUNT = SPRITE_LAMPS + LAMP_COUNT
};

// The main loop draws while the screen is in VBlank, from line 160, or
// before this line. It draws a step at a time (a glyph, an icon, a row of
// pixels or of cells), checking the time before each: the longest step takes
// well under the lines left (docs/development.md), so the loop is done before
// the next VBlank.
#define DRAW_LAST_LINE 120

#define KEY_UNKNOWN 0xFFFFFFFF

#define COLOUR(r, g, b) ((r) | (g) << 5 | (b) << 10)

#define LIGHT     COLOUR(29, 28, 31)
#define SHADOW    COLOUR(1, 0, 4)
#define GOLD      COLOUR(31, 25, 8)
#define HEAD_EDGE COLOUR(9, 3, 2)
#define WHITE     COLOUR(30, 30, 31)
#define AMBER     COLOUR(6, 2, 0)
#define RING      COLOUR(25, 17, 4)
#define INK       COLOUR(6, 4, 12)
#define INK_SHADOW COLOUR(23, 22, 28)
#define DIM        COLOUR(12, 10, 18)
#define DIM_SHADOW COLOUR(25, 24, 29)

// Colours of BANK_WINDOW after the window's, and of BANK_MESSAGE
#define COLOUR_INK          6
#define COLOUR_INK_SHADOW   7
#define COLOUR_FIRERED      8
#define COLOUR_FIRERED_SHADOW 9
#define COLOUR_LEAFGREEN    10
#define COLOUR_LEAFGREEN_SHADOW 11
#define COLOUR_EMERALD      12
#define COLOUR_EMERALD_SHADOW 13
#define COLOUR_UNAVAILABLE  14
#define COLOUR_UNAVAILABLE_SHADOW 15
#define COLOUR_DIM          8
#define COLOUR_DIM_SHADOW   9
// Colours of BANK_BANDS, as graphics/kiosk/icons.png uses them
#define COLOUR_LIGHT        1
#define COLOUR_SHADOW       2
#define COLOUR_GOLD         3
#define COLOUR_HEAD_EDGE    4
#define COLOUR_DISC         5
#define COLOUR_RING         6
// The sprites' colour that follows the message window's text
#define SPRITE_COLOUR_MORE  11

extern const u32 gKioskFrameGfx[];
extern const u32 gKioskIconsGfx[];
extern const u32 gKioskSpritesGfx[];
extern const u32 gKioskAdapterGfx[];
extern const u32 gKioskLampGfx[];

struct Ink
{
    u8 ink;
    u8 halo;
    bool8 edge;     // the halo all round, rather than a shadow right and down
};

static const struct Ink sInks[INK_COUNT] = {
    [INK_LIGHT]     = {COLOUR_LIGHT, COLOUR_SHADOW, FALSE},
    [INK_ALERT]     = {COLOUR_LIGHT, COLOUR_SHADOW, TRUE},
    [INK_HEADING]   = {COLOUR_GOLD, COLOUR_HEAD_EDGE, TRUE},
    [INK_TEXT]      = {COLOUR_INK, COLOUR_INK_SHADOW, FALSE},
    [INK_DIM]       = {COLOUR_DIM, COLOUR_DIM_SHADOW, FALSE},
    [INK_FIRERED]   = {COLOUR_FIRERED, COLOUR_FIRERED_SHADOW, FALSE},
    [INK_LEAFGREEN] = {COLOUR_LEAFGREEN, COLOUR_LEAFGREEN_SHADOW, FALSE},
    [INK_EMERALD]   = {COLOUR_EMERALD, COLOUR_EMERALD_SHADOW, FALSE},
    [INK_UNAVAILABLE] = {COLOUR_UNAVAILABLE, COLOUR_UNAVAILABLE_SHADOW, FALSE},
};

static const u16 sWindowColours[] = {
    0, COLOUR(2, 1, 7), COLOUR(17, 14, 27), COLOUR(9, 6, 20), COLOUR(24, 23, 30), WHITE, INK, INK_SHADOW,
    COLOUR(22, 4, 3), COLOUR(30, 22, 21), COLOUR(3, 14, 4), COLOUR(21, 28, 21), COLOUR(1, 12, 10), COLOUR(20, 28, 26),
    DIM, DIM_SHADOW,
};

// The text and icons on the bands, and on the adapter screen's: there the
// light text is white with an amber edge, the buttons amber.
static const u16 sBandTextColours[2][7] = {
    {0, LIGHT, SHADOW, GOLD, HEAD_EDGE, COLOUR(3, 1, 9), RING},
    {0, WHITE, AMBER, GOLD, HEAD_EDGE, COLOUR(8, 3, 0), RING},
};

// The message window: its frame, fill and text in each of its colours
static const u16 sBoxColours[BOX_COUNT][7] = {
    [BOX_PLAIN] = {COLOUR(2, 1, 7), COLOUR(17, 14, 27), COLOUR(9, 6, 20), COLOUR(24, 23, 30), WHITE, INK, INK_SHADOW},
    [BOX_OK]    = {COLOUR(1, 6, 2), COLOUR(18, 29, 19), COLOUR(4, 15, 6), COLOUR(22, 30, 23), COLOUR(12, 26, 14),
                   COLOUR(1, 7, 2), COLOUR(18, 29, 19)},
    [BOX_WARN]  = {COLOUR(11, 3, 0), COLOUR(31, 28, 17), COLOUR(23, 10, 1), COLOUR(31, 28, 19), COLOUR(31, 22, 8),
                   COLOUR(11, 4, 0), COLOUR(31, 28, 19)},
    [BOX_INFO]  = {COLOUR(2, 3, 12), COLOUR(25, 27, 31), COLOUR(8, 11, 24), COLOUR(27, 29, 31), COLOUR(20, 24, 31),
                   COLOUR(3, 5, 15), COLOUR(27, 29, 31)},
    [BOX_ALERT] = {COLOUR(11, 3, 0), COLOUR(31, 25, 14), COLOUR(24, 11, 1), COLOUR(31, 28, 22), WHITE, INK, INK_SHADOW},
};

// The bands, darkest first: purple, and orange on the adapter screen
static const u16 sBandColours[2][6] = {
    {COLOUR(2, 1, 8), COLOUR(4, 2, 12), COLOUR(7, 3, 16), COLOUR(11, 4, 20), COLOUR(15, 5, 23), COLOUR(18, 6, 24)},
    {COLOUR(6, 2, 0), COLOUR(12, 4, 0), COLOUR(18, 7, 0), COLOUR(24, 11, 1), COLOUR(29, 16, 2), COLOUR(31, 21, 4)},
};

// Each 8-pixel row of the band loop: light at the screen's top and bottom,
// dark in the middle, then back. Where a row's band differs from the one
// above, its top two pixel rows are dithered with the band above.
static const u8 sBandLoop[BAND_LOOP_ROWS] = {
    5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 4, 3, 2, 1, 0, 0, 0, 0, 1, 2, 3, 4,
};

// The x above a missing adapter: this red, outlined in SHADOW, so that on
// every colour of the orange bands one of the two contrasts 3:1 or more (the
// red the darker three, the outline the lighter three), and the red its
// outline 8.6:1.
#define NO_ADAPTER_RED COLOUR(31, 16, 16)

// The sprites' colours, as sprites.png and adapter.png use them: 1 and 2 the
// cursor's, 3 the arrows', 4 every outline, 5 to 8, 10 and 13 the adapter's
// (its shell, rim, lock buttons and plug, lit arcs, unlit arcs and the GBA's
// edge), 9 the x's, 11 the marker's (SPRITE_COLOUR_MORE); 12 is free.
static const u16 sSpriteColours[] = {
    0, COLOUR(27, 3, 3), COLOUR(15, 1, 1), GOLD, SHADOW, COLOUR(26, 26, 29), COLOUR(21, 21, 24), COLOUR(14, 14, 17),
    COLOUR(31, 30, 16), NO_ADAPTER_RED, COLOUR(21, 20, 28), INK, 0, COLOUR(12, 11, 25),
};

// Each lamp colour: graphics/kiosk/lamp.png's rim, colour, highlight and
// lower edge. An unlit lamp is flat.
static const u16 sLampColours[][4] = {
    [LAMP_OFF - 1]  = {SHADOW, COLOUR(6, 4, 12), COLOUR(6, 4, 12), COLOUR(6, 4, 12)},
    [LAMP_ON - 1]   = {SHADOW, LIGHT, COLOUR(30, 30, 31), COLOUR(22, 21, 23)},
    [LAMP_OK - 1]   = {SHADOW, COLOUR(12, 28, 14), COLOUR(23, 30, 24), COLOUR(9, 21, 10)},
    [LAMP_WARN - 1] = {SHADOW, COLOUR(31, 22, 8), COLOUR(31, 27, 22), COLOUR(23, 16, 6)},
    [LAMP_INFO - 1] = {SHADOW, COLOUR(20, 24, 31), COLOUR(27, 28, 31), COLOUR(15, 18, 23)},
};

struct Part
{
    u32 key;
    void (*draw)(void);
    u32 rows;   // the rows of cells it draws in, a bit each
};

// Every global is initialised, so it lands in .data: .bss has no room
// (docs/development.md).
static struct Part sParts[SCREEN_PARTS] = {0};
static u32 sDrawn[2][SCREEN_PARTS] = {0};   // what each picture's parts show
static struct ScreenLook sWantedLook = {0};
static struct ScreenLook sNextLook = {0};   // what goes with the picture about to be shown
static struct ScreenLook sLook = {0};       // what goes with the picture shown
static u8 sBack = 0;            // the picture being drawn; the other is shown
static u32 sChanged = 0;        // the rows of cells drawn in it since it was last shown
static u32 sStale = 0;          // the rows of cells where it differs from the one shown
static bool8 sSyncing = FALSE;  // it is being made the same as the one shown
static bool8 sDirty = FALSE;    // the picture wanted is not the one shown
static vu8 sFlip = FALSE;       // it is complete: the next VBlank shows it
static u32 *sTiles = NULL;      // the tiles of the picture being drawn
static u8 sFrame = 0;           // counts VBlanks, for what moves
static bool8 sInVBlank = FALSE; // ScreenUpdate was called in the VBlank the main loop started in

// A part runs out of time in the middle: the next main loop draws it again
// from its start, skipping the steps it drew already, as its draw function
// does the same steps for the same key.
#define NO_PART 0xFF
static u8 sResumePart = NO_PART;    // the part left unfinished, if any
static u32 sResumeKey = 0;          // its key then
static u16 sResumeStep = 0;         // its first step not drawn
static u16 sStep = 0;               // counts the steps of the part being drawn
static u16 sSkipSteps = 0;          // the steps it drew in earlier loops
static bool8 sStopped = FALSE;      // it ran out of time

static void Copy32(vu32 *dest, const vu32 *src, int words)
{
    while (words-- > 0)
        *dest++ = *src++;
}

// A mask of the 4-bit pixels that are not 0
static u32 Opaque(u32 pixels)
{
    return ((pixels | pixels >> 1 | pixels >> 2 | pixels >> 3) & 0x11111111) * 0xF;
}

// Puts the pixels where mask is set, eight from (x, y), the leftmost in the
// low nibble.
static void Put8(int x, int y, u32 pixels, u32 mask)
{
    u32 *word;
    int shift;

    if ((u32)x >= SCREEN_WIDTH || (u32)y >= SCREEN_HEIGHT)
        return;
    word = sTiles + (y >> 3) * ROW_WORDS + (x >> 3) * TILE_WORDS + (y & 7);
    shift = (x & 7) * 4;
    word[0] = (word[0] & ~(mask << shift)) | (pixels << shift);
    if (shift != 0 && (x >> 3) < SCREEN_COLUMNS - 1)
        word[TILE_WORDS] = (word[TILE_WORDS] & ~(mask >> (32 - shift))) | (pixels >> (32 - shift));
}

// Fills the pixels from left up to right on row y.
static void FillRow(int left, int right, int y, u32 colour)
{
    u32 *word = sTiles + (y >> 3) * ROW_WORDS + (left >> 3) * TILE_WORDS + (y & 7);
    u32 pixels = colour * 0x11111111;
    int x = left;

    if (left >= right)
        return;
    if (x & 7)
    {
        int count = 8 - (x & 7) < right - x ? 8 - (x & 7) : right - x;
        u32 mask = (0xFFFFFFFF >> (32 - count * 4)) << ((x & 7) * 4);

        *word = (*word & ~mask) | (pixels & mask);
        word += TILE_WORDS;
        x += count;
    }
    for (; x + 8 <= right; x += 8, word += TILE_WORDS)
        *word = pixels;
    if (x < right)
    {
        u32 mask = 0xFFFFFFFF >> (32 - (right - x) * 4);

        *word = (*word & ~mask) | (pixels & mask);
    }
}

// Whether the main loop has time to draw a step before the next VBlank. The
// main loop starts when a VBlank's interrupt has run; once the next VBlank
// comes, it must stop, or it misses that VBlank and waits for the one after.
static bool8 TimeLeft(void)
{
    u16 line = REG_VCOUNT;

    if (line >= SCREEN_HEIGHT)
        return sInVBlank;
    return line < DRAW_LAST_LINE;
}

// Whether to draw the part's next step: not if an earlier loop drew it, nor
// if there is no time left, which stops the part there.
static bool8 Step(void)
{
    if (sStep++ < sSkipSteps || sStopped)
        return FALSE;
    if (!TimeLeft())
    {
        sStopped = TRUE;
        sResumeStep = sStep - 1;
        return FALSE;
    }
    return TRUE;
}

void ScreenFill(int left, int top, int right, int bottom, int colour)
{
    int y;

    for (y = top; y < bottom; y++)
    {
        if (Step())
            FillRow(left, right, y, colour);
    }
}

void ScreenClear(const u8 *rowBanks)
{
    u16 *map = sPictureMaps[sBack];
    int i, x, y;

    for (y = 0; y < SCREEN_ROWS; y++)
    {
        u32 *tile = sTiles + y * ROW_WORDS;

        if (!Step())
            continue;
        for (i = 0; i < ROW_WORDS; i++)
            tile[i] = 0;
        for (x = 0; x < SCREEN_COLUMNS; x++)
            map[y * MAP_WIDTH + x] = (y * SCREEN_COLUMNS + x) | rowBanks[y] << 12;
    }
}

// A window in the games' manner, from graphics/kiosk/frame.png: a 16x16
// window whose corners are kept and whose middle row and column stretch.
void ScreenFrame(int left, int top, int right, int bottom)
{
    int height = bottom - top;
    int y;

    for (y = 0; y < height; y++)
    {
        int row = y < 8 ? y : y >= height - 8 ? 16 - (height - y) : 8;
        const u32 *source = gKioskFrameGfx + (row >> 3) * 2 * TILE_WORDS + (row & 7);
        u32 leftPixels = source[0];
        u32 rightPixels = source[TILE_WORDS];

        if (!Step())
            continue;
        Put8(left, top + y, leftPixels, Opaque(leftPixels));
        FillRow(left + 8, right - 8, top + y, rightPixels & 0xF);
        Put8(right - 8, top + y, rightPixels, Opaque(rightPixels));
    }
}

// An icon of graphics/kiosk/icons.png: 16x16 cells in a column.
void ScreenIcon(int x, int y, int icon)
{
    const u32 *source = gKioskIconsGfx + icon * 4 * TILE_WORDS;
    int row;

    if (!Step())
        return;
    for (row = 0; row < ICON_SIZE; row++)
    {
        const u32 *pixels = source + (row >> 3) * 2 * TILE_WORDS + (row & 7);

        if (pixels[0] != 0)
            Put8(x, y + row, pixels[0], Opaque(pixels[0]));
        if (pixels[TILE_WORDS] != 0)
            Put8(x + 8, y + row, pixels[TILE_WORDS], Opaque(pixels[TILE_WORDS]));
    }
}

static int Glyph(char c)
{
    int glyph = (u8)c - FONT_FIRST_CHAR;

    if (glyph < 0 || glyph >= FONT_CHAR_COUNT || sFontWidths[glyph] == 0)
        glyph = '?' - FONT_FIRST_CHAR;
    return glyph;
}

// A glyph with an edge all round, from its pre-rendered rows (kiosk_glyphs.h):
// they start a row above and a column left of (x, y).
static void DrawEdged(int x, int y, const u32 (*ink)[2], const u32 (*edge)[2], int rows, const struct Ink *style)
{
    int r, w;

    for (r = 0; r < rows; r++)
    {
        for (w = 0; w < 2; w++)
        {
            u32 i = ink[r][w];
            u32 e = edge[r][w];

            if ((i | e) != 0)
                Put8(x - 1 + w * 8, y - 1 + r, i * style->ink | e * style->halo, (i | e) * 0xF);
        }
    }
}

// One glyph with its shadow, from its pre-rendered rows: the common case,
// kept short.
static void DrawShadowed(int x, int y, int glyph, const struct Ink *style)
{
    const u32 *ink = sFontInk[glyph];
    const u32 *shadow = sFontShadow[glyph];
    u32 *word = sTiles + (y >> 3) * ROW_WORDS + (x >> 3) * TILE_WORDS + (y & 7);
    int shift = (x & 7) * 4;
    bool8 spills = shift != 0 && (x >> 3) < SCREEN_COLUMNS - 1;
    int line = y & 7;
    int r;

    for (r = 0; r < FONT_ROWS; r++)
    {
        u32 i = ink[r];
        u32 s = shadow[r];

        if ((i | s) != 0)
        {
            u32 pixels = i * style->ink | s * style->halo;
            u32 mask = (i | s) * 0xF;

            word[0] = (word[0] & ~(mask << shift)) | (pixels << shift);
            if (spills)
                word[TILE_WORDS] = (word[TILE_WORDS] & ~(mask >> (32 - shift))) | (pixels >> (32 - shift));
        }
        if (++line == 8)
        {
            line = 0;
            word += ROW_WORDS - 7;
        }
        else
        {
            word++;
        }
    }
}

static void DrawGlyph(int x, int y, int glyph, const struct Ink *style)
{
    if (style->edge)
    {
        DrawEdged(x, y, sFontEdgedInk[glyph], sFontEdge[glyph], EDGED_ROWS, style);
    }
    else if ((u32)x < SCREEN_WIDTH - 8 && (u32)y <= SCREEN_HEIGHT - FONT_ROWS)
    {
        DrawShadowed(x, y, glyph, style);
    }
}

int ScreenText(int x, int y, int ink, const char *str)
{
    const struct Ink *style = &sInks[ink];
    int start = x;

    if (*str == 0)
        return 0;
    for (; *str != 0; str++)
    {
        int glyph = Glyph(*str);

        if (Step())
            DrawGlyph(x, y, glyph, style);
        x += sFontWidths[glyph] + 1;
    }
    return x - start - 1;
}

int ScreenTextWidth(const char *str)
{
    int width = 0;

    if (*str == 0)
        return 0;
    for (; *str != 0; str++)
        width += sFontWidths[Glyph(*str)] + 1;
    return width - 1;
}

void ScreenTextCentred(int centre, int y, int ink, const char *str)
{
    ScreenText(centre - ScreenTextWidth(str) / 2, y, ink, str);
}

void ScreenHeading(int x, int y, int ink, const char *str)
{
    for (; *str != 0; str++, x += HEADING_CELL)
    {
        int glyph = (u8)*str - FONT_FIRST_CHAR;

        if (glyph > 0 && glyph < HEADING_CHAR_COUNT && Step())
            DrawEdged(x, y, sHeadingInk[glyph], sHeadingEdge[glyph], HEADING_ROWS, &sInks[ink]);
    }
}

// --- Showing ----------------------------------------------------------------

static void SetColours(vu16 *bank, const u16 *colours, int count)
{
    int i;

    for (i = 0; i < count; i++)
        bank[i] = colours[i];
}

static void LoadBands(void)
{
    u32 *tiles = (u32 *)BG_CHAR_ADDR(BAND_CHARS) + BAND_FIRST_TILE * TILE_WORDS;
    u16 *map = (u16 *)BG_SCREEN_ADDR(BAND_MAP);
    int row, x, y;

    for (row = 0; row < BAND_LOOP_ROWS; row++)
    {
        u32 band = sBandLoop[row] + 1;
        u32 above = sBandLoop[(row + BAND_LOOP_ROWS - 1) % BAND_LOOP_ROWS] + 1;

        for (y = 0; y < 8; y++)
        {
            u32 pixels = band * 0x11111111;

            if (above != band)
            {
                for (x = 0; x < 8; x++)
                {
                    if ((y == 0 && x % 2 == 0) || (y == 1 && x % 4 == 1))
                        pixels = (pixels & ~(0xF << (x * 4))) | above << (x * 4);
                }
            }
            tiles[row * TILE_WORDS + y] = pixels;
        }
        for (x = 0; x < MAP_WIDTH; x++)
            map[row * MAP_WIDTH + x] = (BAND_FIRST_TILE + row) | BANK_BAND_LOOP << 12;
    }
}

void ScreenInit(void)
{
    vu16 *oam = (vu16 *)OAM;
    int i, lamp;

    REG_DISPCNT = DISPCNT_FORCED_BLANK;
    REG_BLDCNT = 0;
    LoadBands();
    Copy32((vu32 *)OBJ_VRAM0, gKioskSpritesGfx, SPRITE_TILES * TILE_WORDS);
    Copy32((vu32 *)OBJ_VRAM0 + TILE_ADAPTER * TILE_WORDS, gKioskAdapterGfx,
           ADAPTER_FRAMES * ADAPTER_FRAME_TILES * TILE_WORDS);
    Copy32((vu32 *)OBJ_VRAM0 + TILE_LAMP * TILE_WORDS, gKioskLampGfx, 4 * TILE_WORDS);
    SetColours((vu16 *)PLTT + BANK_WINDOW * 16, sWindowColours, ARRAY_COUNT(sWindowColours));
    SetColours((vu16 *)OBJ_PLTT, sSpriteColours, ARRAY_COUNT(sSpriteColours));
    for (lamp = 0; lamp < (int)ARRAY_COUNT(sLampColours); lamp++)
        SetColours((vu16 *)OBJ_PLTT + (SPRITE_PALETTE_LAMPS + lamp) * 16 + 1, sLampColours[lamp], 4);
    for (i = 0; i < 128; i++)
        oam[i * 4] = ST_OAM_AFFINE_ERASE << 8;
    for (i = 0; i < SCREEN_PARTS; i++)
    {
        sParts[i].key = PART_ABSENT;
        sDrawn[0][i] = KEY_UNKNOWN;
        sDrawn[1][i] = KEY_UNKNOWN;
    }
    sTiles = sPictureTiles[sBack];
    REG_BG0CNT = BGCNT_PRIORITY(1) | BGCNT_CHARBASE(0) | BGCNT_SCREENBASE(28);
    REG_BG1CNT = BGCNT_PRIORITY(1) | BGCNT_CHARBASE(2) | BGCNT_SCREENBASE(29);
    REG_BG2CNT = BGCNT_PRIORITY(2) | BGCNT_CHARBASE(BAND_CHARS) | BGCNT_SCREENBASE(BAND_MAP);
    REG_BG0HOFS = REG_BG0VOFS = 0;
    REG_BG1HOFS = REG_BG1VOFS = 0;
    REG_BG2HOFS = REG_BG2VOFS = 0;
    // Until the first picture is shown: the bands alone.
    REG_DISPCNT = DISPCNT_MODE_0 | DISPCNT_OBJ_1D_MAP | DISPCNT_BG2_ON | DISPCNT_OBJ_ON;
}

void ScreenPart(int part, u32 key, void (*draw)(void), int top, int bottom)
{
    sParts[part].key = key;
    sParts[part].draw = draw;
    // An absent part draws nowhere (and shifting by 32 for its empty range is undefined).
    sParts[part].rows = key == PART_ABSENT ? 0
                      : (0xFFFFFFFF >> (32 - ((bottom + 7) >> 3))) & ~((1 << (top >> 3)) - 1);
}

void ScreenShow(const struct ScreenLook *look)
{
    sWantedLook = *look;
    sDirty = TRUE;
}

void ScreenUpdate(void)
{
    u32 *shown = sDrawn[!sBack];
    u32 *drawn = sDrawn[sBack];
    int i;

    if (sFlip)
        return;
    // In VBlank, and its interrupt has run: the VBlank the loop started in.
    sInVBlank = REG_VCOUNT >= SCREEN_HEIGHT && !(REG_IF & INTR_FLAG_VBLANK);

    // First make the picture to draw the same as the one shown.
    while (sStale != 0)
    {
        int row;

        if (!TimeLeft())
            return;
        for (row = 0; !(sStale & (1 << row)); row++)
            ;
        Copy32((vu32 *)sTiles + row * ROW_WORDS, (vu32 *)sPictureTiles[!sBack] + row * ROW_WORDS, ROW_WORDS);
        for (i = 0; i < SCREEN_COLUMNS; i++)
            sPictureMaps[sBack][row * MAP_WIDTH + i] = sPictureMaps[!sBack][row * MAP_WIDTH + i];
        sStale &= ~(1 << row);
    }
    if (sSyncing)
    {
        for (i = 0; i < SCREEN_PARTS; i++)
            drawn[i] = shown[i];
        sSyncing = FALSE;
    }

    // Then draw the parts that differ from the picture wanted. A part being
    // drawn shows nothing known until it is done; the first, the
    // background, covers all the others.
    for (i = 0; i < SCREEN_PARTS; i++)
    {
        const struct Part *part = &sParts[i];

        if (drawn[i] == part->key)
            continue;
        if (part->key != PART_ABSENT)
        {
            if (!TimeLeft())
                return;
            drawn[i] = KEY_UNKNOWN;
            if (i == 0)
            {
                int j;

                for (j = 1; j < SCREEN_PARTS; j++)
                    drawn[j] = KEY_UNKNOWN;
            }
            sChanged |= part->rows;
            sStep = 0;
            sSkipSteps = sResumePart == i && sResumeKey == part->key ? sResumeStep : 0;
            sStopped = FALSE;
            part->draw();
            if (sStopped)
            {
                sResumePart = i;
                sResumeKey = part->key;
                return;
            }
            sResumePart = NO_PART;
        }
        drawn[i] = part->key;
        sDirty = TRUE;
    }
    if (sDirty)
    {
        sNextLook = sWantedLook;
        sDirty = FALSE;
        sFlip = TRUE;
    }
}

static void HideSprite(vu16 *oam)
{
    oam[0] = ST_OAM_AFFINE_ERASE << 8;
}

static void ShowSprite(vu16 *oam, int x, int y, int shape, int size, int tile, int palette)
{
    oam[0] = (y & 0xFF) | shape << 14;
    oam[1] = (x & 0x1FF) | size << 14;
    oam[2] = tile | palette << 12;
}

// The bands move 2 pixels down every second frame; the scroll arrows bob a
// pixel each way over 32 frames, the waiting result's marker 2 pixels over
// 32, and the wireless icon lights its arcs one by one, 16 frames each.
static void Animate(void)
{
    static const s8 sBob[32] = {
        0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, 0, 0,
    };
    static const u8 sMoreBob[4] = {0, 1, 2, 1};
    vu16 *oam = (vu16 *)OAM;
    int bob = sBob[sFrame % 32];
    int i;

    REG_BG2VOFS = -(sFrame & ~1) & 0xFF;

    if (sLook.cursorY >= 0)
        ShowSprite(oam + SPRITE_CURSOR * 4, CURSOR_X, sLook.cursorY, ST_OAM_SQUARE, 1, TILE_CURSOR, 0);
    else
        HideSprite(oam + SPRITE_CURSOR * 4);
    if (sLook.upArrow)
        ShowSprite(oam + SPRITE_UP_ARROW * 4, ARROW_X, UP_ARROW_Y - bob, ST_OAM_H_RECTANGLE, 0, TILE_UP_ARROW, 0);
    else
        HideSprite(oam + SPRITE_UP_ARROW * 4);
    if (sLook.downArrow)
        ShowSprite(oam + SPRITE_DOWN_ARROW * 4, ARROW_X, DOWN_ARROW_Y + bob, ST_OAM_H_RECTANGLE, 0, TILE_DOWN_ARROW, 0);
    else
        HideSprite(oam + SPRITE_DOWN_ARROW * 4);
    if (sLook.more)
        ShowSprite(oam + SPRITE_MORE * 4, MORE_X, MORE_Y + sMoreBob[sFrame / 8 % 4], ST_OAM_H_RECTANGLE, 0,
                   TILE_MORE, 0);
    else
        HideSprite(oam + SPRITE_MORE * 4);
    // 32x16: ST_OAM_H_RECTANGLE, size 2
    if (sLook.wireless == WIRELESS_PULSE)
        ShowSprite(oam + SPRITE_WIRELESS * 4, WIRELESS_X, WIRELESS_Y, ST_OAM_H_RECTANGLE, 2,
                   TILE_ADAPTER + sFrame / 16 % 4 * ADAPTER_FRAME_TILES, 0);
    else if (sLook.wireless == WIRELESS_MISSING)
        ShowSprite(oam + SPRITE_WIRELESS * 4, WIRELESS_X, WIRELESS_Y, ST_OAM_H_RECTANGLE, 2,
                   TILE_ADAPTER + ADAPTER_MISSING * ADAPTER_FRAME_TILES, 0);
    else
        HideSprite(oam + SPRITE_WIRELESS * 4);
    if (sLook.wireless == WIRELESS_MISSING)
        ShowSprite(oam + SPRITE_NO_ADAPTER * 4, NO_ADAPTER_X, NO_ADAPTER_Y, ST_OAM_H_RECTANGLE, 0, TILE_NO_ADAPTER,
                   0);
    else
        HideSprite(oam + SPRITE_NO_ADAPTER * 4);
    for (i = 0; i < LAMP_COUNT; i++)
    {
        if (sLook.lamps[i] != LAMP_NONE)
            ShowSprite(oam + (SPRITE_LAMPS + i) * 4, LAMP_X + i * LAMP_SPACING, LAMP_Y, ST_OAM_SQUARE, 1, TILE_LAMP,
                       SPRITE_PALETTE_LAMPS + sLook.lamps[i] - LAMP_OFF);
        else
            HideSprite(oam + (SPRITE_LAMPS + i) * 4);
    }
}

// Called by the VBlank interrupt, which runs with the serial and timer
// interrupts enabled (IntrMain lets them interrupt it). It copies nothing
// large: a complete picture is shown by switching layers.
void ScreenVBlank(void)
{
    sFrame++;
    if (sFlip)
    {
        vu16 *palette = (vu16 *)PLTT;

        sLook = sNextLook;
        SetColours(palette + BANK_BANDS * 16, sBandTextColours[sLook.alert], ARRAY_COUNT(sBandTextColours[0]));
        SetColours(palette + BANK_MESSAGE * 16 + 1, sBoxColours[sLook.box], ARRAY_COUNT(sBoxColours[0]));
        palette[BANK_MESSAGE * 16 + COLOUR_DIM] = DIM;
        palette[BANK_MESSAGE * 16 + COLOUR_DIM_SHADOW] = DIM_SHADOW;
        SetColours(palette + BANK_BAND_LOOP * 16 + 1, sBandColours[sLook.alert], ARRAY_COUNT(sBandColours[0]));
        ((vu16 *)OBJ_PLTT)[SPRITE_COLOUR_MORE] = sBoxColours[sLook.box][COLOUR_INK - 1];
        REG_DISPCNT = (REG_DISPCNT & ~(DISPCNT_BG0_ON | DISPCNT_BG1_ON)) | (sBack ? DISPCNT_BG1_ON : DISPCNT_BG0_ON);
        sStale = sChanged;
        sChanged = 0;
        sSyncing = TRUE;
        sBack ^= 1;
        sTiles = sPictureTiles[sBack];
        sFlip = FALSE;
    }
    Animate();
}
