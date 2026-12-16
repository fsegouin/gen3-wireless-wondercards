# Card maker

Makes Wonder Cards that give Generation III Pokemon, for the five games the
sender ROM serves (FireRed, LeafGreen and Emerald, in every language and
revision: 22 builds). One TOML file describes one card; the builder writes a
`.wc3` per build, in the same tree as the GB-Link card repository's `wc3/`
(`<Language>/<Game>[ 1.x]/<label>.wc3`), which `tools/pack_cards.py` reads.

The code is a library (`cardmaker.description`, `cardmaker.builder`) with a
command line on top. It needs Python 3.11 or later and the `arm-none-eabi`
binutils the project already uses. Everything it writes goes under
`cardmaker/build/`.

```fish
# build every official card in cardmaker/events (or the files or folders named)
python3 -m cardmaker build
python3 -m cardmaker build cardmaker/events/wishmkr-jirachi.toml --out cardmaker/build/wc3
python3 -m cardmaker build cardmaker/extras

# collect a card in an emulated game and see what it gives, with PKHeX's verdict
python3 -m cardmaker check cardmaker/events/pcny-dragon-week.toml
python3 -m cardmaker check cardmaker/events/pcny-dragon-week.toml --game all --rolls 4 --choice all

# tests: the fast ones, the everyday emulator run (about 2 minutes), the full
# one (every card in all five games, every gift, every random option)
python3 -m unittest cardmaker.tests.test_cards cardmaker.tests.test_events
python3 -m unittest cardmaker.tests.test_rig
env CARDMAKER_FULL=1 python3 -m unittest cardmaker.tests.test_rig
```

`check` builds the card, puts it in the link test rig's Mystery Gift save,
talks to the deliveryman in the emulated game, saves, and prints each Pokemon
the game gave: species, level, nickname, trainer, origin, moves, item, PID and
IVs, then PKHeX's verdict and the event it matched (`linkrig/legality.sh`).
`--game` is `firered` (the default), `firered_rev1`, `leafgreen`,
`leafgreen_rev1`, `emerald` or `all`; `--rolls N` talks after N different
waits, so random values differ; `--choice N` or `all` picks the gift on a card
whose player chooses. For a `.pk3` gift it also checks the file itself and
says whether the game kept its 80 bytes. A Pokemon PKHeX refuses is shown as
NOT LEGAL and the card still builds. If the legality check is not set up, the
output says LEGALITY NOT CHECKED and how to set it up
(`linkrig/setup_legality.sh`); nothing is then called legal. It needs the
rig's ROMs (`linkrig/README.md`, "Setup"); it makes its own Mystery Gift
saves once, in `cardmaker/build/saves/`, and writes each run's saves and
screenshots to `cardmaker/build/check/`.

## The card description

A file holds the card, the messages the deliveryman says, defaults shared by
the gifts (`[pokemon]`), and one `[[gift]]` table per gift. An unknown key is
an error, and every error names the file and the field.

### Top level

| key | value |
| --- | --- |
| `label` | the `.wc3` file name, and the name the sender's manifest (`cards/events.tsv`) lists the card by; the manifest gives the menu's own display name |
| `games` | some of `"FireRed"`, `"LeafGreen"`, `"Emerald"`; default all three |
| `languages` | some of `"Japanese"`, `"English"`, `"French"`, `"Italian"`, `"German"`, `"Spanish"`; default all |
| `choice` | with several gifts: `"player"` (default; the deliveryman offers each in turn, Yes takes it), `"random"` (the card picks one, by the gifts' `weight`) or `"table"` (the Pokemon Center 5th anniversary Eggs: the eight gifts in the order of PKHeX's `PCJPFifthAnniversary` table, whose entry the two calls before the PID pick) |

### `[card]`

| key | value |
| --- | --- |
| `title` | the card's title line |
| `subtitle` | the line under it, left of the card number |
| `body` | up to 4 lines |
| `footer` | up to 2 lines |
| `icon` | a species name or number, or `"Egg"`; default the first gift's |
| `background` | 0 to 7 |
| `flag_id` | the card's id, 1 to 65535, unique in the folder; 1000 to 1002 are the games' event tickets. The project's cards take theirs from `data/flag_ids.tsv` (below) |
| `id_number` | the number drawn on the card; default `flag_id - 1000` |

International lines hold 40 characters and must fit the width the games draw
(title 200 pixels, subtitle 160, body and footer 224), measured with both
games' fonts. `[card.japanese]` has the same keys for the Japanese games, and
is needed when Japanese is among `languages` (18, 13 and 20 characters).

### `[messages]`

Optional: `received`, `offer`, `pc`, `already`, `refused`, with
`[messages.japanese]` for the Japanese games. `{PLAYER}` and `{STR_VAR_1}`
(the species) are filled in by the game, a line break starts a new line and
`¶` a new box. Each line must fit both games' message boxes. The defaults:

| key | English |
| --- | --- |
| `received` | `{PLAYER} received {STR_VAR_1}!` (`an EGG` when every gift is an Egg) |
| `offer` | `Take {STR_VAR_1}?` (choice cards) |
| `pc` | `Sent to the PC.` |
| `already` | `Already received!` |
| `refused` | `It can't be received.` (a game the card was not built for, or a full party and PC) |

### A recipe gift: `[[gift]]` (or defaults in `[pokemon]`)

| key | value |
| --- | --- |
| `species` | name or national number |
| `event` | the row of `data/events.tsv` an official gift recreates (`"E001"`); the tests hold the gift to it |
| `level` | 1 to 100, not below the species' lowest level |
| `egg` | `true` for an Egg (level 5, Japanese, named タマゴ, as the games make them) |
| `moves` | 1 to 4 move names; default the level-up moves CreateMon gives |
| `held_item` | an item a Pokemon can hold, or `"none"`, or a rule |
| `origin` | `"receiving"` (default) or `"Ruby"`, `"Sapphire"`, `"Emerald"`, `"FireRed"`, `"LeafGreen"`, `"Colosseum"` |
| `language` | `"receiving"` (default) or a language |
| `nickname` | text, or a table by language; default the species name in the Pokemon's language |
| `ball` | a ball's name; default Poké Ball |
| `met_location` | 0 to 255; default 255 (an event) |
| `met_level` | default the level (0 for an Egg) |
| `fateful` | the fateful encounter flag; Mew and Deoxys need it to obey |
| `ribbons` | some of `Champion`, `Winning`, `Victory`, `Artist`, `Effort`, `Marine`, `Land`, `Sky`, `Country`, `National`, `Earth`, `World` |
| `method` | how the PID and IVs are made; see below. Default `"game"` |
| `shiny` | `"random"`, `"never"` or `"always"`: must agree with the method (`never` turns `BACD_R` into `BACD_R_A` and `BACD_U` into `BACD_U_AX`) |
| `weight` | with `choice = "random"`: 1 to 255, default 1; at most 255 in all |
| `seed` | with `Method_1` or `Method_4`: the 32-bit seed the PID and IVs come from |
| `[gift.mail]` | with a mail item as `held_item`: `words` (1 to 9 Easy Chat words, by their `EC_WORD_` names, or Pokemon names) and `author` (the name it is signed with; its trainer id is the gift's). The gift then goes to the party only: with a full party the card refuses it, to be collected later, because a Pokemon holding Mail must never reach a PC box |
| `[gift.trainer]` | `name` (text, a table by language, or a rule; default the player's), `gender` (`"male"`, `"female"`, `"player"` or a call rule), `id` (a number, `[first, last]` for a random one, or `"player"`, the default), `secret_id` (with a fixed or random `id`; default 0) |

A rule, for `held_item` and `trainer.name`:

* `{ pick = [a, b], weights = [3, 1] }`: picked at random when the gift is
  made (weights optional);
* `{ by = "D3", values = [a, b] }`: from a call of the event's random number
  generator after the IVs, as PKHeX's `GiftGender3` reads them: `D3`
  (call / 3) & 1, `S3` bit 3, `S7` bit 7 inverted, `SG15` bit 15 of the
  second call. `trainer.gender` takes the rule's name alone (`gender = "S7"`).

The gifts of one card share their method, shininess, trainer id and secret id.

### Methods

| method | what it makes (PKHeX's name) |
| --- | --- |
| `game` | CreateMon's own PID and IVs |
| `DayCare` | an Egg as the receiving game's Day Care makes one: met at its Day Care's map section, a PID apart from the IVs, the player's |
| `BACD_R` | the GBA event generator from a 16-bit seed: PID high then low, IVs |
| `BACD_R_A` | the same, made non-shiny by adding 8 |
| `BACD_U` | from a 32-bit seed |
| `BACD_U_AX` | 32-bit seed, never shiny by XOR (Pokemon Center New York) |
| `BACD_RBCD` | always shiny, seed 0 to 213 (Berry Fix) |
| `BACD_M` | the MYSTRY Mew seed table and its siblings |
| `BACD_TA` | two table calls, then `BACD_R_A` (Negai Boshi Jirachi) |
| `Method_2` | low half first, one call skipped before the IVs (Pokemon Center New York Wish Eggs) |
| `Channel` | Pokemon Channel's generator: also the secret id, item, game and trainer gender |
| `CXD` | Colosseum's generator, never shiny |
| `Method_1`, `Method_4` | a fixed PID and IVs from the gift's `seed` (the Trade and Battle Day ROM's Pokemon, made as wild ones) |

### An exact gift

`pk3 = "path/to/file.pk3"` (relative to the description) gives that Pokemon
byte for byte. The file has 80 or 100 bytes, encrypted as the games keep it or
decrypted as PKHeX writes it; the builder reads it whichever way its checksum
fits, and checks its species, moves and item. Only `weight` may go with it;
`[pokemon]` defaults do not apply to it.

### A complete recipe

```toml
# The Jirachi of the WISHMKR distribution (PKHeX EncountersWC3).
label = "Jirachi (WISHMKR Event)"

[card]
title = "WISHMKR JIRACHI"
subtitle = "Bonus disc gift"
body = [
    "The JIRACHI that wished its way out of",
    "the bonus disc, holding a SALAC or",
    "GANLON BERRY.",
]
footer = ["See the deliveryman to collect it."]
icon = "Jirachi"
background = 3
flag_id = 1046

[card.japanese]
title = "WISHMKR ジラーチ"
subtitle = "ボーナスディスク"
body = ["ねがいを かなえる", "ジラーチを プレゼント！"]
footer = ["はいたついんから うけとってね"]

[[gift]]
species = "Jirachi"
level = 5
moves = ["Wish", "Confusion", "Rest"]
held_item = { by = "D3", values = ["Salac Berry", "Ganlon Berry"] }
origin = "Ruby"
language = "English"
method = "BACD_R"

[gift.trainer]
name = "WISHMKR"
gender = "male"
id = 20043
```

### An exact gift's description

```toml
[[gift]]
pk3 = "eevee.pk3"
```

The tests write such a file and description of their own while they run
(`tests/sample_pk3.py`); the project holds no Pokemon file.

## How it works

A card is a Wonder Card and a RAM script of at most 995 bytes, which the
deliveryman in the Pokemon Center runs. The script (`script.py`) checks the
ROM's game, language and, where two revisions differ, revision; loads a
16-byte trampoline into the script context (`asm/trampoline.s`) so that
`callnative` can reach code inside the script; offers the gifts or picks
one; calls the routine to give the Pokemon; and says how it went. The
messages follow, then the code.

The code is `asm/giftmon.s`, one source for every card and every build: the
builder assembles it with each ROM's addresses (read from the submodule's
`tools/native-cards/roms.mjs` by `roms.py`) and with an `F_` symbol for each
part the card uses, so a card carries only the code it needs. What to give is
data, not code: `datablock.py` writes the gift data block the routine reads
(its layout is documented at the top of `giftmon.s`): a 16-byte header, a
byte per gift, an optional pick table or seed table, the fields every gift
shares, then each gift: species, level, flags, moves, and `MON_DATA_*`
fields with their values or rules. The routine creates the Pokemon with
CreateMon, runs the event's random number generator for its PID and IVs, sets
the fields, and puts it in the party or, when the party is full, the PC.

Byte budget, measured on the builds (the largest of each card's builds):

| part | bytes |
| --- | --- |
| script commands and messages | 216 to 292 (more for a choice, the Japanese texts are shorter) |
| routine, one gift, `game` method | 316 to 356 (380 with `DayCare`) |
| routine, GBA event methods | 432 to 520 |
| routine, Channel | 544 |
| data block, one gift | 52 to 104 (the exact gift: 104) |
| each further gift, no moves | about 7 |
| each further gift, with four moves | about 15, more with fields of its own |
| MYSTRY's seed table | 176 |

So a card holds the cap of 32 gifts without moves, about 20 with four moves
each (a choice card), fewer with fields of their own. The cards here use up
to 984 bytes (the Gather More cards). A gift that knows its level's own
moves leaves them to CreateMon, and a card whose fields read no register
leaves that code out.

## The cards

`events/` holds official distributions only, everything that goes into the
sender's list: 70 cards giving the 236 recreatable gifts of the event list
(`data/events.tsv`), grouped by campaign and split where a campaign does not
fit one script or would make too long a list to say Yes or No to. Every gift
names its row (`event`), and `tests/test_events.py` holds it to that row field
by field; no row is given by two cards except three the list itself shares
between two distributions (`SHARED_ROWS` in that test says which).

`extras/` holds the Starter Egg, an existing card of the GB-Link repository
that is no official event: an Egg as the receiving game's Day Care makes one.
It is built only when named (`python3 -m cardmaker build cardmaker/extras`)
and is not held to the event list; PKHeX checks it as an ordinary Day Care egg.

Card texts are our own. Where a card had to settle what the sources do not
(below), its text says nothing the original event did not.

Japanese games get every card except those of gifts given outside Japan only:
Aura Mew, the English Berry Fix Zigzagoon, the European 10th anniversary, the
Pokemon Center New York cards and the Trade and Battle Day cards. A Japanese
gift keeps its Japanese trainer, name and language in every game.

Three rows of the event list are left out, as the list itself has too little
to recreate them: the Shellder of the Trade and Battle Day, and the Stamp
Absol and Stamp Pichu.

### Flag IDs

`data/flag_ids.tsv` gives out the flag IDs, one per card, as
`events/<stem>` or `extras/<stem>`. 1046 to 1073 are the GB-Link repository's
cards, 1101 to 1999 the ones this project adds, in order. An ID is never
given again: a removed card's line stays, marked `retired`. The tests check
that every card has its own registered ID.

### What the sources do not settle

* Items the list gives as "one of two" without odds are drawn evenly (Negai
  Boshi, Tanabata 2004 and 2006, the Festa Jirachi, the Unknown Spring
  Gardevoir, the Evolution Stone Gloom); the 20% items are 1 in 5.
* The two Mail gifts (PokéPark Meowth, Sunday Wobbuffet) carry the Easy Chat
  words closest in meaning to the original Japanese messages; the Mail's
  author id is the event's trainer id.
* Pokemon Center New York: the list gives Ruby or Sapphire and any trainer
  gender; the cards make Ruby and the player's gender, as PKHeX accepts any.
  Each campaign's trainer names are the machines PKHeX allows for it, drawn
  evenly, with a trainer id from 1 to 2999.
* Trade and Battle Day: the ROM's Pokemon are given as stored (seed, PID, IVs,
  met location as the ROM writes them), met at their level.
* Only the 5th anniversary Eggs pick their gift at random, because there the
  pick and the Pokemon's values come from the same random numbers; every
  other card with several gifts lets the player choose.

## Provenance

GPL-3.0 parts, as the sources they derive from:

* `asm/trampoline.s` is copied from the GB-Link card repository
  (`external/gblink-wondercards`, `tools/native-cards/trampoline.s`).
* `asm/giftmon.s` is written for this project; its approach (a native routine
  called from the RAM script through the trampoline, with the ROM's
  addresses as symbols) and its calls into the games follow that
  repository's `tools/native-cards/eventmon.s`.
* `roms.py` reads that repository's `tools/native-cards/roms.mjs`.
* `data/species.tsv`, `data/moves.tsv`, `data/items.tsv` and `data/mystry.tsv`
  are generated by `tools/make_data.py` from PKHeX (`PKHeX.Core`: species
  names, personal data, move and item names, the MYSTRY seeds) and pret's
  pokeemerald and pokefirered (internal species numbers, hatch cycles,
  holdable items); so are `data/levelup.tsv` (the level-up learnsets) and
  `data/easy_chat.tsv` (the Easy Chat word ids), from the two decompilations;
  `data/widths.tsv` holds the games' glyph widths from them.
* `data/events.tsv` holds facts of the official distributions (species,
  level, trainer, ids, language, origin, moves, item, ball, met data, ribbon,
  fateful flag, shininess and PID/IV method), gathered for this project from
  PKHeX's encounter tables (`EncountersWC3`, `Encounters3RSE`,
  `EncounterGift3NY`, `EncounterGift3JPN`), Bulbapedia's event pages and the
  Trade and Battle Day ROM (its seeds and PIDs), with the corrections the
  sources showed.
* The PID and IV methods in `giftmon.s` and `datablock.py`, and
  `tests/pidiv.py`, follow PKHeX's definitions (`CommonEvent3`,
  `EncounterGift3`, `MystryMew`, `ChannelJirachi`, `MethodCXD`,
  `PCJPFifthAnniversary`).
