#ifndef GUARD_KIOSK_SCREEN_H
#define GUARD_KIOSK_SCREEN_H

// The sender's screen: a picture of 240x160 pixels, colour bands scrolling
// behind it and sprites in front.
//
// The picture is two background layers of 600 tiles each, one tile for each
// 8x8 cell of the screen, so text and frames can go anywhere to the pixel.
// One layer is shown while the other is drawn; the VBlank after a drawing is
// complete swaps them, so no half-drawn picture is ever seen.
//
// The picture is made of parts, each drawn by a function of the caller's.
// The caller says what each part should show with a key; only the parts
// whose key differs from what the layer being drawn holds are drawn again,
// a few at a time so that drawing never holds up the main loop. Part 0 is
// the background of the whole screen: drawing it clears the picture, so
// every other part is drawn again over it.

#define SCREEN_WIDTH   240
#define SCREEN_HEIGHT  160
#define SCREEN_ROWS    20   // of 8x8 cells
#define SCREEN_PARTS   9

// A part with this key is absent from the picture: nothing is drawn for it.
#define PART_ABSENT 0xFFFFFFFE

// The background palette banks, chosen per row of cells by the background
// part (ScreenClear): windows, text and icons on the bands, and the window
// whose colours change with what it says (the message box, the adapter's).
enum
{
    BANK_WINDOW,
    BANK_BANDS,
    BANK_MESSAGE,
};

// Colours within those banks. Windows (BANK_WINDOW and BANK_MESSAGE) share
// the first seven: the frame's (graphics/kiosk/frame.png) and the text's.
enum
{
    COLOUR_TRANSPARENT,
    COLOUR_OUTLINE,
    COLOUR_HIGHLIGHT,
    COLOUR_BORDER,
    COLOUR_INNER,
    COLOUR_FILL,
};

// How text is drawn: its colour and its shadow, or its edge all round.
enum
{
    INK_LIGHT,      // on the bands
    INK_ALERT,      // on the adapter screen's bands, with an edge
    INK_HEADING,    // headings and the counter, with an edge
    INK_TEXT,       // in a window
    INK_DIM,        // in the message window, less important
    INK_FIRERED,    // in BANK_WINDOW's windows
    INK_LEAFGREEN,
    INK_EMERALD,
    INK_UNAVAILABLE, // in BANK_WINDOW's list: an event the games of the sender's language can't receive
    INK_COUNT
};

// graphics/kiosk/icons.png, drawn in BANK_BANDS's colours
enum
{
    ICON_A,
    ICON_B,
    ICON_L,
    ICON_R,
    ICON_PIP_ON,
    ICON_PIP_OFF,
    ICON_SELECT,
};
#define ICON_SIZE 16
#define BUTTON_SIZE 9       // ICON_A and ICON_B
#define PILL_WIDTH 11       // ICON_L and ICON_R
#define SELECT_WIDTH 16     // ICON_SELECT
#define PIP_SIZE 5

// The message window's colours
enum
{
    BOX_PLAIN,
    BOX_OK,
    BOX_WARN,
    BOX_INFO,
    BOX_ALERT,
    BOX_COUNT
};

enum
{
    LAMP_NONE,
    LAMP_OFF,
    LAMP_ON,
    LAMP_OK,
    LAMP_WARN,
    LAMP_INFO,
};

enum
{
    WIRELESS_NONE,
    WIRELESS_PULSE,     // the adapter is working
    WIRELESS_MISSING,
};

#define LAMP_COUNT 4

// The sprites and colours that go with a picture. The positions are where a
// sprite rests; the VBlank moves the ones that bob.
struct ScreenLook
{
    bool8 alert;            // orange bands, and the band text's alert colours
    u8 box;                 // BOX_*
    s16 cursorY;            // the menu cursor's top, or -1 for none
    bool8 upArrow;          // the list's scroll arrows
    bool8 downArrow;
    bool8 more;             // the marker that another result waits
    u8 lamps[LAMP_COUNT];   // LAMP_*
    u8 wireless;            // WIRELESS_*
};

void ScreenInit(void);

// Says what a part shows (its key) and how to draw it: in the rows of pixels
// from top to bottom - 1, the only ones its function may change.
void ScreenPart(int part, u32 key, void (*draw)(void), int top, int bottom);

// The parts and look given are the picture wanted: it is drawn and shown as
// soon as the main loop has time.
void ScreenShow(const struct ScreenLook *look);

// Called once per main loop, last: draws while the frame has time left.
void ScreenUpdate(void);

// Called by the VBlank interrupt.
void ScreenVBlank(void);

// Drawing, for the parts' functions. x and y are the screen's pixels.

// Clears the picture; rowBanks gives each row of cells its palette bank.
void ScreenClear(const u8 *rowBanks);
void ScreenFill(int left, int top, int right, int bottom, int colour);
void ScreenFrame(int left, int top, int right, int bottom);
void ScreenIcon(int x, int y, int icon);
int ScreenText(int x, int y, int ink, const char *str);  // returns the width inked
int ScreenTextWidth(const char *str);
void ScreenTextCentred(int centre, int y, int ink, const char *str);
void ScreenHeading(int x, int y, int ink, const char *str);  // HEADING_CELL pixels a character

#endif // GUARD_KIOSK_SCREEN_H
