# Development notes

## Repository layout

| Path | What it is |
|---|---|
| `external/pokeaurora` | Submodule: the sender base, a decompiled distribution cartridge. Never built in place. |
| `external/gblink-wondercards` | Submodule: GB-Link's cards, as `.wc3` files under `wc3/`, and the games' addresses the card maker reads (`tools/native-cards/roms.mjs`). Read in place. |
| `cardmaker/` | The card maker: builds the official event cards and the Starter Egg from descriptions (its own [README](../cardmaker/README.md)). |
| `Makefile` | The pipeline. |
| `patches/*.patch` | Our changes to the base (see [The sender's screens](#the-senders-screens) and [The card server](#the-card-server)). |
| `overlay/` | New files copied over the base tree, laid out like it: `src/`, `include/`, `data/`, `graphics/`. |
| `cards/events.tsv` | The event manifest: the sender's menu. |
| `tools/combine_cards.py` | Combines the card maker's cards and GB-Link's into the tree the packer reads. |
| `tools/pack_cards.py` | The card packer. |
| `tools/kiosk_font.py` | The sender's fonts, and the room its screens give text, for the ROM and the packer. |
| `tools/make_bps.py` | Creates and applies BPS patches: the release's patch (see [Making the release patch](#making-the-release-patch)). |
| `tests/` | The packer's, the combiner's and the BPS tool's tests, and in `tests/link/` the link tests and the screen captures. |
| `docs/demo.gif` | The README's demo, with the two scripts that play it (`demo-sender.txt`, `demo-emerald.txt`). |
| `build/` | Everything built (ignored by git): `cards/` (the card maker's cards and the combined tree), `sender/` and `baseline/` trees, `sender.gba`, `gen3-wireless-wondercards.bps`, `patch-tree/`, `link-test/`, `screens/`, and `tools/` with the agbcc checkout and install. |

## The pipeline

`gmake` (GNU Make 3.82 or later) first makes the card tree (`gmake cards`):

- The card maker builds the official event cards (`cardmaker/events`) and
  the Starter Egg (`cardmaker/extras`) into `build/cards/cardmaker/`, when
  anything it reads has changed since it last did: its code, data and
  descriptions, and the submodule's `roms.mjs`. So the cards it packs are
  never older than their sources, and a fresh checkout builds them with
  everything else.
- `tools/combine_cards.py` makes `build/cards/wc3/`, a link to every card of
  the card maker and to every GB-Link card the card maker does not rebuild.
  A card maker card rebuilds a GB-Link card when it takes its flag ID: it
  must keep it in every build both have (the card maker's registry,
  `cardmaker/data/flag_ids.tsv`, gives the rebuilds 1046 to 1073, the GB-Link
  cards' own IDs), and the GB-Link card is then left out of every build. Two
  cards of the two trees may not share a label. Nothing is copied.

Then it runs these steps into `build/sender`, from scratch each time:

1. Export the base submodule's checked-out commit with `git archive`, so
   nothing in the submodule's working tree takes part and nothing is built
   inside it.
2. Link `tools/agbcc` in the exported tree to `$(AGBCC)`.
3. Apply `patches/*.patch` in name order with `git apply`. A patch is a
   unified diff with paths relative to the base tree's root and one leading
   component (`a/`, `b/`), as `git diff` writes it in a checkout of the base.
4. Copy `overlay/` over the tree, and write the sender's font headers into it
   (`tools/kiosk_font.py`, see [Drawing](#drawing)).
5. Pack the combined card tree into the base tree (`data/wondercards.s`,
   `data/wondercards/*.bin`, `include/wondercards.h`), assemble
   `data/wondercards.s` with the base's own rule and compile the header with
   agbcc, so a change that either would reject fails here.
6. Run the base's build and copy its ROM to `build/sender.gba`, which must
   be exactly the cartridge's 4 MiB: the base pads its ROM to that size, and
   would leave a larger one as it is. With every card the ROM uses about
   2.83 MB, of which the card index and payloads are 1.98 MB, so about 1.37 MB
   are free.

`gmake baseline` runs the same steps into `build/baseline` without patches or
overlay and checks the ROM's SHA-1 against the original's
(`94a21d133e3f1b1a2129f450a9bc753d12c13b09`). It guards the pipeline itself:
it must pass whatever the patch set holds. The card data is packed there too
but doesn't change that ROM: only our patch links it.

## Making the release patch

A release ships a BPS patch from the original cartridge's ROM to the sender,
never the ROM (README.md, "Getting the ROM"). To make it, give `gmake patch`
a dump of the cartridge:

```fish
gmake patch AURORA_ROM="/path/to/JPAJ - Aurora Ticket (USA).gba"
```

It refuses a missing `AURORA_ROM`, or a file without the original's SHA-1
(the one `gmake baseline` checks), before building anything. Then it builds
`build/sender.gba` with `gmake`, and `tools/make_bps.py create` makes the
patch, applies it to the dump to check that the result is `build/sender.gba`
byte for byte, and only then writes it to
`build/gen3-wireless-wondercards.bps`, in a few seconds. The patch is about
144 KB.

`tools/make_bps.py` is a BPS creator and applier in plain Python. It writes
in-place runs as SourceRead, moved ones as SourceCopy and repeats within the
ROM as TargetCopy, found through an index of 6-byte blocks, and checks all
three CRC32s when applying. It refuses a patch that would make a file over
32 MiB (the GBA's cartridge space) or that holds an overlong number, and
`create` writes a patch only once applying it gives the target.
`python3 tools/make_bps.py apply DUMP PATCH OUT` applies a patch without any
other tool.

## Base build quirks

- GNU Make 3.82 or later: Apple's make 3.81 picks the wrong pattern rule. The
  pipeline refuses to run under 3.81.
- The preprocessor must be GNU cpp (`arm-none-eabi-cpp`); Apple's `cpp`
  fails. It also needs `-std=gnu17`: GCC 15 and later default to C23, under
  which a base header chooses a prototype agbcc rejects. The pipeline passes
  `CPP="arm-none-eabi-cpp -std=gnu17"` to the base's make.
- agbcc must be at `tools/agbcc` in the base tree, laid out as pret/agbcc's
  `install.sh` installs it (`bin/agbcc`, `bin/agbcc_arm`, `include/`,
  `lib/libgcc.a`, `lib/libc.a`). The pipeline links it there from `AGBCC`
  (default `build/tools/agbcc`, which `gmake agbcc` builds from a pinned
  commit). Set `AGBCC` in the environment or on the make command line to use
  another install.
- The build doesn't need the original ROM; only the base's comparison helper
  scripts read it.

## Adding to the base

- New objects go at the end of `OBJS` in `objs.mk` (through a patch). A
  `data/*.s` file that uses `.incbin` gets dependency tracking from the base
  Makefile, and goes through `tools/preproc.py` with `charmap.txt`, so
  `.string` there is encoded in the games' character set (the sender's own
  screens use `.asciz`).
- The linker script needs no change for code or read-only data. About 1.37 MB
  of the 4 MB image is free; the packed cards take about 1.98 MB.
- `.data` is copied to EWRAM at start-up and ends at about 0x020315F8; the
  heap's `end` is 0x02038000, so about 27 KB of EWRAM is left for new
  globals.

Two traps in the linker script (`ld/aurora.ld`) for C work:

- It ends with a catch-all `/DISCARD/ : { *(*); }`. Any section other than
  `.text`, `.rodata`, `.data` or `.bss` is dropped without a word, so data
  placed in a custom section (or one the compiler names otherwise) silently
  disappears.
- `.bss` is a fixed 0xD8-byte window at 0x03002428 that ends exactly where the
  wireless library's fixed-address state begins (`ld/syms.ld`). A new
  zero-initialised global lands in `.bss` and silently overlaps that state.
  Give new globals an initial value so they land in `.data` (copied to EWRAM
  at start-up), or give them an address explicitly in `ld/syms.ld`. agbcc
  puts any explicitly initialised global in `.data`, `= 0` included.

## Developing the patches

All our changes to existing base files are in `patches/`; files of our own go
in `overlay/`, which is copied over the tree as it is. To change the patches:

```fish
gmake patch-tree
```

exports the base to `build/patch-tree`, makes it a git repository whose index
holds the original files, and applies `patches/*.patch` to its working tree.
Edit the files there, then write the patch set back from the repository root:

```fish
git -C build/patch-tree diff --no-color --no-ext-diff --src-prefix=a/ --dst-prefix=b/ > patches/0001-serve-wonder-cards.patch
```

and run `gmake` to build with it. `gmake patch-tree` starts again from the
committed patches, so write the diff back before running it again. A patch
holds as little of the base as it can: change what is needed and leave the
rest, so the patch carries little of the decompiled source.

## The sender's screens

`overlay/src/kiosk.c` (menu, sending, results, adapter) and
`overlay/src/kiosk_screen.c` (pictures, text, sprites, palettes) replace the
base's screens. The patch only hooks them in:

- `sMainCallbacks` in `data/rodata.s` runs `KioskMain` in place of the title
  screen, as the main loop's only state: the base's slot task state, whose
  set-up waits for the adapter and stops for good when it is missing, is
  never entered. `KioskMain` calls the base's `SlotTasks_Main` itself while
  sending.
- `VBlankIntr` (`src/main.c`) calls `ScreenVBlank` where it updated the base's
  sending screen, and `InitMain` no longer fades the base's artwork in.
- `RfuMain` (`src/rfu.c`) returns at once after a fatal adapter error, where
  it reset the cartridge: the sender shows the adapter as lost instead.
- `sExpiryDate` (`data/rodata.s`) is 0xFF for every field, so the sender never
  expires: the base reset itself every frame once a cartridge's clock read 1
  January 2000 or later, which any clock set today does.
- `objs.mk` links the new objects.

The base's screens and artwork (`src/ui.c`, `data/graphics.s`) stay linked:
nothing shows them any more, but other base code still refers to them and
removing them would copy much more of the base into the patch.

### Menu

The categories and events come from the packed index
(`gWonderCardIndex.categories`, `.events`), so the menu takes any count the
packer accepts: up to 15 categories, a dot each above the heading, and up to
999 events in one. The list window shows 7 rows. Each category keeps the
event its cursor is on and the first row it shows (`sPositions`,
`sScrolls`, in RAM until power-off). The list moves as the games' lists do
(`MoveCursor`): going down, the cursor moves down the rows until the 5th,
then the list scrolls under it until its last event shows; going up, the same
with the 3rd row; Up and Down go round past either end. Left and Right take 7
such steps without going round, so the cursor keeps its row. Held, a button
repeats after 30 frames, then every 10 (the base's `ReadKeys`).

Each row ends with the codes of the games the event has a card for, worked
out from its variants, each code in its own column so they line up. The
arrows on the window's edge show when there are events above or below the
rows shown. `gSelectedEvent` is set only when A starts sending, while the
adapter is stopped, so it never changes while a game is served.

### Sending

Starting wakes the adapter as the base's slot task set-up does
(`ResetSlotCallbacks`, `ResetSlotStats`, `UpdateHourly(TRUE)`, `ResetRfu`),
three tries of about half a second each; if none answers, the screen says
the adapter was not found. Each frame then runs `SlotTasks_Main` and watches
the four slots (`WatchSlots`): a slot whose callback is `MgServerTask` with
its server in `MgState_Server` is a player being served; when the server's
script returns (substate 2) its `server.param` is the result: 2 delivered, 0
the card already held, 9 the player kept their card, anything else no card
for this game. The last is told apart with the player's game data: data the
games' check refuses, a game the event has no card for, or a game it has but
not for this language or revision. A session that ends before its script
returns is a lost link. Nothing in the server is changed for this.

A place frees up however its player went (the session over, whatever its
result, or the link lost), and the next game to link takes it. Every way a
player goes clears their slot in `ClearRfuSlot` (`src/rfu.c`), where the
patch also clears the acknowledgement the slot still owed (`gRfuAckSlots`,
set when the server tells the game to close the link) and its timeout
count. The base kept them, so its acknowledgement check (`RfuCheckAcks`)
counted the next player in that place as not answering and dropped them a
few frames after they linked, before they were served.

A game that leaves is first a lost link to the wireless library
(`linkLossSlotFlag`), which waits for it to come back (the link manager's
recovery, 120 of its calls: about a second, or two while no player linked
answers), and only then let go. The base
sent nothing at all while any link was lost (`RfuSendNextSlot`): the other
players waited, a game that linked meanwhile could not give its name and
was refused a second later, and the disconnect of the player gone
(`RfuDisconnectLost`), which waits for an exchange the players still there
have all acknowledged, came only after its 255-call fallback. A place came
free about 190 frames after its player left, and a game looking for the
sender around then was dropped. The patch leaves only the lost slot out of
the exchange (`RfuSendNextSlot`) and out of the acknowledgements the others
are waited for (`RfuCheckAcks`): the others are still served, a game that
links is heard and taken, and the place is let go at the next exchange
after its player is. A player who leaves after being told to close the
link is let go by the acknowledgement check once they have missed 4
exchanges, or when the recovery ends, whichever comes first; one whose link
is lost during their session keeps the recovery as before, and if the link
comes back, the packet they had not acknowledged is sent again.

A player can also stay linked and stop acknowledging. The base made the same
exchange again (`gRfuRetransmit`) until every player had acknowledged it, so
one silent player stopped everyone, without limit. The patch makes an
exchange again only if no player answered. Otherwise the others go on, and
the packet of a player who did not acknowledge it is kept and sent again on
their turn (`RfuStoreUNIRecv`). A player who misses 120 exchanges in a row
(`SILENT_EXCHANGES_MAX`, over a second) is let go. The exchanges cannot
simply be repeated that long first: in the rig's emulator, what the other
games send in the meantime is lost, and their sessions with it.

What a game sends is not trusted:

- The wireless library refuses a packet longer than the sender takes, or one
  that arrives before the last was read, and reports it as it reports an
  adapter that failed (`LMAN_MSG_REQ_API_ERROR`). The base restarted for
  either; here it would stop the sending for everyone with the adapter shown
  as lost. The patch drops the packet and goes on (`RfuLmanCallback`). An
  ordinary game could cause it, with an exchange made again.
- The library checked the whole size of a game's longer transfers (NI: its
  name, for one) but not where each piece goes, which the game's own numbers
  decide, so a game could write over the sender's memory. The patch takes a
  piece only if it fits (`rfu_STC_NI_fits`, `src/librfu_rfu.c`); a transfer
  with one that doesn't never ends, and its game is let go after 10 seconds.

Two more things outlasted the player they were for. A disconnect the sender
had asked for (`gRfuDisconnectRequest`) is now cleared with the slot, or it
would fall on the next player. And the reset of an adapter nobody has linked
to for 600 calls (`RfuCheckReset`) waits while a game has a place but has not
given its name yet; a game that never does loses its place in a second.

In the rig's emulator a game that leaves frees its place in the adapter at
once, and the next game to link is given that place; the adapter, as
documented, keeps it until the sender disconnects it, and gives the next
game another. While the library still holds the place, it would take a game
given it for the player coming back, so in emulation a game linking during
a recovery may be served as the player who left. The link tests don't
reach that case.

The beacon says whether the sender is full (`startedActivity` in its game
name, set when all four places are taken). A game that finds a full sender
keeps searching and links once a place is free; one that finds it free asks
to link about 2 seconds into its search, and if the place is gone by then it
is refused, says the link was dropped and goes back a menu, where the player
can try again. The base updated the beacon on a timer only, every 54 calls
of `RfuUpdateGameData` (`src/rfu.c`), about a second, so it went on calling
itself free after the last place was taken. The patch also updates it as
soon as the sender becomes full or stops being, even while a player's link
is lost, and keeps the timer. A game
that asks before the new beacon is heard, within about the half second after
the last place is taken in the rig's emulator, is still refused.

Results queue for the message box (8 at most; more than four players can't
fill it): one alone stays 4 seconds, one with others waiting behind it 1
second, with a marker in the box's corner. The count of deliveries goes to 4
digits after 999 and stops at 9999; it ends on the same column whatever its
digits, where three centred over DELIVERED end, so a fourth takes room on the
left. The player's name is converted from the
games' character set to the screen's ASCII font, accents dropped and other
characters shown as `?`; the language is the game code's last letter.

The message box's colour and wording, after a player:

| Result | Box | First line | Second line |
|---|---|---|---|
| Delivered | green | `TRAINER NAME (Game, LNG)` | `received the WONDER CARD!` |
| No card for the game | amber | same | `can't receive it: Emerald only.`, `... FireRed and LeafGreen only.` and so on; `can't receive it on CODE.` for a game that is none of the three when the event is for all three |
| No card for the build | amber | same | `can't receive it: no card for this version.` |
| Game data refused | amber | same | `can't receive WONDER CARDS.` |
| Already had it | blue | same | `already has this WONDER CARD.` |
| Kept their card | blue | same | `kept the WONDER CARD they had.` |
| Link lost | amber | same, or `A TRAINER (game not known)` before its game data came | `lost the link before the end.` |

A Japanese game's player is named `A TRAINER (Game, JPN)`: their name is in
kana, which the screen's font doesn't have.

and between results, in white, true for the moment shown: a player counts as
linked while their lamp is lit, and as being served until their result is
in, so a player with a result who has not left yet is linked but not served:

| State | First line | Second line |
|---|---|---|
| No player linked | `Waiting for players...` | `Players: open MYSTERY GIFT on your game.` |
| 1 to 3 linked, N of them being served | `Communicating with N players...` (`1 player`) | same |
| 1 to 3 linked, none being served | `Waiting for more players...` | same |
| 4 linked | `All 4 places are taken.` | `Communicating with N players...`, or `A place frees up when a player leaves.` |
| Stopping, N being served | `Finishing the deliveries under way...` | `New players can't join.` |
| Stopping, none being served | `Waiting for the linked players to leave...` | same |

Every line fits its box at its widest. Text starts at x 16; the first line
has room for 208 pixels and the second for 199, which keeps 2 pixels clear of
the marker. A 7-letter name of the font's widest letters on LeafGreen,
`TRAINER WWWWWWW (LeafGreen, ENG)`, takes 178; the widest second line,
`can't receive it: LeafGreen and Emerald only.`, 195.

B calls `rfu_LMAN_stopManager(FALSE)`, which ends the search for new players
and keeps the links there are. The sender keeps serving until no player is
linked and no result waits, then stops the adapter (`StopRfu`) and returns to
the menu.

### Adapter

Missing when sending starts, the adapter screen says `The Wireless Adapter
isn't connected.` and `Ready to send:` the event. A fatal adapter error
(`gRfuFatalError`, set by the link manager when the adapter stops answering)
pauses sending on the same orange screen, which then says `The Wireless
Adapter was disconnected.` and `Paused:`. A tries again
with `ResetRfu`, which soft-resets the adapter and checks its ID: the base
does the same to start up (up to 14 tries) and after its periodic save, so a
re-plugged adapter is found again without switching off. The count is kept.
B stops the adapter and returns to the menu. In emulation the error is
raised by writing `gRfuFatalError`; pulling the adapter on hardware has not
been tested.

### Languages

A Wireless Adapter broadcasts one beacon, and the games look for different
ones: the international games (English, French, German, Italian, Spanish)
for a distributor whose serial number is 0x7F7D, the Japanese games only for
0x7F7F. So the sender serves one or the other, as `gSenderLanguage` says
(`overlay/src/event_select.c`): `SENDER_ENGLISH` (2, at power on) or
`SENDER_JAPANESE` (1). The value is also the language the sender tells the
games it has: in its beacon's game name (`SetRfuGameData`, `src/misc.c`)
and in the link player block it sends each game (`MgInitServerInfo`,
`src/mg.c`, at 0x1A of its body), as the reference distributor does. The
beacon's serial number (`SenderSerialNo`) is read when the adapter starts
(`InitRfuParams`) and each time the beacon is updated (`RfuUpdateGameData`,
`src/rfu.c`). Children are accepted by their own serial number, which is
0x0002 for the Japanese games as for the international ones (Japanese
Emerald's adapter set-up has it; the Japanese FireRed and LeafGreen are not
checked).

SELECT in the menu switches the language, for every section, until it is
switched again; it is never switched while sending, where a linked game
would lose the sender. The menu's hint line shows it (ENG or JPN), and the
sending screen's says which games find the sender ("For international
games", "For Japanese games"), after a bullet that sets it apart from B's
hint. The game codes of a row, the plate's games
line and the results' "only" lines count only the cards of the chosen
language's builds (`EventGames`). An event with none shows dimmed and without
codes (`INK_UNAVAILABLE`), the hint line says why in place of A's ("No
Japanese cards"), and A doesn't send it.

After connecting the protocol is the same for both. The Japanese games' card
is 164 bytes, and goes with that length (`cardSize`, below). A player who
declines to replace their card is sent the result "communication canceled"
and the game prints its own message, in its own language: つうしんを
キャンセル しました in Japanese Emerald.

What was tested on Japanese games: Japanese Emerald, in emulation, by
`tests/link/test_japanese.py` (below). What was not: Japanese FireRed and
LeafGreen (no dump in the rig; that they look for 0x7F7F too comes from the
reference distributor), and any game on real hardware.

### Drawing

Mode 0. Two backgrounds are whole pictures: 600 tiles each (30 x 20 cells,
the tilemap giving each cell its own tile), BG0 in character block 0 and BG1
in block 2. One is shown while the other is drawn; a complete picture is
shown by switching which background is on, in VBlank, with that picture's
palettes. BG2 holds the colour bands: a loop of 32 tile rows in character
block 3, moved 2 pixels down every second frame by its scroll register. The
cursor, the scroll arrows, the marker, the wireless icon and the lamps are
sprites, placed each VBlank. The wireless icon is the Wireless Adapter
plugged into the top edge of a GBA, between its L and R buttons, with three
arcs above it: a 32 x 16 sprite at (211, 12), drawing 24 pixels wide, whose
four frames light 0 to 3 arcs, inner first, 16 frames each. When the adapter
is missing, the adapter shows dimmed with a red x above it, where the arcs
were. Nothing large is copied in VBlank and no DMA or BIOS copy is used:
both would hold off the serial and timer interrupts the wireless library
needs, while `IntrMain` lets those interrupt the VBlank handler.

A screen is a set of parts (`ScreenPart`): the background (bands, windows,
heading), the 7 list rows and the position line on the menu; the plate, the
players, the counter, each line of the message box and the hint while
sending. Each part has a key that changes when what it shows does (an
event's number, the count, a line's text). `ScreenUpdate`, at the end of
each main loop, first makes the picture to draw the same as the one shown,
a row of cells at a time where the last picture changed, then draws only the
parts whose key differs from what that picture holds. When every part is
drawn, the next VBlank shows it. So a half-drawn picture is never seen, and
moving the cursor redraws only the position line, scrolling the 7 rows.

Drawing gives way to the link. It draws a step at a time (a glyph, an icon, a
row of pixels or of cells) and checks the time before each: it draws from
the VBlank the main loop started in up to line 120 of the next frame
(`DRAW_LAST_LINE`). A part left unfinished is drawn again from its start in
the next main loop, skipping the steps it drew already: its draw function
does the same steps for the same key. Measured in the rig's emulator (gpSP,
with the cartridge's wait states), a glyph with its shadow
takes about 2,000 cycles, a heading glyph 8,700, a row of the window's frame
1,300 and a row of cells cleared 4,400; the longest step is a heading glyph,
7 lines. A list of 7 rows takes about 400 lines, so a scroll shows on the
4th frame and a held button's moves, every 10 frames, each show.

With four games served at once (`test_connections_at_once...`), 4,052
frames: the main loop ran late on 211 frames whether the sender drew its
screens, drew nothing at all, or held the bands still; with the message box
redrawn every frame, on 212, none of them with a VBlank passing while it
drew. The latest a step ended was line 141, 19 lines before VBlank. The
delay is the link's own.

Text comes in two fonts, both drawn from tables `tools/kiosk_font.py`
generates from `overlay/graphics/kiosk/` into `include/kiosk_glyphs.h`:

- `font.png`, proportional, ASCII 32 to 127 in 8 x 12 cells: colour 2 is ink,
  colour 1 the rest of the glyph's width. Its rows are pre-rendered as 4-bit
  pixels with the shadow (right, down, and right and down) beside the ink,
  so a glyph's row is two masked writes; edged text, used on the adapter
  screen's bands, is pre-rendered the same way with an edge all round.
- `heading.png`, 5 x 7 capitals and punctuation in 8 x 8 cells, drawn
  doubled in a 16 x 16 cell with an edge all round, for headings and the
  counter.

The same script writes `include/kiosk_font.h`, the room the screens give the
manifest's names (where a menu row's name starts, the columns of its game
codes, the heading's room), and the card packer measures names with its
functions, so a name it accepts is one the screen has room for.

The window frame (`frame.png`, 16 x 16, its middle stretched), the button,
shoulder and category icons (`icons.png`), the sprites (`sprites.png`: the
cursor, arrows, marker and x), the wireless icon's frames (`adapter.png`,
32 x 16 each, one under the other: its tiles come in the order a 32 x 16
sprite reads them) and the lamp (`lamp.png`) are drawn for this project. Colours are 15-bit values in
`kiosk_screen.c`: palette bank 0 for the windows, 1 for text on the bands
(the adapter screen's alert colours swapped in), 2 for the message box in its
colour of the moment, 3 for the bands.

## The card server

`patches/0001-serve-wonder-cards.patch` and `overlay/` change the base's card
server (`src/mg.c`, its script `sCardServerScript` in `data/rodata.s`) so that
it serves the packed cards, a card chosen for each receiving game:

- `overlay/src/event_select.c` holds `gSelectedEvent`, the index in the
  manifest of the event being distributed, which the menu sets, and
  `FindWonderCard`, the lookup above. `objs.mk` links it and the card data,
  and no longer links `data/event_script.o`, the base's Aurora Ticket script,
  which nothing refers to any more.
- Each connected game has its own server state in its slot's work area, up to
  four at once. The server script:
  1. sends the client script that has the game send its game data block
     (`MgLinkGameData`, 0x64 bytes), and receives it;
  2. checks it (`MysteryGift_ValidateLinkGameData`): FireRed and LeafGreen
     send 1 in the halfword at 0x0C and their version code (low nibble) in
     the word at 0x10; Emerald sends 4 and 0x200 and its own server also
     accepts 0x100 or 0x80 there. Anything else is refused;
  3. `SVR_SELECT_CARD`, ours: looks up the selected event's variant for the
     game code (0x5C) and revision (0x60) in the block, and copies its card
     and RAM script into that connection's state. A game the event has no
     card for goes the way invalid data does: the game is sent the client
     script that ends with "You can't accept a WONDER CARD from this
     TRAINER." and nothing is delivered;
  4. compares the card the game holds (its flag ID at 0x14) with the selected
     card's: none, and the card is sent; the same, and the game is told "You
     already had that WONDER CARD."; another, and the game asks the player to
     throw the old card away, and the card is sent only if they agree.
     Otherwise the game is sent the client script that ends with the
     result "communication canceled" (`CLI_RETURN, 9`), and prints its own
     message in its own language: "Communication has been canceled." in the
     English games. The base sent a text of its own, in Japanese, which the
     international games show as symbols;
  5. sends the client script that receives the card and RAM script, the card
     with its own length (332 bytes, 164 for the Japanese games, kept in
     `cardSize`, which `SVR_LOAD_CARD` sends) and the RAM script, and waits
     for the game to finish.
- The RAM script goes zero-padded to the 995 bytes of the games' script area,
  its first `scriptLength` bytes from the index. The game saves the whole area
  from its receive buffer, which still holds the card it received just
  before, so sending only `scriptLength` bytes would save the end of the card
  after any script shorter than it (95 of the variants). A card without a RAM
  script (none in the current set) goes with a client script that receives
  the zeros and doesn't save them, so the game keeps no script.

The base's own WONDER CARDs (`sWonderCard`, `sWonderCard_Japanese` in
`data/rodata.s`) are dead data now. They stay in the ROM: removing them would
only copy more of the base's lines into our patch, and they cost 664 bytes.

The block's layout is the games' `MysteryGiftLinkGameData`; the base's
`include/mg.h` had a player name of 8 bytes, which put the fields after it 2
bytes late, and the patch corrects it.

## The card packer

`tools/pack_cards.py <wc3 dir> <manifest> <tree>` (Python 3, standard library
only). The build gives it the combined tree, `build/cards/wc3`. Any problem
stops the build with a message naming the file, or the manifest line, at fault.

### What it reads

The card tree is `wc3/<Language>/<Game>/<card label>.wc3`. The folders map to
the game builds a receiving game reports in its Mystery Gift game data (game
code at 0x5C, revision byte at 0x60):

| Folder | Builds |
|---|---|
| `<Language>/Emerald` | `BPEx` revision 0 |
| `English/FireRed 1.0`, `1.1` (and `Japanese/`) | `BPRE` (`BPRJ`) revisions 0 and 1 |
| `English/LeafGreen 1.0`, `1.1` (and `Japanese/`) | `BPGE` (`BPGJ`) revisions 0 and 1 |
| `<Language>/FireRed`, `<Language>/LeafGreen` | `BPRx`, `BPGx` revision 0 |

with x = E English, F French, D German, I Italian, S Spanish, J Japanese:
22 builds. Any other folder fails the build.

A `.wc3` is 1420 bytes (1252 for the Japanese games), and must match its
folder:

| International | Japanese | Contents |
|---|---|---|
| 0x000 | 0x000 | CRC16 of the card (u16, then two zero bytes) |
| 0x004 | 0x004 | `struct WonderCard`, 332 bytes (164) |
| 0x15A | 0x0B2 | `WonderCardMetadata.iconSpecies` (u16) |
| 0x1A0 | 0x0F8 | CRC16 of the RAM script data (u16, then two zero bytes) |
| 0x1A4 | 0x0FC | `struct RamScriptData`, padded to 1000 bytes: magic 51, map group, map number and object 0xFF each, then the script |

The CRC16 is the games' `CalcCRC16WithTable`: initial value 0x1121, reflected
polynomial 0x8408 table, result inverted. The packer checks both CRCs, the
RAM script header (magic 51 and three 0xFF; a file with no script must have
the whole script area zero) and the card limits the games' `ValidateWonderCard`
enforces: flag ID not 0, type below 3, background below 8, send type below 3,
at most 7 stamps.

### What it extracts

Exactly what goes to the game:

- The card: the file's 332 (164) bytes, with two changes. If the card's icon
  species is neither 0xFFFF nor 1 to 512 and the metadata's is, the card takes
  the metadata's. The send type (byte 8, bits 6-7) is set to 2,
  `SEND_TYPE_ALLOWED_ALWAYS`, so whoever receives it can pass it on.
- The RAM script: the first 995 bytes after the four-byte header, with
  trailing zero bytes removed. Empty when the file has no script.

### The manifest

`cards/events.tsv`: one event per line in menu order, three tab-separated
fields, `#` comment lines and blank lines ignored.

- Category: the menu section the event is in, such as `JAPAN` or
  `UTILITIES`. The menu shows it in capitals in the heading font between the
  L and R buttons, so it uses only characters that font has, and is at most
  178 pixels wide there (16 a character, less 4): 11 characters. A
  category's events are listed together; the categories come in the order of
  their first event, numbered from 0. At most 15 categories and 999 events in
  one (numbered with up to three digits).
- Display name: 1 to 31 characters the screen's font has, unique, and narrow
  enough for its menu row: the row ends with the codes of the games the
  event has cards for, so the room is 159 pixels when the event is for
  FireRed, 175 when its first game is LeafGreen and 191 for Emerald alone.
- Card label: the file name without `.wc3`, compared in Unicode NFC.

Every label in the manifest must be in the tree and every card in the tree in
the manifest, or the build fails listing each difference. No two cards a game
build can receive may share a flag ID, which the game knows a card by: the
build fails naming the build, the ID and the cards.

The sections, their order and the events in them are the owner's choice:
official events only in the first six, each section in the order the events
were given (as the card maker's registry numbers them), and the display names
say the campaign, year and country the section does not. "US & EUROPE" is as
close as the heading's 178 pixels allow to "USA & EUROPE" (188). A manifest the menu
can't show fails with a message saying why; a name too wide says by how many
pixels, measured with the font's own widths.

### Output

`data/wondercards.s` puts two binaries in `.rodata`, each 4-byte aligned:
`gWonderCardIndex` (`data/wondercards/index.bin`) and `gWonderCardData`
(`data/wondercards/payloads.bin`). `include/wondercards.h` declares them with
the structures below and the constants `WONDERCARD_EVENT_COUNT`,
`WONDERCARD_VARIANT_COUNT`, `WONDERCARD_DATA_SIZE`,
`WONDERCARD_CATEGORY_COUNT`, `WONDERCARD_NAME_SIZE` (32),
`WONDERCARD_CATEGORY_NAME_SIZE` (16), `WONDERCARD_CARD_SIZE` (332), `WONDERCARD_CARD_SIZE_JAPANESE` (164) and
`WONDERCARD_SCRIPT_MAX_SIZE` (995). The header also holds compile-time size
checks, so a compiler that would lay the structures out otherwise stops.

All values are little-endian.

**Payloads** (`gWonderCardData`): every distinct card and script, each once,
each starting at a multiple of 4 and padded with zeros to one. Cards and
scripts share the pool; offsets below are from its start.

**Index** (`gWonderCardIndex`, `struct WonderCardIndex`):

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `eventCount` |
| 2 | 2 | `variantCount` |
| 4 | 2 | `categoryCount` |
| 6 | 2 | `padding` (0) |
| 8 | 20 x categoryCount | `categories[]`, in the order of their first event |
| 8 + 20 x categoryCount | 36 x eventCount | `events[]`, in manifest order |
| then | 20 x variantCount | `variants[]`, grouped by event |

`struct WonderCardCategory`, 20 bytes:

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `firstEvent`: index of the category's first event |
| 2 | 2 | `eventCount`: its events are `firstEvent` onwards |
| 4 | 16 | `name`: the name in capitals, zero-terminated and zero-padded |

`struct WonderCardEvent`, 36 bytes:

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `firstVariant`: index of the event's first variant |
| 2 | 1 | `variantCount`: its variants are `firstVariant` onwards |
| 3 | 1 | `category`: its index in `categories[]` |
| 4 | 32 | `name`: ASCII display name, zero-terminated and zero-padded |

`struct WonderCardVariant`, 20 bytes, one per `.wc3` file:

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | `gameCode`: the four characters, such as `BPRE`, not terminated |
| 4 | 1 | `revision`: 0 for 1.0, 1 for 1.1 |
| 5 | 1 | `padding` (0) |
| 6 | 2 | `cardLength`: 332, or 164 for a Japanese build |
| 8 | 4 | `cardOffset` into the payloads |
| 12 | 4 | `scriptOffset` into the payloads, 0 when there is no script |
| 16 | 2 | `scriptLength`, 0 when there is no script |
| 18 | 2 | `padding2` (0) |

A variant's game code and revision are unique within its event. An event has
no variant for a build its card wasn't made for: the lookup finds none.

### The lookup

The ROM looks up what to send from the event the player chose and the game
code and revision in the game data the receiving game sends:

```c
const struct WonderCardVariant *FindWonderCard(u16 event, const u8 *gameCode, u8 revision)
{
    const struct WonderCardEvent *entry = &gWonderCardIndex.events[event];
    u16 i;

    for (i = entry->firstVariant; i < entry->firstVariant + entry->variantCount; i++)
    {
        const struct WonderCardVariant *variant = &gWonderCardIndex.variants[i];
        if (variant->revision == revision && variant->gameCode[0] == gameCode[0]
         && variant->gameCode[1] == gameCode[1] && variant->gameCode[2] == gameCode[2]
         && variant->gameCode[3] == gameCode[3])
            return variant;
    }
    return NULL; /* not available for this game */
}
```

The card is `gWonderCardData + cardOffset`, `cardLength` bytes; the script
`gWonderCardData + scriptOffset`, `scriptLength` bytes, sent only when
`scriptLength` isn't 0. `tests/test_pack_cards.py` has the same lookup in
Python, reading only the two binaries.

## Tests

`gmake test` makes the card tree (`gmake cards`), then runs `python3 -m
unittest discover -s tests`. The packer's tests check that every `.wc3` of
the combined tree round-trips through the index and payloads, that a build without a variant finds nothing, that
identical payloads are stored once, that a manifest and tree that disagree in
either direction fail, and that corrupted files (bad CRCs, sizes, script
header, card limits) fail naming the file, that the category table matches
the manifest, and that a manifest the menu can't show fails: a category or
display name with a character its font lacks, a display name too long, a
category too wide for the heading or a display name too wide for its row
(each saying by how many pixels, at the edge of what fits), a category split
in two, too many categories or events, two cards with one flag ID in a build.

The combiner's tests (`tests/test_combine_cards.py`) check, on small trees
made from the submodule's files, that a card taking another's flag ID
replaces it in every build, even those it is not made for; that a rebuild
with another flag ID in any build, a label in both trees, a card two cards
claim to rebuild and an empty tree each fail, saying which; and that the
trees are linked, not copied. On the real trees: the card maker rebuilds
exactly the 16 GB-Link cards it is meant to (the 15 event cards and the
Starter Egg), each with its flag ID; every card maker card takes one ID of
its registry in every build; and no GB-Link card left in the ROM takes an ID
the registry gives out.

The BPS tool's tests (`tests/test_make_bps.py`) need no ROM. They check the
number encoding against known values, and round trips on synthetic data:
identical files, small edits, insertions and deletions that shift the rest,
shifted data with scattered changes, moved blocks, repeats within the target,
a target longer or shorter than the source, empty files and metadata, with
bounds on the patch's size where the data allows a small one. Then that a
wrong source, a damaged or truncated patch, a wrong target CRC32, an overlong
number and a target over the size limit are each refused; that many short
TargetCopy actions from far back stay fast; and the command line's create and
apply, a patch that fails its check never being written.

The card maker has its own tests (`cardmaker/README.md`): the fast ones
(`python3 -m unittest cardmaker.tests.test_cards cardmaker.tests.test_events`)
and the emulator ones, which collect each card's gifts in the five games.

### Link tests

`gmake link-test` runs `tests/link/test_*.py`, the built `build/sender.gba`
alone and against the receiving games in the link rig (`linkrig/`, set up as
its README says): FireRed and LeafGreen 1.0 and 1.1, and Emerald, all
English. The pick-up chains also need the rig's PKHeX check
(`linkrig/setup_legality.sh`), and fail without it. It takes several minutes
and is not part of `gmake test`.

`tests/link/sender.py` runs the sender in the rig's emulator and drives it as
a player would, with its buttons: every test picks its event in the menu.
It reads the screen from the picture the emulator draws, as a player would:
text is found by matching the pixels in each kind of text's colour against
the glyphs of the project's fonts (`tools/kiosk_font.py`), the button icons
against `icons.png`, and the cursor, arrows, lamps and the message box's
colour by their colours where the design puts them. To set up a state it
writes the sender's variables by their ELF symbols
(`build/sender/aurora_ticket.elf`), and it reads a few to time a session
(`sServing`, `sRibbonCount`) or to know when a new picture shows (`sBack`).

`tests/link/test_menu.py` runs the sender alone and follows its buttons on a
model of the list (`Menu`): every screen is checked whole, its heading and
category dots, each row's event and game codes against the manifest, the
cursor's row, the arrows and the position line. The tests check that it
opens on the first event; that L and R reach every category and wrap; that
going down moves the cursor to the 5th row then scrolls, down to the last
row and round to the top, and going up round to the end then scrolls at the
3rd row; that Left and Right move a page, keep the cursor's row and stop at
the ends; a list shorter than the window (no arrows, Down and Up going round
within it); the arrows only where there is more; every row's codes in every
category; that holding Down repeats and that each move of a held button is
drawn before the next; that each category keeps its position; that every
event is sent with A (the sending screen shows it, `gSelectedEvent` is it)
and returned to with B; the waiting screen; an event for one or two games
showing them centred under its name; the wireless icon lighting one more arc
every 16 frames, read against `adapter.png`; the counter at 3 and 4 digits,
every count ending on the same column within DELIVERED; the
adapter lost while sending (raised by writing `gRfuFatalError`), resumed
with A and its count kept, or left with B; and, with the rig's emulated
adapter switched off (`gpsp_serial` `disabled`), the missing adapter screen,
A trying again and B returning to the menu. In Japanese (SELECT): every
section shows the language, every row the codes of its Japanese cards and is
dimmed without any, with the hint line's reason; an event without a Japanese
card is not sent; every event with one is sent, its sending screen saying
"For Japanese games", and the menu comes back still in Japanese; and SELECT
while sending changes nothing. Every sending screen of the link tests also
says "For international games", and every hint line is centred, to within the
text's shadow and halving (2 pixels).

`tests/link/test_japanese.py` serves Japanese Emerald in Japanese mode. It
runs the rig's own Japanese paths (`linkrig/link_jp.py`, its README's
"Wireless delivery"), one test each: a new game receives the JAPAN section's
first event and saves it intact, and the deliveryman hands over its Pokemon,
legal for PKHeX; the game asks again and keeps its card; a game holding
another card declines to replace it; English Emerald doesn't find the sender
in Japanese mode, nor Japanese Emerald in English mode. It then plays the
receive, held and declined sessions again with the sender in its own process
(the rig's input scripts, the held and declined ones cut at their `shot
result` so that the session ends on the game's message), and checks: the
Japanese card (164 bytes) and RAM script saved byte for byte; the game's own
messages, おなじ ふしぎなカードを すでに もっています and つうしんを キャンセル しました, by
hash; and the sender's result for the player, `A TRAINER (Emerald, JPN)` with
`received the WONDER CARD!`, `already has this WONDER CARD.` or `kept the
WONDER CARD they had.`, every status true and every sending screen saying "For
Japanese games". Japanese Emerald is a dump the user supplies: when
`linkrig/check_rom.sh emerald_jp` fails, these tests are skipped with its
reason. They write to `build/link-test-japanese/`.

`tests/link/test_viewer.py` checks the live window of `--watch`
(`linkrig/viewer.py`) on two cores running the sender, with a stand-in for
ffplay that counts the bytes it is sent: at the GBA's speed every frame
arrives whole and the run lasts at least its real time; with `--fast` only
whole frames arrive, no more than about one per frame time; a window closed
early lets the run finish and says so. The screens are side by side, each in
its place with a black gap between them, and all black before a core draws.
Without a ROM it still checks the options: `--fast` without `--watch`, or
`--watch` without ffplay, is refused as a usage error, and the window's scale
fits the screens.

`tests/link/test_deliveryman.py` needs no ROM: it checks where pick-ups
start (`DELIVERYMAN` in `linkrig/pickup.py`) against the maps of the
decompiled games in `linkrig/third_party`. For each family the map it names
is a Pokemon Center 2F, the Mystery Gift man stands two tiles above the
player, the tile between them is a counter (`MB_COUNTER`) and the player's
tile is floor (no collision). It is skipped when the decompiled games are
missing.

`tests/link/test_link.py` plays Mystery Gift sessions. Each starts the
receiving game from a new game's save with Mystery Gift enabled, made as
`linkrig/make_save.py` makes it, and plays one of the input scripts in
`tests/link/inputs/` (the rig's format; the same for every receiving game).
Each new save's player is named `WWWWWWW`, as wide as a name can be in the
screen's font, so every result is checked at its widest. The tests check:

- the default event and another event reach each build, which saves exactly
  its own variant: the save's card and RAM script regions, with their
  checksums, are compared with the `.wc3` file for that build, with the
  packer's card changes (send type, icon) applied to it. Every build's
  variant of the default event differs from the others' (their RAM scripts
  do), which a test checks, so this proves the game code and revision are
  both used;
- an event made only for Emerald is refused by FireRed and LeafGreen and one
  made only for FireRed and LeafGreen by Emerald, the save unchanged, the
  game showing "You can't accept a WONDER CARD from this TRAINER.";
- the same card a second time leaves the save unchanged with "You already had
  that WONDER CARD."; a different card replaces the one held when the player
  agrees to throw it away, and leaves the save unchanged with "Communication
  has been canceled." when they don't;
- four games on different builds (FireRed 1.0 and 1.1, LeafGreen 1.0,
  Emerald) connected to the sender at once, its limit, each save their own
  variant: the rig links the five GBAs in one process. The sender shows
  `PLAYERS 4/4` and `All 4 places are taken.`, counts 4, and shows each
  result in turn, each for at least a second, with the marker while others
  wait;
- a fifth game, LeafGreen 1.1, that looks for the sender 5 seconds (300
  frames) after those four is served once they have left, in the same run and
  with no button pressed on the sender after A: five sessions in all, one
  place serving its second player, every save its own variant. After the
  four, the sender shows the fifth alone (`PLAYERS 1/4`, the lamp of its
  place lit), then its result, the count going from 4 to 5. No free place
  owes an acknowledgement (`gRfuAckSlots`) for more than a frame;
- a fifth game, LeafGreen 1.1, that decides to link about 80 frames after
  the fourth took the last place finds the sender full, waits and is served
  once a place is free, every save its own variant and the count ending
  at 5;
- a game, LeafGreen 1.1, that looks for the sender as another player's
  session ends (FireRed 1.0's) while a third (Emerald, already holding the
  card) is still linked is served in the same run, the count ending at 2 and
  Emerald told it has the card: one run for each of 6 delays 50 frames apart
  (`ARRIVAL_DELAYS`), from 40 frames before FireRed leaves to 210 after, the
  test checking that Emerald was linked each time;
- in each of these sessions, the sender's message box says what happened to
  the player (received, not for this game, already held, kept their card)
  with the player's name, game and language, in the box's colour for it and
  inside the box, clear of the marker; before it, `Waiting for players...`
  then `Communicating with 1 player...`; and its count goes up only for a
  delivery;
- a game switched off during its session gives `lost the link before the
  end.`, after `A TRAINER (game not known)` when it goes before its game data
  came;
- a game switched off 2 seconds into its session frees its place: another,
  LeafGreen 1.0, that looks for the sender later is served in that place, in
  the same run and with no button pressed on the sender after A, the lost
  link's result then the delivery's, the count ending at 1 and the first
  game's save unchanged;
- nothing left from a player falls on the next in their place: an
  acknowledgement owed by a game switched off as it is told to close the
  link, and a disconnect asked for a game whose link is lost first;
- a game that behaves badly or is heard badly, its packets changed, withheld
  or added between the emulated adapters (`Air`), stops nobody else. One
  whose packets the library refuses, one that never acknowledges and one that
  starts transfers aimed at the sender's memory each leave another game its
  card, the sender still sending and its memory untouched. The emulator says
  every game acknowledged everything, so where that matters the test runs a
  copy of the ROM in which the places it names do not (`withholding_rom`);
- a card is whole although its game went out of reach for half a second as a
  piece of it was sent, or the sender missed one acknowledgement;
- a game that has linked but not given its name when the idle adapter's reset
  is due is served, and the beacon says the sender is full within 4 frames
  of the last place being taken while another player's link is lost;
- what no receiving game in the rig sends is staged in the sender: the frame
  its server copies a player's game data in (`SVR_COPY_GAME_DATA`), the test
  changes the sender's copy, which the server checks from the next frame, as
  it runs one command of its script a frame. A revision the event has no
  card for gives `can't receive it: no card for this version.`, a game code
  none of the three games has `can't receive it on CODE.`, and data the
  check refuses `can't receive WONDER CARDS.`, the game refusing the card
  each time;
- between results, every screen of every session says what is true for the
  lamps it shows (`true_status`), and counts its players as they do. With
  each result taken down the frame it is up (`sRibbonTimer` written past
  its time), four games, one already holding the card, show `All 4 places
  are taken.` with 3 still communicating, players with and without a result
  at once, and `Waiting for more players...` once the finished ones are
  all that is left. In the rig's emulator a game that leaves is gone at
  once, so these sessions hold each game still for 1 to 3.5 seconds once the
  sender has told it to close the link (`Linger`), as a game stays linked on
  hardware until the adapter has seen its signal fade;
- B during a delivery lets it finish (the game saves its card), shows the
  sender stopping (`Finishing the deliveries under way...`), keeps a game
  that looks for it later from joining, and returns to the menu on the event
  sent; B while two games are served lets both finish, then says `Waiting
  for the linked players to leave...` with the lamps in their results'
  colours until the last has gone (each game held 2 seconds, as above);
- after stopping, another event can be chosen and sent to another game, the
  count starting again;
- a count of 999 goes to 1000 on the next delivery, and 9999 stays 9999;
- pick-up chains: the sender, its event picked in the menu, delivers a card
  to a new game as above; the game then continues in front of the Mystery
  Gift deliveryman, talks to him (saying Yes to the chosen gift on a card
  that offers several) and saves. A card maker card's gift is checked as the
  card maker's own tests check it (`PickupChecks` in
  `cardmaker/tests/test_rig.py`): one Pokemon given and saved, held to its
  row of `cardmaker/data/events.tsv` field by field, its PID and IVs to its
  method, PKHeX's verdict legal and matched with its own event; the cards
  the card maker rebuilds from GB-Link's also against their entry in
  `linkrig/cards.json`. GB-Link's Master Ball is checked by
  `linkrig/pickup.py --keep-card` against its `cards.json` entry.
  `PICKUP_CARDS` in `tests/link/test_link.py` lists 14 cards, every section
  among them: WISHMKR Jirachi and the US Berry Fix Zigzagoon (DISCS), Aura
  Mew, MYSTRY Mew, DOEL Deoxys and the European 10th anniversary's Lugia (US
  & EUROPE), the Pokemon Box Eggs' Swablu, the 5th anniversary Eggs, which
  the card picks at random (EGGS), the New York Halloween Lv50 Wailord (NEW
  YORK), the Hado Regice, a Japanese gift, and the PokePark Meowth, which
  holds Mail (JAPAN), a Gather More Growlithe (GATHER MORE), and the Master
  Ball and Starter Egg (EXTRAS). `gmake link-test` runs each once, spread
  over the five builds; `gmake link-test-full`
  (`tests/link/full_pickup_chains.py`) runs each on every build, 70 chains;
- every card the ROM serves, read from the ROM through its symbols, is byte
  for byte the card its source makes, with the packer's two changes: the card
  maker's built afresh from its descriptions, GB-Link's from the submodule,
  each in exactly the builds its source has (`tests/link/test_rom_cards.py`).

Saves are checked byte for byte. Messages are checked by a hash of the
message box at the end of the session, left of the arrow that blinks; the
hashes in `tests/link/test_link.py` were recorded after looking at each
screenshot. A failing check names the screenshot. Everything a run makes is
in `build/link-test/`: per session the saves it started and ended with, the
final screenshots of the games and the sender, and the pick-up's own output.

`gmake screens` (`tests/link/screens.py`) writes a 240x160 PNG of each of the
sender's screens to `build/screens/`: the menu on each section, each
section on its widest display name, scrolled, on its last event and on a
list shorter than the window; in Japanese, the menu, a section without
Japanese cards, one with, and the sending screen; sending, waiting and
communicating; four players with some results in, and players with results
waiting for more; each kind of result from a real session; more results
waiting; stopping, with deliveries under way and with players leaving; four
players; the four digit count; and the adapter missing or lost. It uses the
approved designs' events, player names and counts where the receiving games
allow (they are English, so every language reads ENG), and takes each
picture with the bands and sprites at the start of their movement. It fails
if a session never showed a screen it waits for.

### Recording the demo

`docs/demo.gif` is a recording of the built ROM and Emerald, linked in the
rig (`linkrig/record.py`, `linkrig/README.md`, "Recording a demo"). The
sender plays `docs/demo-sender.txt`, which picks Berry Fix Zigzagoon (US) in
the DISCS section and starts sending; Emerald plays `docs/demo-emerald.txt`,
the rig's Emerald demo script with a part at real speed on its main menu
while the sender picks the event, and the communication played faster so
that the GIF lasts under 30 seconds. To record it again, after `gmake`:

```fish
python3 linkrig/record.py --sender build/sender.gba --receiver linkrig/roms/emerald.gba \
    --card berry-fix-zigzagoon --sender-input docs/demo-sender.txt \
    --input docs/demo-emerald.txt --out build/demo
cp build/demo/demo.gif docs/demo.gif
```

The recorder passes only if the save holds the sender's card byte for byte
and the gift its `linkrig/cards.json` entry promises; check the save with
PKHeX too (`linkrig/legality.sh --game emerald build/demo/recorded.sav`).

A receiving build is added with an entry in `RECEIVERS` in
`tests/link/test_link.py`: its ROM in `linkrig/roms/`, the rig's input script
that makes its new save, its folder in the card tree and its messages'
hashes (FireRed and LeafGreen of both revisions share theirs).

