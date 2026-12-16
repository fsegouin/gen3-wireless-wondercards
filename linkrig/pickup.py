"""Collect a saved WONDER CARD's gift from the deliveryman on 2F of a Pokemon
Center, then check what the game saved.

usage: python3 pickup.py --receiver ROM --save SAVE --card ID --out DIR
                         [--wc3 FILE | --keep-card] [--input SCRIPT] [--cards FILE]
                         [--wait FRAMES] [--legality] [--watch [--fast]]

Without --keep-card, the card's .wc3 (from the card entry in cards.json,
looked up in the GB-Link card repository's wc3/<language>/<game> folder, then
in the card maker's build, build/cards/cardmaker/<language>/<game>, unless
--wc3 names one) is put in SAVE as a wireless receive would leave it. With
--keep-card, the card already in SAVE is used, as after a wireless delivery.
The save is set to continue in front of the deliveryman; the game then plays
SCRIPT (by default inputs/<prefix>_<entry's input>.txt, the prefix frlg,
emerald or emerald_jp), which talks to him and saves from the menu. Before he is talked to, the player waits FRAMES more
frames (the game advances its random number generator every frame), and for
an entry with a "choice" the script declines the Pokemon offered before that
one and takes it. The run passes only if the saved game holds what the card
entry expects. The input played, screenshots, the starting save and the final
save go to DIR, and nothing is written anywhere else. With --legality, every
Pokemon in the final save must also pass PKHeX's legality analysis
(legality.sh, set up with setup_legality.sh); its report goes to
DIR/legality.json. With --watch, a window shows the game while it plays, at
the GBA's speed or, with --fast, as fast as the emulator goes (viewer.py).
"""

import argparse
import json
import os
import subprocess
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402
import viewer  # noqa: E402

SAVE_SIZE = 0x20000
CARDS_FILE = os.path.join(host.RIG_DIR, "cards.json")
# Where a card entry's .wc3 is looked up: the GB-Link card repository's
# cards, then the card maker's, as the sender's build makes them.
WC3_DIRS = [os.path.join(host.RIG_DIR, "..", "external", "gblink-wondercards", "wc3", "English"),
            os.path.join(host.RIG_DIR, "..", "build", "cards", "cardmaker", "English")]

# Where the player continues: in front of the deliveryman's counter, as a
# player who walked up to him stands. He stands at (1, 2) of Viridian City's
# (FireRed, LeafGreen) or Oldale Town's (Emerald) Pokemon Center 2F
# (data/maps/*_PokemonCenter_2F/map.json), shown while the saved card is valid
# (CableClub_EventScript_HideOrShowMysteryGiftMan), behind the counter at
# (1, 3) (MB_COUNTER in data/layouts/PokemonCenter_2F), so (1, 4) is the floor
# tile he is talked to from, across the counter.
DELIVERYMAN = {"frlg": (5, 5, 1, 4), "emerald": (2, 3, 1, 4)}

# The line of a pick-up input script that talks to the deliveryman.
TALK_MARKER = "# talk to him"
# Frames to let a "Would you like ...?" offer print before answering it.
OFFER_WAIT = 180

MASK = 0xFFFFFFFF
LEGALITY = os.path.join(host.RIG_DIR, "legality.sh")


class Lcg:
    """A linear congruential generator, forwards and backwards."""

    def __init__(self, mul, add):
        self.mul, self.add = mul, add
        self.inv_mul = pow(mul, -1, 1 << 32)

    def next(self, state):
        return (state * self.mul + self.add) & MASK

    def prev(self, state):
        return ((state - self.add) * self.inv_mul) & MASK


# The GBA games' (src/random.c) and the GameCube games' generators, as the
# event code runs them (tools/native-cards/eventmon.s, rand16).
GBA = Lcg(0x41C64E6D, 0x6073)
GAMECUBE = Lcg(0x000343FD, 0x00269EC3)
MYSTRY_RELEASED_SEED = 0x6065
ITEM_GANLON_BERRY, ITEM_SALAC_BERRY = 169, 170
VERSION_SAPPHIRE = 1


def rom_info(rom_path):
    """(game code, game name, layout, folder of its .wc3 files)."""
    with open(rom_path, "rb") as f:
        header = f.read(0xC0)
    code = header[0xAC:0xB0].decode("ascii", "replace")
    name, layout = gen3save.game_layout(rom_path)
    folder = name if layout["family"] == "emerald" else f"{name} 1.{header[0xBC]}"
    return code, name, layout, folder


def is_shiny(pid, tid, sid=0):
    return ((pid >> 16) ^ (pid & 0xFFFF) ^ tid ^ sid) >> 3 == 0


def ivs_from_halves(first, second):
    """IVs as the game packs them from two calls: HP, Attack, Defense from the
    low 15 bits of the first, Speed, Sp. Atk, Sp. Def from the second's."""
    return (first & 0x7FFF) | (second & 0x7FFF) << 15


def gba_origins(rng, pid):
    """GBA LCG states right after the call that gave the PID's high half, for
    each origin eventmon.s allows (give_mon)."""
    if rng["seed"] == "16-bit":
        for seed in range(0x10000):
            yield GBA.next(seed)
    elif rng["seed"] == "mystry":
        for seed in rng["seeds"]:
            for along in ([2] if seed == MYSTRY_RELEASED_SEED else [1, 2, 3, 4]):
                state = seed
                for _ in range(5 * along + 1):
                    state = GBA.next(state)
                yield state
    elif rng["seed"] == "32-bit":
        for high in {pid >> 16, ((pid - 8) & MASK) >> 16}:
            for low in range(0x10000):
                yield high << 16 | low
    else:
        raise ValueError(f"unknown seed kind {rng['seed']!r}")


def gba_matches(rng, mon, tid):
    """eventmon.s's own GBA LCG run: PID (high, low; anti-shiny adds 8 and
    rounds down to 8 when it would be shiny), two calls of IVs, then the call
    for the OT's gender or WISHMKR's berry."""
    for state in gba_origins(rng, mon["personality"]):
        high = state >> 16
        state = GBA.next(state)
        pid = high << 16 | state >> 16
        if rng.get("anti_shiny") and is_shiny(pid, tid):
            pid = ((pid + 8) & MASK) & ~7
        if pid != mon["personality"]:
            continue
        state = GBA.next(state)
        first = state >> 16
        state = GBA.next(state)
        if ivs_from_halves(first, state >> 16) != mon["ivs"]:
            continue
        extra = rng.get("extra")
        if extra:
            state = GBA.next(state)
            call = state >> 16
            if extra == "ot_gender_bit7" and mon["ot_gender"] != (~call >> 7) & 1:
                continue
            if extra == "ot_gender_div3" and mon["ot_gender"] != (call // 3) & 1:
                continue
            if extra == "wishmkr_item" and mon["held_item"] != ITEM_SALAC_BERRY - ((call // 3) & 1):
                continue
        return True
    return False


def channel_matches(mon, tid):
    """Pokemon Channel's GameCube LCG run (eventmon.s, F_CHANNEL): the secret
    id, the PID's high and low halves (bit 31 flipped unless (low < 8) equals
    high ^ secret id ^ trainer id), the top bits of three calls for the berry
    (Ganlon or Salac), the game (Sapphire or Ruby) and the OT's gender, then
    six IVs from the top five bits of a call each."""
    stored = mon["personality"]
    for high in (stored >> 16, (stored >> 16) ^ 0x8000):
        for low_bits in range(0x10000):
            state = high << 16 | low_bits
            sid = GAMECUBE.prev(state) >> 16
            if sid != mon["secret_id"]:
                continue
            state = GAMECUBE.next(state)
            low = state >> 16
            pid = high << 16 | low
            if (high ^ sid ^ tid) != (1 if low < 8 else 0):
                pid ^= 0x80000000
            if pid != stored:
                continue
            bits = []
            for _ in range(3):
                state = GAMECUBE.next(state)
                bits.append(state >> 31)
            ivs = 0
            for shift in range(0, 30, 5):
                state = GAMECUBE.next(state)
                ivs |= (state >> 27) << shift
            if (mon["held_item"] == ITEM_GANLON_BERRY + bits[0]
                    and mon["met_game"] == VERSION_SAPPHIRE + bits[1]
                    and mon["ot_gender"] == bits[2] and mon["ivs"] == ivs):
                return True
    return False


def colosseum_matches(mon, tid):
    """Colosseum's GameCube LCG run (eventmon.s, F_CXD): two calls of IVs, the
    ability's call, then the PID's high and low halves, never shiny (a shiny
    one starts again from the next seed)."""
    pid = mon["personality"]
    if is_shiny(pid, tid):
        return False
    for low_bits in range(0x10000):
        state = (pid >> 16) << 16 | low_bits
        if GAMECUBE.next(state) >> 16 != pid & 0xFFFF:
            continue
        second = GAMECUBE.prev(GAMECUBE.prev(state))
        first = GAMECUBE.prev(second)
        if ivs_from_halves(first >> 16, second >> 16) == mon["ivs"]:
            return True
    return False


def createmon_matches(rng, mon):
    """The game's own Random() run for a script's pick then giveegg
    (CreateMon, src/pokemon.c): the pick's call (call % len(picks) chooses
    the species), the PID from two calls (Random32: the operands' order is the
    compiler's, so both are tried), then two calls of IVs."""
    pid = mon["personality"]
    picks = rng["picks"]
    for first_half, second_half in ((pid & 0xFFFF, pid >> 16), (pid >> 16, pid & 0xFFFF)):
        for low_bits in range(0x10000):
            state = first_half << 16 | low_bits
            if picks[(GBA.prev(state) >> 16) % len(picks)] != mon["species"]:
                continue
            state = GBA.next(state)
            if state >> 16 != second_half:
                continue
            state = GBA.next(state)
            first = state >> 16
            state = GBA.next(state)
            if ivs_from_halves(first, state >> 16) == mon["ivs"]:
                return True
    return False


def rng_matches(rng, mon):
    """Whether the Pokemon's PID, IVs and the random values after them come
    out of one run of the generator its event uses, from an origin it allows."""
    method = rng.get("method", "gba")
    if method == "gba":
        return gba_matches(rng, mon, rng["tid"])
    if method == "channel":
        return channel_matches(mon, rng["tid"])
    if method == "colosseum":
        return colosseum_matches(mon, rng["tid"])
    if method == "createmon":
        return createmon_matches(rng, mon)
    raise ValueError(f"unknown random number method {method!r}")


def expected_value(value, code, family, block2, japanese=None):
    """An expectation's value: one per family when given as {"frlg": ...,
    "emerald": ...}; "game" is the receiving game's version, "player",
    "player_secret", "player_name" and "player_gender" the player's; anything
    else as written. The player's name is read in the game's character set,
    or with japanese given, in the one it says (a Pokemon's names are read
    in its language's)."""
    if isinstance(value, dict):
        value = value[family]
    if value == "game":
        return gen3save.VERSIONS[code]
    if value == "player":
        return gen3save.player_trainer_id(block2) & 0xFFFF
    if value == "player_secret":
        return gen3save.player_trainer_id(block2) >> 16
    if value == "player_name":
        if japanese is None:
            japanese = gen3save.GAMES[code][1]["language"] == "Japanese"
        return gen3save.player_name(block2, japanese)
    if value == "player_gender":
        return gen3save.player_gender(block2)
    return value


def find_wc3(folder, name, language="English"):
    """The path of a card entry's .wc3 for a game folder, in the first of
    WC3_DIRS (in the game's language's folder) that has it."""
    paths = [os.path.join(os.path.dirname(directory), language, folder, name) for directory in WC3_DIRS]
    for path in paths:
        if os.path.exists(path):
            return path
    sys.exit(f"{name} is in none of {', '.join(os.path.dirname(path) for path in paths)}"
             " (the card maker's cards are built by gmake in the repository's root)")


def check(entry, before, after, code, layout):
    """Return a list of (passed, description)."""
    family = layout["family"]
    results = []
    b1, b2 = before.saveblock1(), before.saveblock2()
    a1, a2 = after.saveblock1(), after.saveblock2()
    results.append((after.counter() > before.counter(),
                    f"the game saved after the pick-up (save counter {before.counter()} -> {after.counter()})"))

    card_crc, card, script_crc, script = gen3save.mystery_gift_data(a1, layout)
    results.append((card_crc == gen3save.crc16(card) and script_crc == gen3save.crc16(script) and any(card),
                    "the WONDER CARD and RAM script are still saved and pass their CRC16"))

    for flag in entry.get("flags_set", []):
        number = layout[flag] if isinstance(flag, str) and not flag.startswith("0x") else int(str(flag), 0)
        results.append((gen3save.flag_is_set(a1, layout, number)
                        and not gen3save.flag_is_set(b1, layout, number),
                        f"flag {flag} ({number:#x}) was clear and is now set"))

    bag_before = gen3save.bag(b1, b2, layout)
    bag_after = gen3save.bag(a1, a2, layout)
    for pocket, items in entry.get("bag", {}).items():
        for item, quantity in items:
            had = sum(q for i, q in bag_before[pocket] if i == item)
            has = sum(q for i, q in bag_after[pocket] if i == item)
            results.append((has - had == quantity,
                            f"bag {pocket}: item {item} went from {had} to {has} (expected +{quantity})"))

    if "money" in entry:
        money_before = gen3save.money(b1, b2, layout)
        money_after = gen3save.money(a1, a2, layout)
        for field, value in entry["money"].items():
            wanted = expected_value(value, code, family, a2)
            if wanted is None:
                passed = money_after[field] is None
                gained = None
            else:
                gained = money_after[field] - money_before[field]
                passed = gained == wanted
            results.append((passed, f"{field}: {money_before[field]} -> {money_after[field]} "
                                    f"(expected {'none' if wanted is None else f'+{wanted}'})"))

    expect = entry.get("pokemon")
    party_before = gen3save.party(b1, layout)
    party_after = gen3save.party(a1, layout)
    if expect is None:
        results.append((len(party_after) == len(party_before),
                        f"party size unchanged ({len(party_before)} -> {len(party_after)})"))
        return results
    results.append((len(party_after) == len(party_before) + 1,
                    f"party size {len(party_before)} -> {len(party_after)}"))
    if len(party_after) != len(party_before) + 1:
        return results
    mon = party_after[-1]
    print("received:", json.dumps(mon, ensure_ascii=False))
    results.append((mon["checksum_ok"], "the Pokemon's data passes its checksum"))
    for field, value in expect.items():
        if field == "national_dex":
            continue
        wanted = expected_value(value, code, family, a2, mon["language"] == gen3save.LANGUAGE_JAPANESE)
        if isinstance(wanted, list) and field != "moves":
            passed = mon[field] in wanted
        else:
            passed = mon[field] == wanted
        results.append((passed, f"{field}: {mon[field]!r} (expected {wanted!r})"))
    if "national_dex" in expect:
        national = expect["national_dex"]
        if isinstance(national, dict):
            national = national[str(mon["species"])]
        seen, owned = gen3save.pokedex_flags(a2, national)
        registered = not mon["egg"]
        results.append((seen == registered and owned == registered,
                        f"Pokedex #{national}: seen {seen}, caught {owned} (expected {registered})"))
    rng = entry.get("rng")
    if rng:
        rng = dict(rng, tid=expected_value(expect["ot_id"], code, family, a2))
        results.append((rng_matches(rng, mon),
                        f"PID {mon['personality']:#010x} and IVs {mon['ivs']:#010x} come from the event's "
                        f"random number calls ({rng.get('method', 'gba')}"
                        + (f", {rng['seed']} origin)" if "seed" in rng else ")")))
    return results


def legality(save_path, game, report_path):
    """Return a list of (passed, description) from PKHeX's legality analysis
    of every Pokemon in the save, and write its report to report_path."""
    run = subprocess.run([LEGALITY, "--json", "--game", game.lower(), save_path],
                         capture_output=True, text=True)
    if run.returncode not in (0, 1):
        return [(False, f"PKHeX legality check could not run: {run.stderr.strip()}")]
    with open(report_path, "w") as f:
        f.write(run.stdout)
    results = []
    for mon in json.loads(run.stdout)[0]["pokemon"]:
        what = f"PKHeX: {mon['where']} {'egg of ' if mon['egg'] else ''}{mon['species']}"
        results.append((mon["legal"], f"{what} is {'legal' if mon['legal'] else 'NOT legal'}, "
                                      f"matched {mon['encounter']['name']}"))
        results += [(False, f"{what}: {problem}") for problem in mon["problems"]]
    if not results:
        results.append((True, "PKHeX: the save holds no Pokemon, so there is nothing to check"))
    return results


def compose_input(script_path, choice, wait):
    """The input script's lines, with `wait` frames before the line that talks
    to the deliveryman and, for a choice, a NO (B) to each Pokemon offered
    before that one and a YES (A) to it."""
    with open(script_path) as f:
        lines = f.read().splitlines()
    talk = [i for i, line in enumerate(lines) if TALK_MARKER in line]
    if len(talk) != 1:
        raise ValueError(f"{script_path}: needs exactly one line marked {TALK_MARKER!r}")
    at = talk[0]
    before = [f"wait {wait}                # before talking to him"] if wait else []
    after = []
    if choice:
        for _ in range(choice - 1):
            after += [f"wait {OFFER_WAIT}", "press B                 # NO to this one"]
        after += [f"wait {OFFER_WAIT}", "shot offer", "press A                 # YES to this one"]
    return lines[:at] + before + [lines[at]] + after + lines[at + 1:]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--receiver", required=True, help="receiving game ROM")
    parser.add_argument("--save", required=True, help="save to start from")
    parser.add_argument("--card", required=True, help="card entry in cards.json")
    parser.add_argument("--out", required=True, help="output directory")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--wc3", help=".wc3 file to put in the save (default: the entry's)")
    source.add_argument("--keep-card", action="store_true", help="use the card already in the save")
    parser.add_argument("--input", help="input script (default: the entry's for this game)")
    parser.add_argument("--cards", default=CARDS_FILE, help="card entries (default: cards.json)")
    parser.add_argument("--wait", type=int, default=0, help="frames to wait before talking (default 0)")
    parser.add_argument("--legality", action="store_true",
                        help="also check every Pokemon in the final save with PKHeX")
    viewer.add_options(parser)
    args = parser.parse_args()
    viewer.check_options(parser, args)

    with open(args.cards) as f:
        cards = json.load(f)
    if args.card not in cards:
        sys.exit(f"no card entry {args.card!r} in {args.cards}")
    entry = cards[args.card]
    code, game, layout, folder = rom_info(args.receiver)
    family = layout["family"]
    if family not in entry.get("families", [family]):
        sys.exit(f"card entry {args.card!r} is not for {game}")

    with open(args.save, "rb") as f:
        save = gen3save.Save(f.read())
    if not args.keep_card:
        if "wc3" not in entry and not args.wc3:
            sys.exit(f"card entry {args.card!r} names no .wc3: use --keep-card or --wc3")
        wc3_path = args.wc3 or find_wc3(folder, entry["wc3"], layout["language"])
        with open(wc3_path, "rb") as f:
            card = gen3save.receive_wc3(save, layout, f.read())
        print(f"put {os.path.basename(wc3_path)} (card flag id {card[0] | card[1] << 8:#06x}) in the save")
    gen3save.set_continue_warp(save, layout, *DELIVERYMAN[family])
    start = gen3save.Save(save.data)

    os.makedirs(args.out, exist_ok=True)
    start_path = os.path.join(args.out, "start.sav")
    with open(start_path, "wb") as f:
        f.write(start.data)
    script = args.input or os.path.join(host.RIG_DIR, "inputs", f"{layout['inputs']}_{entry['input']}.txt")
    played = os.path.join(args.out, "input.txt")
    with open(played, "w") as f:
        f.write("\n".join(compose_input(script, entry.get("choice"), args.wait)) + "\n")
    core = host.Core(args.receiver)
    window = None
    try:
        core.load_save(start_path)
        if args.watch:
            window = viewer.Viewer([core], f"Pokemon {game}: pick-up", args.fast)
        host.run([core], [host.InputScript(played)], args.out, window and window.show)
        core.write_png(os.path.join(args.out, "end.png"))
        save_data = core.read_save(SAVE_SIZE)
    finally:
        if window:
            window.close()
        core.close()
    with open(os.path.join(args.out, "picked_up.sav"), "wb") as f:
        f.write(save_data)
    print(f"{game}: saves and screenshots in {args.out}")

    try:
        after = gen3save.Save(save_data)
    except ValueError as e:
        print(f"FAIL saved game: {e}")
        return 1
    results = check(entry, start, after, code, layout)
    if args.legality:
        results += legality(os.path.join(args.out, "picked_up.sav"), game,
                            os.path.join(args.out, "legality.json"))
    for passed, text in results:
        print(("PASS " if passed else "FAIL ") + text)
    if all(passed for passed, _ in results):
        print(f"PASS: {game} handed over what {args.card} promises")
        return 0
    print(f"FAIL: {game} did not hand over what {args.card} promises")
    return 1


if __name__ == "__main__":
    sys.exit(main())
