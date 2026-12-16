#include "global.h"
#include "aurora.h"
#include "rfu.h"
#include "link.h"
#include "mg.h"
#include "event_select.h"
#include "kiosk_font.h"
#include "kiosk_screen.h"

// The sender's screens and controls: a menu of the events, the screen shown
// while one is sent, and the one shown when the Wireless Adapter is missing.
// KioskMain is the main loop's only state (sMainCallbacks in data/rodata.s).
//
// Every global is initialised, so it lands in .data: .bss has no room
// (docs/development.md).

enum
{
    STATE_MENU,
    STATE_SENDING,
    STATE_STOPPING,   // no new players: the ones linked are still served
    STATE_NO_ADAPTER,
};

// How a player's link ended, as the message box tells it
enum
{
    RESULT_DELIVERED,
    RESULT_NOT_FOR_GAME,   // the event has no card for the player's game
    RESULT_NOT_FOR_BUILD,  // it has, but not for the language or revision
    RESULT_CANNOT_RECEIVE, // the game's data says it can't take a card
    RESULT_HAD_CARD,
    RESULT_KEPT_CARD,      // the player chose not to replace their card
    RESULT_LOST,
};

// What the server script returns (data/rodata.s): sServerScript_SendCard,
// sServerScript_HasCard, sServerScript_TossDeclined, and
// sServerScript_InvalidGameData, which serves a game without a card too.
#define SERVER_DELIVERED 2
#define SERVER_HAD_CARD  0
#define SERVER_DECLINED  9

// MgState_Server's last step: the script has returned.
#define SERVER_SUBSTATE_DONE 2

#define GAME_COUNT     3
#define ALL_GAMES      ((1 << GAME_COUNT) - 1)

#define SLOT_COUNT 4
#define MAX_DELIVERED 9999

// A result stays up this long when nothing waits behind it, and at least
// this long otherwise, so each can be read.
#define RIBBON_FRAMES     240
#define RIBBON_MIN_FRAMES 60
#define RIBBON_QUEUE_SIZE 8
#define LINE_SIZE         48

// ResetRfu fails after about half a second when no adapter answers.
#define ADAPTER_TRIES 3

// --- Layout ------------------------------------------------------------------
// Every window shows from x LEFT to RIGHT - 1, so the bands show 9 pixels
// either side, and text starts TEXT_IN pixels inside it.
#define LEFT      9
#define RIGHT     231
#define TOP       33        // the list window, the plate and the adapter's window
#define BOTTOM    144       // the list window, the message box and the adapter's window
#define CENTRE    (SCREEN_WIDTH / 2)
#define TEXT_IN   7
#define TEXT_X    (LEFT + TEXT_IN)
#define INSIDE    4         // a window's fill starts this far inside its edge
#define PIP_Y     3         // 4 pixels clear above the heading
#define PIP_GAP   9
#define HEAD_Y    12
#define HINT_Y    147       // its descenders end 2 pixels above the screen's edge
#define HINT_GAP  12        // between the hints of a row
#define ICON_GAP  3         // between a hint's icon and its label
#define PILL_GAP  4         // between a heading's room and the L and R icons
#define SHOULDER_Y (HEAD_Y + 3)

// The menu's list window: LIST_ROWS rows of ROW_HEIGHT pixels. Going down,
// the cursor stops at the 5th row and the list scrolls under it; going up,
// at the 3rd. Left and Right move a page, LIST_ROWS events.
#define LIST_ROWS   7
#define ROW_HEIGHT  14
#define LIST_TEXT_Y (TOP + TEXT_IN)
#define DOWN_STOP   (LIST_ROWS / 2 + LIST_ROWS % 2)
#define UP_STOP     (LIST_ROWS - DOWN_STOP - 1)

// The sending screen: the plate with the event, the players and the
// counter on the bands, the message box.
#define PLATE_BOTTOM   (TOP + 38)
#define PLATE_NAME_Y   (TOP + 6)
#define PLATE_GAMES_Y  (TOP + 20)
#define COUNTER_Y      74
#define LABEL_Y        92
#define COUNTER_CENTRE (RIGHT - TEXT_IN - 26)   // the counter's label's
// The count's cells end where three digits centred over the label do, so a
// fourth digit takes room on the left and every count keeps its right edge.
#define COUNTER_RIGHT  (COUNTER_CENTRE + 3 * HEADING_CELL / 2)
#define BOX_TOP        106
#define LINE_Y(line)   (BOX_TOP + 6 + (line) * 14)

// The adapter screen's lines
#define ADAPTER_PROBLEM_Y 62
#define ADAPTER_WHAT_Y    90
#define ADAPTER_EVENT_Y   104

// Each row of cells' palette bank, on each screen
static const u8 sMenuBanks[SCREEN_ROWS] = {
    [0 ... 3] = BANK_BANDS, [4 ... 17] = BANK_WINDOW, [18 ... 19] = BANK_BANDS,
};
static const u8 sSendingBanks[SCREEN_ROWS] = {
    [0 ... 3] = BANK_BANDS, [4 ... 8] = BANK_WINDOW, [9 ... 12] = BANK_BANDS, [13 ... 17] = BANK_MESSAGE,
    [18 ... 19] = BANK_BANDS,
};
static const u8 sAdapterBanks[SCREEN_ROWS] = {
    [0 ... 3] = BANK_BANDS, [4 ... 17] = BANK_MESSAGE, [18 ... 19] = BANK_BANDS,
};

// The parts of each screen's picture (kiosk_screen.h)
enum
{
    PART_BACKGROUND,
    PART_ROWS,                       // the menu's, LIST_ROWS of them
    PART_POSITION = PART_ROWS + LIST_ROWS,
    PART_PLATE = 1,                  // the sending screen's
    PART_PLAYERS,
    PART_COUNTER,
    PART_LINES,                      // two
    PART_HINT = PART_LINES + 2,
};

// A key's top bits say which screen its background is for.
#define KEY_MENU     (1 << 24)
#define KEY_SENDING  (2 << 24)
#define KEY_ADAPTER  (3 << 24)

struct Ribbon
{
    u8 result;
    char lines[2][LINE_SIZE];
};

struct Game
{
    char code[3];
    u8 ink;
    u16 markX;
    const char *mark;
    const char *name;
};

static const struct Game sGames[GAME_COUNT] = {
    {{'B', 'P', 'R'}, INK_FIRERED, LIST_MARK_X_FIRERED, "FR", "FireRed"},
    {{'B', 'P', 'G'}, INK_LEAFGREEN, LIST_MARK_X_LEAFGREEN, "LG", "LeafGreen"},
    {{'B', 'P', 'E'}, INK_EMERALD, LIST_MARK_X_EMERALD, "E", "Emerald"},
};

// The language letter at the end of a game code, and its short name
struct Language
{
    char letter;
    const char *code;
};

static const struct Language sLanguages[] = {
    {'E', "ENG"},
    {'F', "FRE"},
    {'D', "GER"},
    {'I', "ITA"},
    {'S', "SPA"},
    {'J', "JPN"},
};

// Player names arrive in the games' own character set: these are the
// characters other than A-Z, a-z and 0-9 that the screen's font can show,
// accents dropped. Others show as '?'.
static const u8 sNameCharacters[][2] = {
    {0x00, ' '}, {0x01, 'A'}, {0x02, 'A'}, {0x03, 'A'}, {0x04, 'C'}, {0x05, 'E'},
    {0x06, 'E'}, {0x07, 'E'}, {0x08, 'E'}, {0x09, 'I'}, {0x0B, 'I'}, {0x0C, 'I'},
    {0x0D, 'O'}, {0x0E, 'O'}, {0x0F, 'O'}, {0x10, 'O'}, {0x11, 'U'}, {0x12, 'U'},
    {0x13, 'U'}, {0x14, 'N'}, {0x15, 's'}, {0x16, 'a'}, {0x17, 'a'}, {0x19, 'c'},
    {0x1A, 'e'}, {0x1B, 'e'}, {0x1C, 'e'}, {0x1D, 'e'}, {0x1E, 'i'}, {0x20, 'i'},
    {0x21, 'i'}, {0x22, 'o'}, {0x23, 'o'}, {0x24, 'o'}, {0x25, 'o'}, {0x26, 'u'},
    {0x27, 'u'}, {0x28, 'u'}, {0x29, 'n'}, {0x2A, 'o'}, {0x2B, 'a'}, {0x2D, '&'},
    {0x2E, '+'}, {0x35, '='}, {0x36, ';'}, {0x51, '?'}, {0x52, '!'}, {0x5A, 'I'},
    {0x5B, '%'}, {0x5C, '('}, {0x5D, ')'}, {0x68, 'a'}, {0x6F, 'i'}, {0x85, '<'},
    {0x86, '>'}, {0xAB, '!'}, {0xAC, '?'}, {0xAD, '.'}, {0xAE, '-'}, {0xAF, '.'},
    {0xB0, '.'}, {0xB1, '"'}, {0xB2, '"'}, {0xB3, '\''}, {0xB4, '\''}, {0xB7, 'Y'},
    {0xB8, ','}, {0xB9, 'x'}, {0xBA, '/'}, {0xF0, ':'}, {0xF1, 'A'}, {0xF2, 'O'},
    {0xF3, 'U'}, {0xF4, 'a'}, {0xF5, 'o'}, {0xF6, 'u'},
};
#define NAME_END 0xFF
#define PLAYER_NAME_LENGTH 7

static u8 sState = STATE_MENU;
static bool8 sRedraw = FALSE;
static u8 sCategory = 0;
// Per category: the event the cursor is on, and the first row shown
static u16 sPositions[WONDERCARD_CATEGORY_COUNT] = {0};
static u16 sScrolls[WONDERCARD_CATEGORY_COUNT] = {0};
static u16 sDelivered = 0;
static bool8 sAdapterLost = FALSE;  // the adapter went while sending, rather than being missing at the start

// Per slot of the adapter: whether its player's server session has started,
// whether its result is in, and the colour of its lamp.
static bool8 sServing[SLOT_COUNT] = {0};
static bool8 sReported[SLOT_COUNT] = {0};
static u8 sLamps[SLOT_COUNT] = {0};

// Results not yet shown, the first being the one on screen
static struct Ribbon sRibbons[RIBBON_QUEUE_SIZE] = {0};
static u8 sRibbonCount = 0;
static u8 sRibbonFirst = 0;
static u16 sRibbonTimer = 0;

// The message box's lines, and a key for each that changes with its text
static char sLines[2][LINE_SIZE] = {0};
static u32 sLineKeys[2] = {0};

void KioskMain(void);

static const struct WonderCardCategory *Category(void)
{
    return &gWonderCardIndex.categories[sCategory];
}

static int Shown(int count)
{
    return count < LIST_ROWS ? count : LIST_ROWS;
}

static const char *EventName(u16 event)
{
    return (const char *)gWonderCardIndex.events[event].name;
}

static int GameOf(const u8 *code)
{
    int game;

    for (game = 0; game < GAME_COUNT; game++)
    {
        if (code[0] == sGames[game].code[0] && code[1] == sGames[game].code[1] && code[2] == sGames[game].code[2])
            return game;
    }
    return -1;
}

// Which of the three games the event has a card for, among the games that
// find the sender: the Japanese ones, or the international ones in any of
// their languages.
static u8 EventGames(u16 event)
{
    const struct WonderCardEvent *entry = &gWonderCardIndex.events[event];
    bool8 japanese = gSenderLanguage == SENDER_JAPANESE;
    u8 games = 0;
    int i;

    for (i = entry->firstVariant; i < entry->firstVariant + entry->variantCount; i++)
    {
        const u8 *code = gWonderCardIndex.variants[i].gameCode;
        int game = GameOf(code);

        if (game >= 0 && (code[3] == 'J') == japanese)
            games |= 1 << game;
    }
    return games;
}

static const struct Language *LanguageOf(const u8 *code)
{
    int i;

    for (i = 0; i < (int)ARRAY_COUNT(sLanguages); i++)
    {
        if (code[3] == sLanguages[i].letter)
            return &sLanguages[i];
    }
    return NULL;
}

static int Length(const char *str)
{
    int length = 0;

    while (str[length] != 0)
        length++;
    return length;
}

static char *Append(char *dest, const char *str)
{
    while (*str != 0)
        *dest++ = *str++;
    *dest = 0;
    return dest;
}

// The number, zero-padded to the width given
static char *AppendNumber(char *dest, int value, int width)
{
    int i;

    for (i = width - 1; i >= 0; i--)
    {
        dest[i] = '0' + value % 10;
        value /= 10;
    }
    dest[width] = 0;
    return dest + width;
}

static int Digits(int value)
{
    int digits = 1;

    while (value >= 10)
    {
        value /= 10;
        digits++;
    }
    return digits;
}

// "1 player" or "2 players"
static char *AppendPlayers(char *dest, int count)
{
    dest = AppendNumber(dest, count, Digits(count));
    return Append(dest, count == 1 ? " player" : " players");
}

// The games' names with "and" between them, then " only"
static char *AppendOnly(char *dest, u8 games)
{
    bool8 first = TRUE;
    int game;

    for (game = 0; game < GAME_COUNT; game++)
    {
        if (games & (1 << game))
        {
            if (!first)
                dest = Append(dest, " and ");
            dest = Append(dest, sGames[game].name);
            first = FALSE;
        }
    }
    return Append(dest, " only");
}

static int FirstGame(u8 games)
{
    int game;

    for (game = 0; game < GAME_COUNT && !(games & (1 << game)); game++)
        ;
    return game;
}

// --- Drawing -----------------------------------------------------------------

struct Hint
{
    s8 icon;            // ICON_A, ICON_B, ICON_SELECT, ICON_PIP_OFF as a bullet before a status, or -1
    const char *label;
};

#define MAX_HINTS 3
#define BULLET_Y  2         // the bullet's top below the text's: centred on the capitals

static int IconWidth(int icon)
{
    if (icon == ICON_SELECT)
        return SELECT_WIDTH;
    if (icon == ICON_PIP_OFF)
        return PIP_SIZE;
    return BUTTON_SIZE;
}

// A row of button hints, centred under the windows.
static void DrawHints(const struct Hint *hints, int count, int ink)
{
    int widths[MAX_HINTS];
    int total = HINT_GAP * (count - 1);
    int x, i;

    for (i = 0; i < count; i++)
    {
        widths[i] = ScreenTextWidth(hints[i].label);
        if (hints[i].icon >= 0)
            widths[i] += IconWidth(hints[i].icon) + ICON_GAP;
        total += widths[i];
    }
    x = CENTRE - total / 2;
    for (i = 0; i < count; i++)
    {
        int labelX = x;

        if (hints[i].icon >= 0)
        {
            ScreenIcon(x, HINT_Y + (hints[i].icon == ICON_PIP_OFF ? BULLET_Y : 0), hints[i].icon);
            labelX += IconWidth(hints[i].icon) + ICON_GAP;
        }
        ScreenText(labelX, HINT_Y, ink, hints[i].label);
        x += widths[i] + HINT_GAP;
    }
}

static void ClearHints(void)
{
    ScreenFill(0, HINT_Y, SCREEN_WIDTH, SCREEN_HEIGHT, COLOUR_TRANSPARENT);
}

static void DrawHeading(const char *str, int ink)
{
    ScreenHeading(CENTRE - Length(str) * HEADING_CELL / 2, HEAD_Y, ink, str);
}

static void DrawMenuBackground(void)
{
    const struct WonderCardCategory *category = Category();
    int categories = gWonderCardIndex.categoryCount;
    int left = CENTRE - ((categories - 1) * PIP_GAP + PIP_SIZE) / 2;
    int i;

    ScreenClear(sMenuBanks);
    for (i = 0; i < categories; i++)
        ScreenIcon(left + i * PIP_GAP, PIP_Y, i == sCategory ? ICON_PIP_ON : ICON_PIP_OFF);
    DrawHeading((const char *)category->name, INK_HEADING);
    if (categories > 1)
    {
        ScreenText(LEFT, SHOULDER_Y, INK_LIGHT, "<");
        ScreenIcon(HEADING_LEFT - PILL_GAP - PILL_WIDTH, SHOULDER_Y, ICON_L);
        ScreenIcon(HEADING_RIGHT + PILL_GAP, SHOULDER_Y, ICON_R);
        ScreenText(RIGHT - ScreenTextWidth(">"), SHOULDER_Y, INK_LIGHT, ">");
    }
    ScreenFrame(LEFT, TOP, RIGHT, BOTTOM);
}

// The rows' parts draw the event at this row of the list
static void DrawRow(int row)
{
    u16 event = Category()->firstEvent + sScrolls[sCategory] + row;
    u8 games = EventGames(event);
    int y = LIST_TEXT_Y + row * ROW_HEIGHT;
    int game;

    ScreenFill(LEFT + INSIDE, y - 1, RIGHT - INSIDE, y - 1 + ROW_HEIGHT, COLOUR_FILL);
    // An event without a card for the games that find the sender shows dimmed
    // and without game codes.
    ScreenText(LIST_NAME_X, y, games != 0 ? INK_TEXT : INK_UNAVAILABLE, EventName(event));
    for (game = 0; game < GAME_COUNT; game++)
    {
        if (games & (1 << game))
            ScreenText(sGames[game].markX, y, sGames[game].ink, sGames[game].mark);
    }
}

static void DrawRow0(void) { DrawRow(0); }
static void DrawRow1(void) { DrawRow(1); }
static void DrawRow2(void) { DrawRow(2); }
static void DrawRow3(void) { DrawRow(3); }
static void DrawRow4(void) { DrawRow(4); }
static void DrawRow5(void) { DrawRow(5); }
static void DrawRow6(void) { DrawRow(6); }

static void (*const sDrawRows[LIST_ROWS])(void) = {
    DrawRow0, DrawRow1, DrawRow2, DrawRow3, DrawRow4, DrawRow5, DrawRow6,
};

// "No. 01 of 16", the A hint, or why the event can't be sent, and the
// language SELECT switches
static void DrawPosition(void)
{
    const struct WonderCardCategory *category = Category();
    int width = Digits(category->eventCount) > 2 ? Digits(category->eventCount) : 2;
    bool8 japanese = gSenderLanguage == SENDER_JAPANESE;
    char position[16];
    char *end;
    struct Hint hints[MAX_HINTS];

    end = Append(position, "No. ");
    end = AppendNumber(end, sPositions[sCategory] + 1, width);
    end = Append(end, " of ");
    AppendNumber(end, category->eventCount, width);
    hints[0].icon = -1;
    hints[0].label = position;
    if (EventGames(category->firstEvent + sPositions[sCategory]) != 0)
    {
        hints[1].icon = ICON_A;
        hints[1].label = "Start sending";
    }
    else
    {
        hints[1].icon = -1;
        hints[1].label = japanese ? "No Japanese cards" : "No international cards";
    }
    hints[2].icon = ICON_SELECT;
    hints[2].label = japanese ? "JPN" : "ENG";
    ClearHints();
    DrawHints(hints, MAX_HINTS, INK_LIGHT);
}

static void DrawMenu(void)
{
    const struct WonderCardCategory *category = Category();
    int shown = Shown(category->eventCount);
    int scroll = sScrolls[sCategory];
    struct ScreenLook look = {0};
    int row;

    ScreenPart(PART_BACKGROUND, KEY_MENU | sCategory, DrawMenuBackground, 0, SCREEN_HEIGHT);
    for (row = 0; row < LIST_ROWS; row++)
    {
        int y = LIST_TEXT_Y + row * ROW_HEIGHT;

        ScreenPart(PART_ROWS + row, row < shown ? (category->firstEvent + scroll + row) | gSenderLanguage << 16
                                                : PART_ABSENT,
                   sDrawRows[row], y - 1, y - 1 + ROW_HEIGHT);
    }
    ScreenPart(PART_POSITION, sPositions[sCategory] | category->eventCount << 12 | gSenderLanguage << 24, DrawPosition,
               HINT_Y, SCREEN_HEIGHT);
    look.cursorY = LIST_TEXT_Y + (sPositions[sCategory] - scroll) * ROW_HEIGHT;
    look.upArrow = scroll > 0;
    look.downArrow = scroll + shown < category->eventCount;
    ScreenShow(&look);
}

// The games the event is for, under its name on the plate: all three across
// the plate, or "Emerald only", "FireRed and LeafGreen only" and so on,
// centred.
static void DrawPlateGames(u16 event)
{
    u8 games = EventGames(event);
    char line[LINE_SIZE];
    int widths[GAME_COUNT];
    int total = 0;
    int x = TEXT_X;
    int game;

    if (games != ALL_GAMES)
    {
        AppendOnly(line, games);
        ScreenTextCentred(CENTRE, PLATE_GAMES_Y, sGames[FirstGame(games)].ink, line);
        return;
    }
    for (game = 0; game < GAME_COUNT; game++)
    {
        widths[game] = ScreenTextWidth(sGames[game].name);
        total += widths[game];
    }
    for (game = 0; game < GAME_COUNT; game++)
    {
        ScreenText(x, PLATE_GAMES_Y, sGames[game].ink, sGames[game].name);
        x += widths[game] + (RIGHT - TEXT_IN - TEXT_X - total) / 2;
    }
}

static void DrawPlate(void)
{
    ScreenFill(LEFT + INSIDE, TOP + INSIDE, RIGHT - INSIDE, PLATE_BOTTOM - INSIDE, COLOUR_FILL);
    ScreenTextCentred(CENTRE, PLATE_NAME_Y, INK_TEXT, EventName(gSelectedEvent));
    DrawPlateGames(gSelectedEvent);
}

static int Players(void)
{
    int players = 0;
    int slot;

    for (slot = 0; slot < SLOT_COUNT; slot++)
    {
        if (sLamps[slot] != LAMP_OFF)
            players++;
    }
    return players;
}

// Players connected whose result is not in yet
static int Communicating(void)
{
    int players = 0;
    int slot;

    for (slot = 0; slot < SLOT_COUNT; slot++)
    {
        if (sLamps[slot] == LAMP_ON)
            players++;
    }
    return players;
}

static void DrawPlayers(void)
{
    char line[16];
    char *end;

    end = Append(line, "PLAYERS ");
    end = AppendNumber(end, Players(), 1);
    Append(end, "/4");
    ScreenFill(TEXT_X, LABEL_Y, COUNTER_CENTRE - 30, LABEL_Y + 12, COLOUR_TRANSPARENT);
    ScreenText(TEXT_X, LABEL_Y, INK_LIGHT, line);
}

static void DrawCounter(void)
{
    char digits[5];
    int count = sDelivered > 999 ? 4 : 3;

    AppendNumber(digits, sDelivered, count);
    ScreenFill(COUNTER_RIGHT - 4 * HEADING_CELL, COUNTER_Y, RIGHT, COUNTER_Y + HEADING_CELL, COLOUR_TRANSPARENT);
    ScreenHeading(COUNTER_RIGHT - count * HEADING_CELL, COUNTER_Y, INK_HEADING, digits);
}

static void DrawLine(int line)
{
    int top = line == 0 ? BOX_TOP + INSIDE : LINE_Y(1) - 2;
    int bottom = line == 0 ? LINE_Y(1) - 2 : BOTTOM - INSIDE;

    ScreenFill(LEFT + INSIDE, top, RIGHT - INSIDE, bottom, COLOUR_FILL);
    ScreenText(TEXT_X, LINE_Y(line), INK_TEXT, sLines[line]);
}

static void DrawLine0(void) { DrawLine(0); }
static void DrawLine1(void) { DrawLine(1); }

// B's hint, and which games find the sender: a status, after a bullet, so
// that it doesn't read as part of B's label
static void DrawSendingHint(void)
{
    struct Hint hints[2];

    hints[0].icon = sState == STATE_STOPPING ? -1 : ICON_B;
    hints[0].label = sState == STATE_STOPPING ? "Stopping..." : "Stop";
    hints[1].icon = ICON_PIP_OFF;
    hints[1].label = gSenderLanguage == SENDER_JAPANESE ? "For Japanese games" : "For international games";
    ClearHints();
    DrawHints(hints, 2, INK_LIGHT);
}

static void DrawSendingBackground(void)
{
    ScreenClear(sSendingBanks);
    DrawHeading("NOW SENDING", INK_HEADING);
    ScreenFrame(LEFT, TOP, RIGHT, PLATE_BOTTOM);
    ScreenFrame(LEFT, BOX_TOP, RIGHT, BOTTOM);
    ScreenTextCentred(COUNTER_CENTRE, LABEL_Y, INK_LIGHT, "DELIVERED");
}

// Sets a line of the message box, and its key if its text changed.
static void SetLine(int line, const char *text)
{
    char *dest = sLines[line];
    int i;

    for (i = 0; text[i] == dest[i] && text[i] != 0; i++)
        ;
    if (text[i] == dest[i])
        return;
    Append(dest, text);
    sLineKeys[line]++;
}

// What the message box says when no result is up: true for the moment shown.
static void SetStatus(void)
{
    char line[LINE_SIZE];
    int players = Players();
    int communicating = Communicating();

    if (communicating > 0)
        Append(AppendPlayers(Append(line, "Communicating with "), communicating), "...");
    if (sState == STATE_STOPPING)
    {
        SetLine(0, communicating > 0 ? "Finishing the deliveries under way..."
                                     : "Waiting for the linked players to leave...");
        SetLine(1, "New players can't join.");
    }
    else if (players == 0)
    {
        SetLine(0, "Waiting for players...");
        SetLine(1, "Players: open MYSTERY GIFT on your game.");
    }
    else if (players < SLOT_COUNT)
    {
        SetLine(0, communicating > 0 ? line : "Waiting for more players...");
        SetLine(1, "Players: open MYSTERY GIFT on your game.");
    }
    else
    {
        SetLine(0, "All 4 places are taken.");
        SetLine(1, communicating > 0 ? line : "A place frees up when a player leaves.");
    }
}

static void DrawSending(void)
{
    static const u8 sBoxes[] = {
        [RESULT_DELIVERED] = BOX_OK,
        [RESULT_NOT_FOR_GAME] = BOX_WARN,
        [RESULT_NOT_FOR_BUILD] = BOX_WARN,
        [RESULT_CANNOT_RECEIVE] = BOX_WARN,
        [RESULT_HAD_CARD] = BOX_INFO,
        [RESULT_KEPT_CARD] = BOX_INFO,
        [RESULT_LOST] = BOX_WARN,
    };
    struct ScreenLook look = {0};
    int slot;

    if (sRibbonCount != 0)
    {
        const struct Ribbon *ribbon = &sRibbons[sRibbonFirst];

        SetLine(0, ribbon->lines[0]);
        SetLine(1, ribbon->lines[1]);
        look.box = sBoxes[ribbon->result];
        look.more = sRibbonCount > 1;
    }
    else
    {
        SetStatus();
        look.box = BOX_PLAIN;
    }

    ScreenPart(PART_BACKGROUND, KEY_SENDING, DrawSendingBackground, 0, SCREEN_HEIGHT);
    ScreenPart(PART_PLATE, gSelectedEvent | gSenderLanguage << 16, DrawPlate, TOP, PLATE_BOTTOM);
    ScreenPart(PART_PLAYERS, Players(), DrawPlayers, LABEL_Y, LABEL_Y + 12);
    ScreenPart(PART_COUNTER, sDelivered, DrawCounter, COUNTER_Y, COUNTER_Y + HEADING_CELL);
    ScreenPart(PART_LINES, sLineKeys[0], DrawLine0, BOX_TOP, LINE_Y(1));
    ScreenPart(PART_LINES + 1, sLineKeys[1], DrawLine1, LINE_Y(1) - 2, BOTTOM);
    ScreenPart(PART_HINT, (sState == STATE_STOPPING) | gSenderLanguage << 1, DrawSendingHint, HINT_Y, SCREEN_HEIGHT);
    for (slot = PART_HINT + 1; slot < SCREEN_PARTS; slot++)
        ScreenPart(slot, PART_ABSENT, NULL, 0, 0);

    look.cursorY = -1;
    for (slot = 0; slot < SLOT_COUNT; slot++)
        look.lamps[slot] = sLamps[slot];
    look.wireless = WIRELESS_PULSE;
    ScreenShow(&look);
}

static void DrawAdapter(void)
{
    static const struct Hint sHints[] = {{ICON_A, "Try again"}, {ICON_B, "List"}};

    ScreenClear(sAdapterBanks);
    DrawHeading("NO ADAPTER", INK_ALERT);
    ScreenFrame(LEFT, TOP, RIGHT, BOTTOM);
    ScreenTextCentred(CENTRE, ADAPTER_PROBLEM_Y, INK_TEXT, sAdapterLost ? "The Wireless Adapter was disconnected."
                                                                       : "The Wireless Adapter isn't connected.");
    ScreenTextCentred(CENTRE, ADAPTER_WHAT_Y, INK_DIM, sAdapterLost ? "Paused:" : "Ready to send:");
    ScreenTextCentred(CENTRE, ADAPTER_EVENT_Y, INK_TEXT, EventName(gSelectedEvent));
    DrawHints(sHints, ARRAY_COUNT(sHints), INK_ALERT);
}

static void DrawNoAdapter(void)
{
    struct ScreenLook look = {0};
    int part;

    ScreenPart(PART_BACKGROUND, KEY_ADAPTER | sAdapterLost << 16 | gSelectedEvent, DrawAdapter, 0, SCREEN_HEIGHT);
    for (part = 1; part < SCREEN_PARTS; part++)
        ScreenPart(part, PART_ABSENT, NULL, 0, 0);
    look.alert = TRUE;
    look.box = BOX_ALERT;
    look.cursorY = -1;
    look.wireless = WIRELESS_MISSING;
    ScreenShow(&look);
}

static void Draw(void)
{
    switch (sState)
    {
    case STATE_MENU:
        DrawMenu();
        break;
    case STATE_SENDING:
    case STATE_STOPPING:
        DrawSending();
        break;
    case STATE_NO_ADAPTER:
        DrawNoAdapter();
        break;
    }
}

// --- Results -------------------------------------------------------------------

static char *AppendPlayerName(char *dest, const u8 *name)
{
    int i, j;

    for (i = 0; i < PLAYER_NAME_LENGTH && name[i] != NAME_END; i++)
    {
        u8 c = name[i];
        char ascii = '?';

        if (c >= 0xBB && c <= 0xD4)
            ascii = 'A' + (c - 0xBB);
        else if (c >= 0xD5 && c <= 0xEE)
            ascii = 'a' + (c - 0xD5);
        else if (c >= 0xA1 && c <= 0xAA)
            ascii = '0' + (c - 0xA1);
        else
        {
            for (j = 0; j < (int)ARRAY_COUNT(sNameCharacters); j++)
            {
                if (sNameCharacters[j][0] == c)
                    ascii = sNameCharacters[j][1];
            }
        }
        *dest++ = ascii;
    }
    if (i == 0)
        *dest++ = '?';
    *dest = 0;
    return dest;
}

// The game's name, or its game code when it is not one of the three
static char *AppendGame(char *dest, const u8 *code)
{
    int game = GameOf(code);
    int i;

    if (game >= 0)
        return Append(dest, sGames[game].name);
    for (i = 0; i < 4; i++)
        *dest++ = code[i] >= ' ' && code[i] <= '~' ? code[i] : '?';
    *dest = 0;
    return dest;
}

static void AddRibbon(u8 result, const struct MgLinkGameData *player, u16 event)
{
    struct Ribbon *ribbon;
    const struct Language *language = LanguageOf(player->romHeaderGameCode);
    u8 games = EventGames(event);
    char *end;

    // The queue holds far more than four players can fill while each result
    // is shown for a second; if it ever were full, the oldest gives way.
    if (sRibbonCount == RIBBON_QUEUE_SIZE)
    {
        sRibbonFirst = (sRibbonFirst + 1) % RIBBON_QUEUE_SIZE;
        sRibbonCount--;
        sRibbonTimer = 0;
    }
    ribbon = &sRibbons[(sRibbonFirst + sRibbonCount) % RIBBON_QUEUE_SIZE];
    sRibbonCount++;
    ribbon->result = result;

    // The first line says who, the second what happened to them.
    if (player->romHeaderGameCode[0] == 0)
    {
        Append(ribbon->lines[0], "A TRAINER (game not known)");
    }
    else
    {
        // A Japanese player's name is in kana, which the screen's font lacks.
        if (player->romHeaderGameCode[3] == 'J')
            end = Append(ribbon->lines[0], "A TRAINER");
        else
            end = AppendPlayerName(Append(ribbon->lines[0], "TRAINER "), player->playerName);
        end = Append(end, " (");
        end = AppendGame(end, player->romHeaderGameCode);
        end = Append(end, ", ");
        end = Append(end, language != NULL ? language->code : "???");
        Append(end, ")");
    }
    end = ribbon->lines[1];
    switch (result)
    {
    case RESULT_DELIVERED:
        Append(end, "received the WONDER CARD!");
        break;
    case RESULT_NOT_FOR_GAME:
        if (games != ALL_GAMES)
        {
            end = AppendOnly(Append(end, "can't receive it: "), games);
            Append(end, ".");
        }
        else
        {
            end = AppendGame(Append(end, "can't receive it on "), player->romHeaderGameCode);
            Append(end, ".");
        }
        break;
    case RESULT_NOT_FOR_BUILD:
        Append(end, "can't receive it: no card for this version.");
        break;
    case RESULT_CANNOT_RECEIVE:
        Append(end, "can't receive WONDER CARDS.");
        break;
    case RESULT_HAD_CARD:
        Append(end, "already has this WONDER CARD.");
        break;
    case RESULT_KEPT_CARD:
        Append(end, "kept the WONDER CARD they had.");
        break;
    case RESULT_LOST:
        Append(end, "lost the link before the end.");
        break;
    }
}

// What the server's result means for this player
static u8 ResultOf(u32 param, const struct MgLinkGameData *player, u16 event)
{
    int game;

    switch (param)
    {
    case SERVER_DELIVERED:
        return RESULT_DELIVERED;
    case SERVER_HAD_CARD:
        return RESULT_HAD_CARD;
    case SERVER_DECLINED:
        return RESULT_KEPT_CARD;
    }
    if (!MysteryGift_ValidateLinkGameData((const u8 *)player))
        return RESULT_CANNOT_RECEIVE;
    game = GameOf(player->romHeaderGameCode);
    if (game < 0 || !(EventGames(event) & (1 << game)))
        return RESULT_NOT_FOR_GAME;
    return RESULT_NOT_FOR_BUILD;
}

static void Report(int slot, u8 result, const struct MgLinkGameData *player)
{
    static const u8 sLampStyles[] = {
        [RESULT_DELIVERED] = LAMP_OK,
        [RESULT_NOT_FOR_GAME] = LAMP_WARN,
        [RESULT_NOT_FOR_BUILD] = LAMP_WARN,
        [RESULT_CANNOT_RECEIVE] = LAMP_WARN,
        [RESULT_HAD_CARD] = LAMP_INFO,
        [RESULT_KEPT_CARD] = LAMP_INFO,
        [RESULT_LOST] = LAMP_WARN,
    };

    if (result == RESULT_DELIVERED && sDelivered < MAX_DELIVERED)
        sDelivered++;
    sLamps[slot] = sLampStyles[result];
    sReported[slot] = TRUE;
    AddRibbon(result, player, gSelectedEvent);
    sRedraw = TRUE;
}

// Follows each player's server session after the slot tasks have run: its
// result once the script returns, or a lost link if it ends before that.
static void WatchSlots(void)
{
    int slot;

    for (slot = 0; slot < SLOT_COUNT; slot++)
    {
        struct MgWork *work = (struct MgWork *)gSlotWork[slot];
        const struct MgLinkGameData *player = (const struct MgLinkGameData *)work->server.linkGameData;
        bool8 done = work->state == MgState_Server && work->substate == SERVER_SUBSTATE_DONE;
        u8 lamp;

        if (sSlotCallbacks[slot] == MgServerTask)
        {
            if (work->state == MgState_Server)
                sServing[slot] = TRUE;
            if (done && !sReported[slot])
                Report(slot, ResultOf(work->server.param, player, gSelectedEvent), player);
        }
        else
        {
            if (sServing[slot] && !sReported[slot])
                Report(slot, done ? ResultOf(work->server.param, player, gSelectedEvent) : RESULT_LOST, player);
            sServing[slot] = FALSE;
            // The result's lamp stays until the player leaves.
            if (!((gRfuConnected >> slot) & 1))
                sReported[slot] = FALSE;
        }

        if (!((gRfuConnected >> slot) & 1))
            lamp = LAMP_OFF;
        else if (sReported[slot])
            lamp = sLamps[slot];
        else
            lamp = LAMP_ON;
        if (lamp != sLamps[slot])
            sRedraw = TRUE;
        sLamps[slot] = lamp;
    }
}

static void UpdateRibbons(void)
{
    if (sRibbonCount == 0)
        return;
    sRibbonTimer++;
    if (sRibbonTimer >= RIBBON_FRAMES
     || (sRibbonTimer >= RIBBON_MIN_FRAMES && (sRibbonCount > 1 || sState == STATE_STOPPING)))
    {
        sRibbonFirst = (sRibbonFirst + 1) % RIBBON_QUEUE_SIZE;
        sRibbonCount--;
        sRibbonTimer = 0;
        sRedraw = TRUE;
    }
}

// --- States ----------------------------------------------------------------------

static void ClearSlots(void)
{
    int slot;

    for (slot = 0; slot < SLOT_COUNT; slot++)
    {
        ResetSlotCallbacks(slot);
        ResetSlotStats(slot);
        gSlotData[slot].state = 0;
        sServing[slot] = FALSE;
        sReported[slot] = FALSE;
        sLamps[slot] = LAMP_OFF;
    }
    sRibbonCount = 0;
    sRibbonFirst = 0;
    sRibbonTimer = 0;
}

// Wakes the adapter and starts looking for players, as the base's slot task
// set-up does, but returns FALSE when no adapter answers, where the base
// would stop for good.
static bool8 StartAdapter(void)
{
    int tries;

    ClearSlots();
    UpdateHourly(TRUE);
    for (tries = 0; tries < ADAPTER_TRIES; tries++)
    {
        if (ResetRfu())
            return TRUE;
    }
    return FALSE;
}

static void StartSending(void)
{
    if (StartAdapter())
        sState = STATE_SENDING;
    else
        sState = STATE_NO_ADAPTER;
    sRedraw = TRUE;
}

static void ShowMenu(void)
{
    int i;

    // The menu opens on the event last sent, or the first at power on.
    for (i = 0; i < gWonderCardIndex.categoryCount; i++)
    {
        const struct WonderCardCategory *category = &gWonderCardIndex.categories[i];

        if (gSelectedEvent >= category->firstEvent && gSelectedEvent < category->firstEvent + category->eventCount)
        {
            sCategory = i;
            sPositions[i] = gSelectedEvent - category->firstEvent;
        }
    }
    sState = STATE_MENU;
    sRedraw = TRUE;
}

static void StopSending(void)
{
    StopRfu();
    ClearSlots();
    ShowMenu();
}

// Moves the cursor one event, as the games' lists do: it moves along the rows
// until the DOWN_STOP or UP_STOP row, then the list scrolls under it, until
// the list's end shows. Past either end it goes round to the other, unless
// wrap is FALSE.
static void MoveCursor(int *scroll, int *position, int count, bool8 down, bool8 wrap)
{
    int shown = Shown(count);
    int row = *position - *scroll;

    if (down)
    {
        if (*position == count - 1)
        {
            if (wrap)
                *scroll = *position = 0;
            return;
        }
        if (*scroll == count - shown || row < DOWN_STOP)
        {
            (*position)++;
        }
        else
        {
            (*scroll)++;
            (*position)++;
        }
    }
    else
    {
        if (*position == 0)
        {
            if (wrap)
            {
                *scroll = count - shown;
                *position = count - 1;
            }
            return;
        }
        if (*scroll == 0 || row > UP_STOP)
        {
            (*position)--;
        }
        else
        {
            (*scroll)--;
            (*position)--;
        }
    }
}

static void MenuInput(void)
{
    const struct WonderCardCategory *category = Category();
    int count = category->eventCount;
    int position = sPositions[sCategory];
    int scroll = sScrolls[sCategory];
    int categories = gWonderCardIndex.categoryCount;
    int i;

    if (gKeysNew & A_BUTTON)
    {
        // An event without a card for the games that find the sender is not
        // sent: the hint line says why.
        if (EventGames(category->firstEvent + position) == 0)
            return;
        gSelectedEvent = category->firstEvent + position;
        sDelivered = 0;
        StartSending();
        return;
    }
    // The language changes here only, never while sending: a game linked
    // in one language would lose the sender.
    if (gKeysNew & SELECT_BUTTON)
    {
        gSenderLanguage = gSenderLanguage == SENDER_JAPANESE ? SENDER_ENGLISH : SENDER_JAPANESE;
    }
    else if (gKeysNew & L_BUTTON)
    {
        sCategory = (sCategory + categories - 1) % categories;
    }
    else if (gKeysNew & R_BUTTON)
    {
        sCategory = (sCategory + 1) % categories;
    }
    else if (gKeysRepeat & (DPAD_UP | DPAD_DOWN))
    {
        MoveCursor(&scroll, &position, count, (gKeysRepeat & DPAD_DOWN) != 0, TRUE);
    }
    else if (gKeysRepeat & (DPAD_LEFT | DPAD_RIGHT))
    {
        for (i = 0; i < Shown(count); i++)
            MoveCursor(&scroll, &position, count, (gKeysRepeat & DPAD_RIGHT) != 0, FALSE);
    }
    else
    {
        return;
    }
    if (Category() == category)
    {
        sPositions[sCategory] = position;
        sScrolls[sCategory] = scroll;
    }
    sRedraw = TRUE;
}

static void Serve(void)
{
    SlotTasks_Main();
    if (gRfuFatalError)
    {
        // The adapter stopped answering: RfuMain no longer resets the
        // cartridge for this (patches/), so the player can plug it back in.
        ClearSlots();
        sAdapterLost = TRUE;
        sState = STATE_NO_ADAPTER;
        sRedraw = TRUE;
        return;
    }
    WatchSlots();
    UpdateRibbons();
    if (sState == STATE_SENDING && (gKeysNew & B_BUTTON))
    {
        // Players already linked finish; the adapter stops taking new ones.
        rfu_LMAN_stopManager(FALSE);
        sState = STATE_STOPPING;
        sRedraw = TRUE;
    }
    if (sState == STATE_STOPPING && gRfuConnected == 0 && sRibbonCount == 0)
        StopSending();
}

static void NoAdapterInput(void)
{
    if (gKeysNew & A_BUTTON)
    {
        StartSending();
        if (sState == STATE_SENDING)
            sAdapterLost = FALSE;
    }
    else if (gKeysNew & B_BUTTON)
    {
        sAdapterLost = FALSE;
        StopSending();
    }
}

void KioskMain(void)
{
    if (GetMainStateChanged())
    {
        ScreenInit();
        ShowMenu();
    }
    else
    {
        switch (sState)
        {
        case STATE_MENU:
            MenuInput();
            break;
        case STATE_SENDING:
        case STATE_STOPPING:
            Serve();
            break;
        case STATE_NO_ADAPTER:
            NoAdapterInput();
            break;
        }
    }
    if (sRedraw)
    {
        sRedraw = FALSE;
        Draw();
    }
    ScreenUpdate();
}
