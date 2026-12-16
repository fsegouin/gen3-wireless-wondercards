# gen3-wireless-wondercards

A Game Boy Advance "sender" ROM that hands out Mystery Gift Wonder Cards (event
Pokemon, items and other gifts) to Pokemon Emerald, FireRed and LeafGreen over
a real GBA Wireless Adapter. It runs from a flash cart.

![The sender picks Berry Fix Zigzagoon in its menu and sends it; Emerald receives the card, collects the shiny Zigzagoon from the deliveryman and shows its summary](docs/demo.gif)

The sender (left) picks an event in its menu and starts sending; Emerald
(right) receives the card over the wireless link, collects the gift from the
deliveryman and shows it. Recorded in emulation with the link test rig
(`linkrig/record.py`, see "Recording the demo" in
[docs/development.md](docs/development.md)).

It is built from two upstream projects, which this repository references as
pinned git submodules and never copies:

- the sender base, a decompiled official distribution cartridge that already
  runs a Mystery Gift server over the Wireless Adapter;
- the GB-Link card repository: prebuilt `.wc3` cards for every game build,
  whose item cards and utilities the sender serves, and the games' addresses
  the card maker builds its cards with.

This repository holds only our own files: the build pipeline, patches and new
sources for the base, the card maker (`cardmaker/`, which builds the official
event cards from descriptions of the original distributions), the card
packer, the event menu and the documentation.

**No ROM is ever distributed.** Releases carry a patch that you apply to your
own dump of the original cartridge ([Getting the ROM](#getting-the-rom)), and
everything else is built locally from source; ROM images and saves are ignored
by git and must never be committed or shared.

## Why this sender

Generation 3 events can already be handed out. Goppier's link cable
distributions send the event Pokemon over a GBA link cable, one ROM per event.
Goppier's Project Wonder patches turn the same Aurora Ticket cartridge this
sender is built on into wireless distributors of ticket, item and Egg events
(the Aurora, Eon and Mystic Tickets, the Old Sea Map, Altering Cave, a
decoration set, a random item gift and Eggs), one event per patch. [GB-Link
Wonder Cards](https://github.com/GB-Link/gblink-wondercards) sends Wonder Cards
from a web page, through the GB-Link USB adapter and a Game Boy Color link
cable.

This sender adds:

- the event Pokemon, not only Eggs, over the real GBA Wireless Adapter, with no
  link cable;
- one ROM with the official events in a menu, rather than one per event;
- a sender that runs on its own: each place a player leaves goes to the next,
  with no input until B stops it (only a Wireless Adapter error needs A to
  resume, see [Using the sender](#using-the-sender)).

Like the cartridge it is built on, it tells a game that already holds the card
so, has a game holding another card ask its player whether to replace it, and
serves up to four players at once, where a link cable or the GB-Link serves
one.

That suits a meetup or convention table: the sender runs by itself, and anyone
who brings a Wireless Adapter and a FireRed, LeafGreen or Emerald the sender is
set to serve, with Mystery Gift unlocked ([how](#using-the-sender)), can pick
up the event. It has been tested in emulation only so far ([Status](#status)).

## Status

The ROM holds 122 events, 2,476 card files for 22 game builds:

- the 70 official event cards of the card maker, which give 236 of the 239
  official Generation 3 gifts;
- the Starter Egg, rebuilt by the card maker;
- GB-Link's 3 item cards and 48 utilities.

The sender opens on a menu of the events in `cards/events.tsv` and serves the
one chosen to FireRed, LeafGreen and Emerald: each game that connects gets the
variant of that event made for its own build, or is told it can't accept the
card when the event has none for it. The sender serves either the
international games (English, French, German, Italian and Spanish) or the
Japanese ones, as the person running it chooses: one Wireless Adapter
broadcasts one beacon, and the two look for different ones. Japanese
Emerald is tested against it end to end in emulation (receiving a card,
collecting its gift, already holding it, declining to replace another, and
not finding the sender in English mode); Japanese FireRed and LeafGreen are
not tested. Of the international games only the English ones are tested, in
emulation: the French, German, Italian and Spanish cards are in the ROM but
untested. Neither language has been tested on real hardware.

## Getting the ROM

A release ships a patch, `gen3-wireless-wondercards.bps`, not a ROM: the
sender is built on Nintendo's code, which can't be shared. The patch turns a
dump of the original cartridge into the sender, so you need your own dump of
it:

- the Aurora Ticket distribution cartridge, USA, game code JPAJ;
- 4 MiB (4,194,304 bytes);
- SHA-1 `94a21d133e3f1b1a2129f450a9bc753d12c13b09`.

It is commonly named `JPAJ - Aurora Ticket (USA).gba`. Dump your own
cartridge: this project doesn't point to ROM downloads.

Check the dump's SHA-1 first. On macOS or Linux:

```fish
shasum "JPAJ - Aurora Ticket (USA).gba"    # macOS
sha1sum "JPAJ - Aurora Ticket (USA).gba"   # Linux
```

On Windows, in PowerShell (which prints it in capitals):

```powershell
Get-FileHash -Algorithm SHA1 "JPAJ - Aurora Ticket (USA).gba"
```

Then apply the patch to the dump with any BPS patcher:

- In a web browser, with [Rom Patcher JS](https://www.marcrobledo.com/RomPatcher.js/):
  choose the dump as the ROM file and `gen3-wireless-wondercards.bps` as the
  patch, then apply it; it saves the patched ROM.
- With Flips (Floating IPS): Apply Patch, then pick the patch, the dump and
  where to save the result. On the command line:

  ```fish
  flips --apply gen3-wireless-wondercards.bps "JPAJ - Aurora Ticket (USA).gba" gen3-wireless-wondercards.gba
  ```

- With Python 3 and this repository, no other tool needed:

  ```fish
  python3 tools/make_bps.py apply "JPAJ - Aurora Ticket (USA).gba" gen3-wireless-wondercards.bps gen3-wireless-wondercards.gba
  ```

The patch holds checksums of the file it needs and of the file it makes, so a
wrong input (another cartridge or region, a bad or modified dump) is refused
rather than turned into a broken ROM. The dump itself is left as it was.

Put the patched ROM on a flash cart and use it with a GBA Wireless Adapter, as
the next section explains.

## Using the sender

Put the sender ROM (the patched dump, or `build/sender.gba` if you build it)
on a flash cart, plug a Wireless Adapter into the GBA and switch it on. The
menu has eight sections: the official events of the United States and Europe
(US & EUROPE), of the Pokemon Center New York (NEW YORK), of Japan and Taiwan
(JAPAN), the Japanese Pokemon Centers' "Gather More Pokemon!" campaigns (GATHER
MORE), the official Eggs (EGGS), the GameCube discs' and games' gifts (DISCS),
then the unofficial EXTRAS and UTILITIES. Each section's events come in the
order they were given. The menu shows a section at a time: its name at the top,
a dot for each section, and a window listing seven of its events, each with the
games it has a card for (FR, LG, E). A red cursor points at an event; under the
window are its number in the section ("No. 03 of 15"), the A button's hint, and
the language the sender serves (SELECT, ENG or JPN). Arrows on the window's
edge show that more events are above or below.

The codes on each row are the games of the chosen language that have a card
of the event. An event with none for them shows dimmed and without codes, and
the hint line says so ("No Japanese cards") in place of A's: it can't be
sent in that language. In Japanese, that is the New York section, the two
Trade and Battle Day sets, Aura Mew, the European 10th anniversary, the
English Berry Fix Zigzagoon and the New York Wish Eggs.

| Button | In the menu |
|---|---|
| Up, Down | The event above or below. Going down, the list scrolls once the cursor reaches the 5th row; going up, the 3rd. Past either end it goes round; hold to repeat |
| Left, Right | Seven events back or on, a page, stopping at the first or last |
| L, R | The section before or after, going round; each keeps its place until power-off |
| A | Start sending the event |
| SELECT | Switch the games the sender serves: the international ones (ENG, at power on) or the Japanese ones (JPN), for every section, until switched again. Only in the menu |

While sending, the screen shows the event and the games of its language it is
for, which games can find it ("For international games" or "For Japanese
games"), a lamp for each of the four players the adapter takes at once (lit
while one is linked, then the colour of their result), and how many cards it
has delivered since sending started. Players open MYSTERY GIFT, WONDER CARDS,
WIRELESS COMMUNICATION on their games, held close to the sender while they
connect: a game with a weak signal is dropped without a message.

MYSTERY GIFT is on a game's main menu once its player has unlocked it: with the
Pokedex in hand, fill in the questionnaire at a Poke Mart's counter (Viridian
City's in FireRed and LeafGreen) with the words LINK TOGETHER WITH ALL, then
save. Those are the English games' words; games in other languages have their
own, not given here.

A message box says what is going on: waiting for players, how many it is
communicating with, all four places taken. After each player it names them
(their name, game and language; a Japanese player, whose name the screen's
font can't show, as "A TRAINER") and says what happened: green when they
received the card, amber when the event has no card for their game or the link
was lost, blue when they already had the card or kept the one they had.
Results that come close together each stay up for at least a second, in turn,
with a marker while more wait.

B stops sending. Players already linked are served to the end, new ones can't
join, and the screen says so until they are done; then the menu comes back
on the event that was sent.

If the Wireless Adapter is missing when sending starts, or stops answering
while sending (pulled out, for example), an amber screen says so and the sender
waits. Check that it is plugged in and press A to try again: sending resumes on
the same event, with the same count. Players who were being served lose the
link, without a result on the screen, and need to ask again. B goes back to the
menu.

## Prerequisites

- GNU Make 3.82 or later (`gmake` from Homebrew's `make` on macOS; Apple's
  make 3.81 doesn't work).
- The ARM GNU toolchain: `arm-none-eabi-as`, `ld`, `objcopy`, `ar` and the GNU
  preprocessor `arm-none-eabi-cpp` (Homebrew: `arm-none-eabi-binutils` and
  `arm-none-eabi-gcc`).
- Python 3.11 or later.
- git, to fetch the submodules and agbcc.
- A host C compiler, to build agbcc.

## Building

Commands are for fish; GNU Make is `make` rather than `gmake` on Linux.

```fish
git submodule update --init   # once, after cloning
gmake agbcc                   # once: builds agbcc into build/tools/agbcc
gmake                         # builds build/sender.gba
```

The first build also builds the card maker's cards (about a minute and a half),
into `build/cards/`; later builds remake them only when something in
`cardmaker/` changes. `gmake cards` does that step alone.

To use an agbcc you already have (its install directory, with `bin/`,
`include/` and `lib/`):

```fish
env AGBCC=/path/to/agbcc gmake
```

To make a release's patch, `build/gen3-wireless-wondercards.bps`, from your
dump of the original cartridge ("Making the release patch" in
[docs/development.md](docs/development.md)):

```fish
gmake patch AURORA_ROM="/path/to/JPAJ - Aurora Ticket (USA).gba"
```

Checks:

```fish
gmake baseline   # the pipeline without our changes builds the original ROM, byte for byte
gmake test       # the card packer's, the card combiner's and the BPS tool's tests
gmake link-test       # the built ROM against the five receiving games in linkrig/ (and PKHeX)
gmake link-test-full  # and every pick-up chain's gift picked up on every game
gmake screens         # a PNG of each of the sender's screens, in build/screens/
python3 -m unittest cardmaker.tests.test_cards cardmaker.tests.test_events  # the card maker's own
```

The card maker's own emulator tests, and how to check a card with PKHeX, are
in [cardmaker/README.md](cardmaker/README.md).

`gmake clean` removes what the builds and tests made, but keeps agbcc and
build/patch-tree.

## How the pieces fit

1. `gmake` exports the base submodule's commit into `build/sender/`, so the
   submodule itself is never built in.
2. It applies our patches (`patches/`) and copies our new files (`overlay/`)
   over that tree. They replace the base's screens with the sender's menu and
   sending screens, and make the base's card server pick, for each game that
   connects, the selected event's card for that game's build.
3. The card maker (`python3 -m cardmaker build`) builds the official event
   cards and the Starter Egg into `build/cards/cardmaker/`, and
   `tools/combine_cards.py` links them with the GB-Link cards into one tree,
   `build/cards/wc3/`, leaving out the GB-Link cards the card maker rebuilds
   (they keep their flag IDs).
4. `tools/pack_cards.py` reads that tree, checks every file, and writes the
   cards and their scripts, deduplicated, with an index keyed by event and
   receiving game build, into the base tree. The menu order, names and
   sections come from `cards/events.tsv`.
5. The base's own build produces the ROM, copied to `build/sender.gba`.

[docs/development.md](docs/development.md) has the details: the base's build
quirks and linker traps, how to change the patches, the sender's screens, the
card server, the card file format, the packed data's format, and the link
tests.

## Credits

- [pokeaurora](https://github.com/FreakedOutGamer/pokeaurora) by
  FreakedOutGamer: the decompilation of the Aurora Ticket distribution
  cartridge that the sender is built on. It states no licence and contains
  decompiled code, which is why it is only referenced, never copied.
- [gblink-wondercards](https://github.com/GB-Link/gblink-wondercards) by the
  GB-Link Team: the item and utility Wonder Cards and their scripts, and the
  card maker's GPL-3.0 parts that derive from it, under the GNU General
  Public License v3.0. They are read from the submodule at build time. Where
  the card maker's code and event data come from is in
  [cardmaker/README.md](cardmaker/README.md), "Provenance".

## Licence

This project is licensed under the GNU General Public License v3.0: see
[LICENSE](LICENSE). That covers the code, patches, tools, tests, data and
artwork in this repository. It does not cover the base the sender is built on,
which this repository only references, nor any ROM: none is included, and none
is needed to build. Only making a release's patch (`gmake patch`) reads a dump
of the original cartridge.

Pokémon and all related names are trademarks of Nintendo, Creatures and GAME
FREAK. This is a fan project, not affiliated with or endorsed by them.
