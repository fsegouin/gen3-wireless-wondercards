"""Check gen3save's save layout for a game against what the game itself does.

usage: python3 check_layout.py --receiver ROM --wc3 FILE --out DIR

1. The game makes a new save (inputs/<prefix>_new_save.txt) and make_save.py
   sets the Mystery Gift flag. The player's name must read back, the money
   must decode to the 3000 a new game starts with (money and SaveBlock2's
   encryption key), and the party must be empty.
2. The .wc3 is put in that save as gen3save.receive_wc3 does, and the fields
   around it are marked: the card metadata, the trainer ids, every Mystery
   Gift flag and variable and the e-Reader trainer with values the game must
   clear, and the bytes just outside them with values it must keep.
3. The game discards the card from its Mystery Gift menu
   (inputs/<prefix>_discard_card.txt), which clears the card and what goes
   with it (ClearSavedWonderCardAndRelated) and saves. Every byte the game
   changed must lie in a range the layout names, and every such range must
   now be zero; the marked neighbours must be unchanged.

A wrong offset for the card, its CRC or size, the card metadata, the trainer
ids, the RAM script, the flags, the variables or the e-Reader trainer makes
step 3 fail; one for the money or the key makes step 1 fail. The Mystery Gift
flag shows on the title menu (shots in DIR/new_save) and the deliveryman's
gift (pickup.py) checks the party, the continue warp and the Pokedex.
Everything goes to DIR. Exits 0 when every check passes.
"""

import argparse
import os
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402
import make_save  # noqa: E402

SAVE_SIZE = 0x20000
NEW_GAME_MONEY = 3000
KEEP, CLEAR = 0x77, 0x55   # marks for bytes the game must keep and clear


def changed_ranges(before, after):
    """[(start, end)] of the runs of bytes that differ."""
    ranges, start = [], None
    for i, (a, b) in enumerate(zip(before, after)):
        if a != b and start is None:
            start = i
        elif a == b and start is not None:
            ranges.append((start, i))
            start = None
    if start is not None:
        ranges.append((start, len(before)))
    return ranges


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--receiver", required=True, help="game ROM")
    parser.add_argument("--wc3", required=True, help="a .wc3 for the game")
    parser.add_argument("--out", required=True, help="output directory")
    args = parser.parse_args()

    name, layout = gen3save.game_layout(args.receiver)
    prefix = layout["inputs"]
    discard_script = os.path.join(host.RIG_DIR, "inputs", f"{prefix}_discard_card.txt")
    if not os.path.exists(discard_script):
        sys.exit(f"no card discard script for {name} ({discard_script})")
    os.makedirs(args.out, exist_ok=True)
    results = []

    new_save_script = os.path.join(host.RIG_DIR, "inputs", f"{'firered' if prefix == 'frlg' else prefix}_new_save.txt")
    save = make_save.create(args.receiver, new_save_script, os.path.join(args.out, "new_save"))
    b1, b2 = save.saveblock1(), save.saveblock2()
    japanese = layout["language"] == "Japanese"
    player = gen3save.player_name(b2, japanese)
    results.append((bool(player) and "{" not in player, f"the player's name reads {player!r}"))
    cash = gen3save.money(b1, b2, layout)["money"]
    results.append((cash == NEW_GAME_MONEY, f"money decodes to {cash} (a new game has {NEW_GAME_MONEY})"))
    results.append((b1[layout["party_count"]] == 0, f"party count {b1[layout['party_count']]} (expected 0)"))

    with open(args.wc3, "rb") as f:
        gen3save.receive_wc3(save, layout, f.read())
    crc_at, card_at, size, meta_crc_at, meta_at, ids_at, _, _ = gen3save.card_layout(layout)
    mg, rs = layout["mystery_gift"], layout["ram_script"]
    meta_end = mg + meta_at + gen3save.CARD_METADATA_SIZE
    ids_end = mg + ids_at + gen3save.TRAINER_IDS_SIZE
    block = bytearray(save.saveblock1())
    block[mg + meta_crc_at:meta_end] = bytes([CLEAR]) * (meta_end - mg - meta_crc_at)
    block[mg + ids_at:ids_end] = bytes([CLEAR]) * gen3save.TRAINER_IDS_SIZE
    keep = [(mg + crc_at - 8, mg + crc_at), (meta_end, mg + ids_at), (ids_end, ids_end + 4)]
    for start, end in keep:
        block[start:end] = bytes([KEEP]) * (end - start)
    for flag in layout["mystery_gift_flags"]:
        block = bytearray(gen3save.set_flag(bytes(block), layout, flag))
    for var in layout["mystery_gift_vars"]:
        block = bytearray(gen3save.set_var(bytes(block), layout, var, CLEAR << 8 | CLEAR))
    save.write_saveblock1(bytes(block))
    block2 = bytearray(save.saveblock2())
    er = layout["ereader_trainer"]
    block2[er:er + gen3save.EREADER_TRAINER_SIZE] = bytes([CLEAR]) * gen3save.EREADER_TRAINER_SIZE
    save.write_saveblock2(bytes(block2))
    before = gen3save.Save(save.data)
    marked = os.path.join(args.out, "marked.sav")
    with open(marked, "wb") as f:
        f.write(before.data)

    core = host.Core(args.receiver)
    try:
        core.load_save(marked)
        host.run([core], [host.InputScript(discard_script)], args.out)
        data = core.read_save(SAVE_SIZE)
    finally:
        core.close()
    with open(os.path.join(args.out, "discarded.sav"), "wb") as f:
        f.write(data)
    after = gen3save.Save(data)
    results.append((after.counter() > before.counter(),
                    f"the game saved after discarding (save counter {before.counter()} -> {after.counter()})"))

    a1, x1 = before.saveblock1(), after.saveblock1()
    flags, var0 = layout["flags"], layout["vars"] + 2 * (min(layout["mystery_gift_vars"]) - gen3save.VARS_START)
    first_flag, last_flag = min(layout["mystery_gift_flags"]), max(layout["mystery_gift_flags"])
    named = {
        "card CRC and card": (mg + crc_at, mg + card_at + size),
        "card metadata": (mg + meta_crc_at, meta_end),
        "trainer ids": (mg + ids_at, ids_end),
        "RAM script": (rs, rs + 4 + gen3save.RAM_SCRIPT_DATA_SIZE),
        "Mystery Gift flags": (flags + first_flag // 8, flags + last_flag // 8 + 1),
        "Mystery Gift variables": (var0, var0 + 2 * len(layout["mystery_gift_vars"])),
    }
    changed = changed_ranges(a1, x1)
    stray = [(start, end) for start, end in changed
             if not any(s <= start and end <= e for s, e in named.values())]
    results.append((not stray, f"SaveBlock1: the game changed {len(changed)} runs of bytes, "
                               + (", ".join(f"{s:#06x}-{e:#06x}" for s, e in stray) + " outside the layout's ranges"
                                  if stray else "all inside the layout's ranges")))
    for what, (start, end) in named.items():
        if what == "Mystery Gift flags":   # their bytes hold other flags too
            cleared = all(gen3save.flag_is_set(a1, layout, flag) and not gen3save.flag_is_set(x1, layout, flag)
                          for flag in layout["mystery_gift_flags"])
        else:
            cleared = any(a1[start:end]) and not any(x1[start:end])
        results.append((cleared, f"{what} at {start:#06x}-{end:#06x} were set and the game cleared them"))
    for start, end in keep:
        results.append((a1[start:end] == x1[start:end], f"SaveBlock1 {start:#06x}-{end:#06x} next to them kept"))
    a2, x2 = before.saveblock2(), after.saveblock2()
    changed2 = changed_ranges(a2, x2)
    results.append((changed2 == [(er, er + gen3save.EREADER_TRAINER_SIZE)],
                    f"SaveBlock2 changed only at the e-Reader trainer {er:#06x}: "
                    + ", ".join(f"{s:#06x}-{e:#06x}" for s, e in changed2)))

    for passed, text in results:
        print(("PASS " if passed else "FAIL ") + text)
    if all(passed for passed, _ in results):
        print(f"PASS: {name}'s ({layout['language']}) save layout matches what the game does")
        return 0
    print(f"FAIL: {name}'s ({layout['language']}) save layout does not match what the game does")
    return 1


if __name__ == "__main__":
    sys.exit(main())
