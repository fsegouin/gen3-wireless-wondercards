"""Create a Mystery Gift enabled save for a Generation III Pokemon game.

Boots the game from blank flash, plays the input script (which must end with
the game saved), then sets the Mystery Gift flag in the saved SaveBlock1 and
fixes the sector checksums.

usage: python3 make_save.py ROM INPUT_SCRIPT OUT_SAVE [SHOTS_DIR]
Screenshots the script asks for go to SHOTS_DIR, by default out/<script name>/;
nothing else is written but OUT_SAVE.
"""

import os
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402

SAVE_SIZE = 0x20000


def create(rom, script_path, shots):
    """Boot ROM from blank flash, play the input script (screenshots to
    shots), and return the game it saved with the Mystery Gift flag set."""
    _, layout = gen3save.game_layout(rom)
    os.makedirs(shots, exist_ok=True)
    core = host.Core(rom)
    try:
        host.run([core], [host.InputScript(script_path)], shots)
        save = gen3save.Save(core.read_save(SAVE_SIZE))
    finally:
        core.close()

    flag = layout["mystery_gift_flag"]
    save.write_saveblock1(gen3save.set_flag(save.saveblock1(), layout, flag))
    save = gen3save.Save(save.data)
    if not gen3save.flag_is_set(save.saveblock1(), layout, flag):
        sys.exit("the Mystery Gift flag did not stick")
    return save


def main():
    if len(sys.argv) not in (4, 5):
        sys.exit(__doc__.strip())
    rom, script_path, out_save = sys.argv[1:4]
    if len(sys.argv) == 5:
        shots = sys.argv[4]
    else:
        shots = os.path.join(host.RIG_DIR, "out", os.path.splitext(os.path.basename(script_path))[0])
    save = create(rom, script_path, shots)
    os.makedirs(os.path.dirname(os.path.abspath(out_save)), exist_ok=True)
    with open(out_save, "wb") as f:
        f.write(save.data)
    name, _ = gen3save.game_layout(rom)
    print(f"{name} save with Mystery Gift enabled written to {out_save}")

if __name__ == "__main__":
    main()
