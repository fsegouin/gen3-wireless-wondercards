# linkrig

A headless test rig that links two emulated Game Boy Advance systems through
emulated Wireless Adapters: one runs a sender ROM, the other a receiving
Pokemon game. A scenario plays a scripted Mystery Gift session on the
receiver, then checks the receiver's save file.

## How it works

- `host.py` is a small libretro frontend written with Python's `ctypes`. Each
  emulated GBA loads its own copy of the gpSP core library, so both run in one
  process with separate state. The two cores are stepped one frame each in
  turn. The core's netpacket interface (the one RetroArch uses for netplay)
  is wired straight between them: a packet one core sends is queued for the
  other and handed over when that core next polls for packets or starts its
  next frame. Nothing waits on the wall clock: a scenario takes about ten
  seconds (unless it is watched at the GBA's speed, see "Watching a run").
- Input is a text script per receiver (see below). The sender gets no input
  unless it is given a script of its own (`--sender-input SCRIPT` on
  `run.sh`, `pickup.sh` and `scenario.py`), for a sender that waits at a menu;
  its screenshots are named `sender_<NAME>.png`.
- `make_save.py` boots the receiving game from blank flash, plays a script that
  starts a new game and saves, then sets the Mystery Gift flag in the save and
  fixes the sector checksums (`gen3save.py`, written from the decompilations).
- `scenario.py` runs the link and reads the receiver's flash afterwards. With
  `--expect-card` it passes only if the saved WONDER CARD and RAM script pass
  the game's own CRC16 checks, the RAM script header is the one the game
  writes for a received script, and both are byte for byte data the sender
  ROM holds. The game keeps the 995 bytes of script it received; the check
  looks for them up to their trailing zeros, so it holds both for senders that
  send their script zero padded and for ones that send the bytes that follow it
  in their image.
- `pickup.py` proves a saved card works in game. It puts a card in a save (or
  keeps the one a wireless delivery left there), makes the game continue in
  front of the deliveryman on 2F of a Pokemon Center, talks to him, saves from
  the menu, and checks the party, the bag, flags and the Pokedex against the
  card's entry in `cards.json`.
- `record.py` runs the same link while it records: `host.run` calls it back
  after every frame, and it takes both cores' last frame and the sound they
  produced (`Core.audio`) and hands them to ffmpeg.
- `viewer.py` puts the screens side by side for `record.py`, and shows them
  in a live window for `--watch` (see "Watching a run").

## Prerequisites

macOS on Apple Silicon with the Xcode command line tools and Python 3 (tested
with Homebrew's 3.14). Building the decompilations also needs these Homebrew
packages and a built [agbcc](https://github.com/pret/agbcc) source tree:

```fish
brew install arm-none-eabi-binutils arm-none-eabi-gcc libpng
```

The optional PKHeX legality check needs nothing installed:
`setup_legality.sh` fetches what it needs into `third_party/` (see "Checking
legality with PKHeX").

Only the recorder (`record.py`, see "Recording a demo") also needs ffmpeg and
Pillow, and only `--watch` (see "Watching a run") needs ffmpeg's `ffplay`;
nothing else in the rig uses them:

```fish
brew install ffmpeg pillow
```

## Setup

```fish
./setup.sh path/to/agbcc path/to/pokefirered
```

This clones and builds the gpSP libretro core in `third_party/gpsp`, and puts
the receiving ROMs in `roms/`:

- FireRed: copied from the given pret/pokefirered checkout if it holds a built
  `pokefirered.gba` matching its `firered.sha1` (the checkout is not touched).
  Without that argument, or without such a ROM, pokefirered is cloned and
  built in `third_party/pokefirered`.
- FireRed revision 1 and LeafGreen revisions 0 and 1: built from the same
  pokefirered clone (`make firered_rev1`, `leafgreen`, `leafgreen_rev1`) and
  checked against its `firered_rev1.sha1`, `leafgreen.sha1` and
  `leafgreen_rev1.sha1`.
- Emerald: pret/pokeemerald is cloned and built in `third_party/pokeemerald`.

Every ROM is checked against the decompilation's SHA-1 file. Clones are
pinned to the commits at the top of `setup.sh`.

- Japanese Emerald (`emerald_jp`): no decompilation builds it, so it is a
  dump you supply, copied to `roms/emerald_jp.gba` (git ignores `roms/`).
  `user_roms.sha1` lists the SHA-1 it must have; `setup.sh` checks it when the
  file is there, and every run on it checks it first (`check_rom.sh`):

```fish
cp path/to/your/japanese-emerald.gba roms/emerald_jp.gba
./check_rom.sh emerald_jp; and echo ok
```

## Running a scenario

```fish
./run.sh firered path/to/sender.gba
./run.sh firered_rev1 path/to/sender.gba
./run.sh leafgreen path/to/sender.gba
./run.sh leafgreen_rev1 path/to/sender.gba
./run.sh emerald path/to/sender.gba
```

Each run recreates the Mystery Gift enabled save, runs the link and writes
screenshots and the receiver's save. By default these go to
`saves/<scenario>_mg.sav`, `out/<scenario>/` and `out/<new save script>/`;
with `./run.sh --out DIR SCENARIO SENDER_ROM` all of them go to `DIR` and
nothing is written anywhere else (see "Running in parallel").

- `firered`: the baseline. Exits 0 only if FireRed saved the sender's WONDER
  CARD and RAM script.
- `firered_rev1`, `leafgreen`, `leafgreen_rev1`: the same check on the other
  builds. All FireRed and LeafGreen builds play the same menus, so they share
  the FireRed input scripts, and LeafGreen keeps its save in FireRed's layout
  (the gift check reads it at FireRed's offsets and passes).
- `emerald`: records what Emerald does with the sender. It exits 0 whenever
  the rig itself worked; the gift check and the screenshots say what happened.
  To require the card on Emerald, run `scenario.py --expect-card` (below) with
  the Emerald ROM, save and `inputs/emerald_wireless_card.txt`.

The pieces can be run on their own, for new scenarios:

```fish
python3 make_save.py roms/firered.gba inputs/firered_new_save.txt saves/firered_mg.sav [SHOTS_DIR]
python3 scenario.py --sender path/to/sender.gba --receiver roms/firered.gba \
    --save saves/firered_mg.sav --input inputs/firered_wireless_card.txt \
    --out out/firered --expect-card
```

## Collecting a gift in game

```fish
./pickup.sh firered wishmkr-jirachi
./pickup.sh emerald box-eggs-swablu
./pickup.sh --wait 27 firered starter-egg
./pickup.sh --out out/mine firered aurora-ticket path/to/aurora_ticket.gba
```

`./pickup.sh [--out DIR] [--wait FRAMES] [--sender-input SCRIPT] [--legality]
[--watch [--fast]] GAME CARD [SENDER_ROM]` takes any of the five games and a
card entry from `cards.json`, and writes everything to `DIR` (default
`out/pickup/GAME/CARD/`) and nowhere else:

1. `make_save.py` creates the Mystery Gift enabled save (`mg.sav`).
2. The card goes in. Without a sender, `pickup.py` puts the entry's `.wc3`
   (from `../external/gblink-wondercards/wc3/English/<game>/`, or for the card
   maker's cards from `../build/cards/cardmaker/English/<game>/`, which the
   sender's build makes; the folder picked from the ROM's game code and
   revision) in the save exactly as a
   wireless receive would: it runs what `SaveWonderCard` does
   (`ClearSavedWonderCardAndRelated`: card, card metadata, saved trainer ids,
   RAM script, `FLAG_MYSTERY_GIFT_DONE` and the other Mystery Gift flags and
   vars, the e-Reader trainer; then the card, its CRC and the metadata's icon)
   and then `InitRamScript_NoObjectEvent`. A save given the Aurora Ticket's
   card this way is byte for byte the save FireRed writes when it receives it
   over the link. With a sender, `scenario.py --expect-card` receives the card
   over the link first (`wireless/`) and `pickup.py --keep-card` uses it.
3. The save is set to continue in front of the deliveryman's counter, at
   (1, 4) of Viridian City's (FireRed, LeafGreen) or Oldale Town's (Emerald)
   Pokemon Center 2F, where a player who walked up to him stands: he is at
   (1, 2), behind the counter. It uses the game's own continue warp
   (`continueGameWarp` and `CONTINUE_GAME_WARP`, which the game sets itself
   when saving in a link room), so the game loads the map fresh and runs its
   on-transition script, which shows the deliveryman while the saved card is
   valid. The new game save needs nothing else: an empty party and bag are fine
   for the deliveryman's scripts.
4. The game plays `inputs/<frlg|emerald>_<entry input>.txt`: continue, face the
   deliveryman, talk, move the messages on with B (which does nothing once
   they close), save from the menu. For an entry with a `choice` (the Party of
   the Decade sets, the Box Eggs) `pickup.py` adds a NO (B) to each Pokemon
   offered before that one and a YES (A) to it, after the line marked
   `# talk to him`. `--wait FRAMES` adds a wait before talking: the game
   advances its random number generator every frame (`VBlankIntr` calls
   `Random()`), so different waits give different rolls. The script actually
   played is saved as `input.txt`.
5. `pickup.py` checks the save the game wrote (`picked_up.sav`) against the
   one it started from (`start.sav`) and exits 0 only if every check passes:
   the game saved (the save counter went up), the card and script are still
   valid, the entry's flags went from clear to set, bag pockets gained the
   entry's items, and for a Pokemon the party grew by one whose decoded data
   (substructures decrypted and ordered by personality, checksum checked)
   matches the entry: species, level, OT name, trainer id and secret id, OT
   gender, nickname and language where given, moves, held item, met location,
   level and game, ball, egg flags, friendship where given, fateful
   encounter flag and ribbons; and the Pokedex marks it seen and caught (an
   Egg neither). Fields the event leaves to chance list their allowed values,
   and an `rng` entry checks that they come out of one run of the random
   number generator the event uses, from an origin it allows:
   - `gba` (the default): the event code's own GBA LCG. PID, IVs, then the
     call for the OT's gender or WISHMKR's berry, from any 16-bit seed,
     MYSTRY Mew's 86 seeds, or any 32-bit seed; anti-shiny where the event is.
   - `channel`: Pokemon Channel's GameCube LCG. The secret id just before the
     PID, the PID with its bit 31 rule, then the berry, the game and the OT's
     gender from three calls, and the six IVs from six more.
   - `colosseum`: Colosseum's GameCube LCG. Two calls of IVs, the ability's
     call, the PID, never shiny.
   - `createmon`: the game's own `Random()`, for a script that picks a species
     and then lets the game make the Pokemon (the Starter Egg): the pick's
     call, the PID from two calls, the IVs from two more.
   Values can be given per family (`{"frlg": ..., "emerald": ...}`); "game",
   "player", "player_secret", "player_name" and "player_gender" stand for the
   receiving game's version and the player's ids, name and gender. Item cards
   can expect bag items and changes to money, coins and (Emerald) Battle
   Points.

A card entry names its `.wc3`, its input script, where its expectations come
from (`source`), and what it expects. The values are from the card
repository's builder source: `tools/native-cards/eventmon.s` for the event
Pokemon and Eggs, `starter.s` and `build.mjs` for the Starter Egg and the item
cards, and the decompilations for what the game itself does (`giveegg`, egg
cycles). The entries are the GB-Link repository's event and item cards (each
Pokemon of a card that offers a choice has its own entry), which the card
maker's rebuilds of them are held to too (`../cardmaker/tests/test_rig.py`);
the Aurora Ticket; and the card maker's `berry-fix-zigzagoon` and
`negai-boshi-jirachi`. The card maker's other cards are checked by its own
tests, against `../cardmaker/data/events.tsv`. The 48 UTILITIES cards are not
picked up here.

## Japanese Emerald

`emerald_jp` works like `emerald` in `run.sh`, `pickup.sh` and `pickup.py`,
with its own input scripts (`inputs/emerald_jp_*.txt`):

```fish
./pickup.sh --legality emerald_jp wishmkr-jirachi
python3 pickup.py --receiver roms/emerald_jp.gba --save SAVE --card ENTRY \
    --wc3 "path/to/Japanese/Emerald/card.wc3" --legality --out DIR
./run.sh --out DIR emerald_jp SENDER_ROM
python3 check_layout.py --receiver roms/emerald_jp.gba --wc3 CARD.wc3 --out DIR
```

A card entry's `.wc3` is looked up in the `Japanese/Emerald` folders. The
entries in `cards.json` describe the international cards; a Japanese card
needs an entry of its own (in a file given with `--cards`).

**Save layout.** There is no decompilation of a Japanese build, so the
layout (`_EMERALD_JP` in `gen3save.py`) comes from the ROM: the English
build's functions that read or write each field were found in the Japanese
ROM by their code (literals and branch targets left out) and their literals
compared. Every SaveBlock1 and SaveBlock2 field the rig uses is at the
English offset and every flag and variable number is the same; only the
inside of the Mystery Gift block differs, because the Japanese WONDER NEWS
and WONDER CARD hold shorter text (card 164 bytes; a Japanese `.wc3` is 1252
bytes, its RAM script at 0xF8). `check_layout.py` confirms it with the game:
it makes a new save (the player's name and the 3000 money a new game starts
with must read back), puts a card in it, marks the fields around it, lets
the game discard the card from its own menu, and checks that the game
cleared exactly the card, its metadata, the trainer ids, the RAM script, the
Mystery Gift flags and variables and the e-Reader trainer, and kept the
bytes next to them. It fails when an offset is moved by 4 bytes (the one
boundary it cannot see is between the card and the card metadata's CRC,
which the game clears together; the code fixes that one). It passes on
English Emerald too.

**Text.** Names in a Japanese Pokemon (language 1) and a Japanese player's
name are read with the Japanese character set: kana, and digits, letters and
punctuation as full-width characters, as PKHeX shows them.

**New game.** `inputs/emerald_jp_new_save.txt` starts a game as a boy named
あかさ (the naming screen's あ, か and さ) and saves in the truck, like the
English script; `make_save.py` then sets the Mystery Gift flag.

**Menus.** The game lists ふしぎな おくりもの (Mystery Gift) on its title
menu only when it finds the Wireless Adapter at power on (without it, and
with the flag, it offers the e-Reader's ふしぎな もらいもの; without the
flag, neither). The rig's cores always have the emulated adapter. The
wireless path is ふしぎな おくりもの, ふしぎなカード, the message
"ふしぎなカードを もっていないので あたらしく カードを よみこみます",
ジョイスポット (the other choices are ともだち and やめる), then
"ジョイスポットを さがしています", "ジョイスポットからの へんじを
まっています", "つうしん しています...", "レポートを かいています" and
"レポートを かきこみました! Aボタンを おしてください", after which the
card received is shown. With a card saved, ふしぎなカード shows it with
よみこむ, おくる, すてる and やめる.

**Wireless delivery.** The game answers only a sender that advertises
itself to Japanese games. The sender does once its menu is switched to JPN
(`inputs/sender_japanese.txt`: SELECT, R twice to the JAPAN section, A to
send its first event, Negai Boshi Jirachi 2003). Every path of the protocol
runs with one command, and each path's saves and screenshots (the game's and
the sender's, `sender_*.png`) go to `DIR/<path>`:

```fish
python3 link_jp.py --sender ../build/sender.gba --out out/link_jp
python3 link_jp.py --sender ../build/sender.gba --out out/link_jp held decline
```

| path | what happens | checked |
|---|---|---|
| `receive` | a new game receives the card (`inputs/emerald_jp_wireless_card.txt`), then the deliveryman hands over the Jirachi | the card (164 bytes) and RAM script saved byte for byte as the sender holds them, with valid CRCs (`scenario.py --expect-card`); the Pokemon against `cards.json`'s `negai-boshi-jirachi` and by PKHeX |
| `held` | the same game asks again (`..._held.txt`): "つうしんが しゅうりょう しました", then "おなじ ふしぎなカードを すでに もっています" | the game talked to the sender, did not save, and kept its card |
| `decline` | a game holding another card asks (`..._decline.txt`): "いまの ふしぎなカードを すてて あたらしい カードを よみこみますか?", いいえ, then "つうしんを キャンセル しました" | the game talked to the sender, did not save, and kept its own card |
| `english` | English Emerald, sender in Japanese mode | the game heard the sender, never answered, saved no card |
| `japanese` | Japanese Emerald, sender in English mode (`inputs/sender_english.txt`) | the same |

The same delivery also runs through the usual commands:

```fish
./run.sh --out DIR --sender-input inputs/sender_japanese.txt emerald_jp ../build/sender.gba
./pickup.sh --legality --sender-input inputs/sender_japanese.txt emerald_jp negai-boshi-jirachi ../build/sender.gba
```

**Legality.** `legality.sh` names such a save "Japanese Emerald" (PKHeX reads
it as Japanese: a five-character player name) and judges its Pokemon.

**Results.** By injection: the card maker's Japanese Negai Boshi Jirachi
gives ジラーチ, OT ネガイボシ, ID 30719, legal for PKHeX as that event; its
PokéPark Eggs 2005 (1 of 2), first and eighth choice, give a Psyduck and a
Skitty egg named タマゴ with the player as OT, legal as the PokéPark eggs.
From `cards.json`, WISHMKR Jirachi (the GB-Link repository's Japanese copy
of the card), the Gift Box (money, items and Battle Points) and the Master
Ball pass too. The same Jirachi with its trainer ID changed (checksum fixed)
is refused ("Unable to match to a Mystery Gift in the database.").

## Watching a run

`--watch` opens a window that shows the games while they play: both screens
side by side for a linked run, as in the recordings, or the one game of a
pick-up. `run.sh`, `pickup.sh`, `scenario.py` and `pickup.py` take it:

```fish
./pickup.sh --watch emerald wishmkr-jirachi
./pickup.sh --watch --fast emerald wishmkr-jirachi
./pickup.sh --watch firered aurora-ticket path/to/aurora_ticket.gba
./run.sh --watch firered path/to/sender.gba
```

The window is `ffplay`, which comes with ffmpeg (`brew install ffmpeg`); the
run stops before it starts when `ffplay` is missing. The screens are scaled up
with nearest neighbour sampling, to at most 4 times. By default the run is
held to the GBA's speed (59.73 frames per second), so an Emerald pick-up
takes about a minute and a half instead of a few seconds; with `--fast` the
emulators run as fast as they can and the window shows about 60 of their
frames a second. Either way the run plays exactly the same input and gets
the same checks as without `--watch`.

Creating the Mystery Gift enabled save (`make_save.py`) is not shown, so the
window opens a few seconds after the command starts. A pick-up with a sender
opens two windows in turn: the wireless delivery (`scenario.py`), then the
pick-up (`pickup.py`). Each closes by itself when its run ends. Closing a
window early (its close button, or Q or Esc in it) does not stop the run: it
prints "the window was closed: the run goes on without it", finishes at full
speed and still reports its checks.

## Recording a demo

`record.py` films a sender delivering a card and the player collecting it, with
both screens side by side:

```fish
python3 record.py --sender SENDER_ROM --receiver roms/emerald.gba \
    --card wishmkr-jirachi --out DIR [--sender-input SCRIPT]
```

It first makes the receiving game a Mystery Gift enabled save with no card in
it that continues in front of the deliveryman (as `pickup.sh` does), with
POKEMON in the START menu (`FLAG_SYS_POKEMON_GET`, which every player who
reached a Pokemon Center has). Then it records one linked run from power on,
with no save editing during it: the sender plays `--sender-input SCRIPT` (or
gets no input), and Emerald plays `inputs/emerald_demo.txt`, which receives
the card over the wireless link, leaves Mystery Gift for the title screen,
continues, talks to the deliveryman, opens the Pokemon's summary from the
START menu, and saves. Every frame of both games goes into the recording as
the emulators drew it; the only thing added is a caption strip under the
screens. `--input` plays another script instead (only Emerald has a demo
script so far).

DIR then holds:

- `demo.mp4`: the whole run, uncut, at the games' 59.7275 frames per second,
  each screen scaled 4 times with nearest neighbour sampling, and the two
  games' sound mixed.
- `demo.gif`: a short version for a README, each screen scaled 2 times, 25
  frames per second, one 256 colour palette, no dithering. It starts at
  Emerald's main menu and ends on the summary. Waiting parts play faster and
  the caption says how much faster ("12x speed"); nothing is cut out between
  its first and last frame. Where it speeds up comes from screenshots in the
  receiving game's script: `shot gif_x<N>_<name>` plays what follows N times
  faster (`gif_x1_` is real speed), and `shot gif_end` ends the GIF.
- `start.sav` and `recorded.sav`: Emerald's save before the run and after it,
  `shots/` with the script's screenshots, and `new_save/` with those of the
  save's creation.

The run then gets the same checks as `scenario.py --expect-card` (the saved
card and RAM script are the sender's, byte for byte) and `pickup.py` (the gift
the card's entry promises was handed over and saved); `record.py` exits non
zero unless all pass, and keeps the files either way. The demo script picks WIRELESS
COMMUNICATION about 38 seconds (2,260 frames) after power on and expects the
delivery to be over 11 seconds later, so a sender taken through a menu first
has to be sending by then; for a longer menu, a copy of the demo script with
a `wait` before that `press A`, passed with `--input`, gives it the time. A recording takes about a minute and a half.

## Checking legality with PKHeX

`legality.sh` runs [PKHeX](https://github.com/kwsch/PKHeX)'s legality
analysis, the one its desktop application shows, on the Pokemon in
FireRed, LeafGreen and Emerald saves and in `.pk3` files. It is optional and
apart from the rest of the rig: PKHeX is GPL-3.0, and it runs on .NET. Set it
up once:

```fish
./setup_legality.sh
```

That puts four things in the git-ignored `third_party/` and writes nothing
outside it: the .NET SDK (`dotnet/`, Microsoft's archive for this machine,
checked against the SHA-512 Microsoft publishes for it, pinned in the script),
the files .NET and NuGet would otherwise keep in the home folder
(`dotnet-home/`, with telemetry off), PKHeX at a fixed commit (`PKHeX/`),
and the compiled check (`legality/`, from the sources in
`legality/`). Each call then runs the compiled program, which takes about a
quarter of a second.

It takes any number of saves, `.pk3` files (stored or party, 80 or 100
bytes) and folders, which it searches for `*.sav` and `*.pk3`, from any
working directory:

```fish
~/path/to/linkrig/legality.sh out/pickup/emerald/wishmkr-jirachi/picked_up.sav
~/path/to/linkrig/legality.sh --game leafgreen some.sav jirachi.pk3
~/path/to/linkrig/legality.sh --json cards/ > report.json
```

For each Pokemon in the party and the boxes it prints the species, level,
trainer and ID, whether PKHeX finds it legal, the encounter PKHeX matched
(for an event, the event's trainer, ID, level, game and PID method, which is
how PKHeX's list of Generation III events tells them apart), each problem in
PKHeX's words, and any "Fishy" notes, which do not make a Pokemon illegal:

```
picked_up.sav (Emerald)
  party 1: Jirachi Lv5, OT WISHMKR ID 20043/00000: legal
    matched: Event Gift (Jirachi), OT WISHMKR, ID 20043, Lv5, from R, BACD_R (PID/IV BACD)
```

`--json` prints one JSON document instead: per file its kind and game, and
per Pokemon the same details plus PKHeX's full verbose report. The exit
status is 0 when every Pokemon is legal, 1 when one is not, and 2 when a file
cannot be read (or the setup has not been run, which it says). The check works out
whether a save is Emerald's or FireRed's and LeafGreen's (and refuses a
`--game` that says otherwise); FireRed and LeafGreen saves look alike, so
`--game firered` or `--game leafgreen` says which, and without it they are
checked as FireRed. A `.pk3` carries its own game of origin.

Called from another folder, a script only needs the path of `legality.sh`
and its exit status or `--json` output; for example, from a sibling project:

```fish
../linkrig/legality.sh --json made.pk3 | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["pokemon"][0]["legal"])'
```

`./pickup.sh --legality ...` (and `pickup.py --legality`) run it on the saved
game after the pick-up: every Pokemon in it must then also be legal for the
run to pass, and PKHeX's report goes to `legality.json` in the output folder.
Without the option nothing changes.

## Running in parallel

Every entry point can keep everything it writes inside a directory the caller
gives, so several runs can go at once as long as their directories differ:
`./run.sh --out DIR`, `./pickup.sh --out DIR`, `make_save.py ... SHOTS_DIR`,
`scenario.py --out DIR`, `pickup.py --out DIR`, `record.py --out DIR`,
`check_layout.py --out DIR` and `link_jp.py --out DIR`; `legality.sh` only
reads. The Python entry points
write no bytecode cache, and each emulator instance loads its own temporary
copy of the core, which it deletes straight away. The defaults without a
directory are unchanged.

## Input scripts

One command per line, `#` starts a comment:

| Command | Effect |
|---|---|
| `wait N` | no buttons for N frames |
| `press BUTTONS [K]` | tap K times (default 1): hold 4 frames, release 56 |
| `hold BUTTONS N` | hold for N frames |
| `shot NAME` | save the current frame as `NAME.png` in the output directory |

`BUTTONS` is one of `A B START SELECT UP DOWN LEFT RIGHT L R`, or several
joined with `+`. The emulation is frame exact, so a script that works once
keeps working; `shot` is the way to see where a script has got to.
`record.py` also reads the names of screenshots starting `gif_` as marks for
its GIF.

## Behaviour observed with the unmodified Aurora Ticket ROM

- FireRed finds the sender, connects, receives and saves the card and script.
- Emerald finds the sender and connects, then shows "You can't accept a WONDER
  CARD from this TRAINER." The sender's `MysteryGift_ValidateLinkGameData`
  wants bit 0 set in the game data halfword at 0x0C and a nonzero low nibble
  in the word at 0x10. FireRed and LeafGreen send 1 and their version code
  there; Emerald sends 0x4 and 0x200 for a card request, so the server runs its
  invalid game data script, which ends the client with `CLI_MSG_CANT_ACCEPT`.

## Pick-up results

Every entry in `cards.json` for a card of the GB-Link repository passes by
injection on all five games (FireRed 1.0 and 1.1, LeafGreen 1.0 and 1.1,
Emerald), 39 entries in all: every Pokemon of the three Party of the Decade
sets and of the Box Eggs, 10 ANIV Celebi, both Deoxys, both Mew, ROCKS Metang,
Pokemon Channel Jirachi, the two Japanese Colosseum disc gifts, Mt. Battle
Ho-Oh, the Starter Egg, the Gift Box, the Rare Event Berries and the Master
Ball. Every card has a `.wc3` for all five games. One more entry,
`berry-fix-zigzagoon`, is a card of the project's card maker
(`../cardmaker/`), the one the sender's README demo delivers.

Chained after a wireless delivery, the Aurora Ticket (from the unmodified
Aurora Ticket ROM, on the four FireRed and LeafGreen builds) and the cards of
the project's sender, each picked in its menu with a `--sender-input` script
(the pick-up chains of `tests/link/test_link.py`), pass too.
`./pickup.sh emerald aurora-ticket ...` stops at the wireless step, as Emerald
refuses that sender (above).

The emulation is deterministic, so with no wait a game rolls the same values
on every run. `--wait` changes them: with waits of 1, 2, 17, 60 and 333 frames
WISHMKR Jirachi, MYSTRY Mew and Pokemon Channel Jirachi on FireRed and Aura Mew
on Emerald each got five different PIDs, and every run passed. The Starter
Egg's species is the one outcome only a roll decides: waits of 1 to 30 frames
on FireRed gave all nine (BULBASAUR with 6, CHARMANDER with 27, SQUIRTLE with
8, CHIKORITA with 7, CYNDAQUIL with 4, TOTODILE with 2, TREECKO with 5, TORCHIC
with 1, MUDKIP with 3), and all passed.

PKHeX's legality analysis (`--legality`, see "Checking legality with
PKHeX") accepts every Pokemon and egg the entries hand over except the
Starter Egg's, on all five games, with waits of 0, 7, 19 and 33 frames: 720
pick-ups, 339 different PIDs (two cards collected in the same game after the
same wait can share one). It matches each to the right event in its own
list: the WISHMKR, CHANNEL and 10 ANIV gifts, both Deoxys, both Mew, ROCKS
Metang, the Pokemon Box eggs and the three Colosseum gifts. The Box Eggs and
the Starter Egg were also hatched, by walking until they hatched and saving
(waits 0 and 19, 50 eggs), and PKHeX accepts the hatched Box Egg Pokemon too.
It refuses the Starter Egg, which is not an official event, both as an egg
("Can't obtain Egg from Egg Location." and "PID+ correlation does not match
what was expected for the Encounter's type.") and hatched (the second
message). PKHeX can only take a Generation III egg as a Day Care egg or one
of the few eggs the games themselves give, and this one is neither: the
game's `giveegg` marks it as met at the special egg location (0xFD, where a
Day Care egg is marked as met at the Day Care) and makes its PID and IVs from
one run of the random number generator, which breeding does not do.
The card maker's rebuilt Starter Egg is an ordinary Day Care egg instead,
which PKHeX accepts (`cardmaker/tests/test_rig.py`).
Changing one value of a legal Pokemon (its PID, its trainer ID, or a fourth
move it cannot learn), with the checksum fixed, makes PKHeX refuse it.

## Limitations

- The emulated adapter is the core's model of it, not the real hardware; see
  the comments in `third_party/gpsp/rfu.c`. In particular, data is delivered
  whole and in order, there is no radio loss, signal strength is always full,
  and the core picks device ids from the host clock, so the exact packet count
  varies between runs (the outcome and the saved data do not).
- Each GBA runs a whole frame before the other runs its next one, so the link
  has up to a frame of latency each way.
- The cores use gpSP's built-in BIOS, not Nintendo's.
- Emerald's cartridge clock follows the host clock.

## Credits

The emulator is the gpSP libretro core by David Guillen Fandos and
contributors (GPL-2.0), built from source by `setup.sh`. The receiving games
are built from the pret decompilations.

The optional legality check (`legality.sh`, `setup_legality.sh`) uses
PKHeX.Core by Kaphotics and contributors, which is GPL-3.0; it is downloaded
and built by `setup_legality.sh`, not included here. The small program in
`legality/` links it, so treat that program as GPL-3.0 code too.
