"""Run a sender ROM and a receiving Pokemon game linked by emulated Wireless
Adapters, then check what the receiving game saved.

usage: python3 scenario.py --sender ROM --receiver ROM --save SAVE --input SCRIPT
                           --out DIR [--expect-card] [--sender-input SCRIPT]
                           [--watch [--fast]]

The sender runs without input, or plays the --sender-input script (same format
as the receiver's; its screenshots are named sender_<NAME>.png). The receiver
starts from SAVE and plays SCRIPT;
screenshots the script asks for and the receiver's save after the run are
written to DIR, and nothing is written anywhere else. With --expect-card the
run passes only if the saved WONDER CARD and RAM script pass the game's own
checks and are byte for byte what the sender ROM holds (the script up to its
zero padding); without it, the outcome is reported and the run passes.
With --watch, a window shows both screens side by side while they play, at
the GBA's speed or, with --fast, as fast as the emulators go (viewer.py).
"""

import argparse
import os
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402
import viewer  # noqa: E402

SAVE_SIZE = 0x20000


def held_by(rom, data, what):
    """(passed, description) for whether the sender ROM holds data. A sender
    that serves several games may hold the same bytes more than once."""
    count = rom.count(data) if any(data) else 0
    if count == 0:
        return False, f"{what}: not in the sender ROM"
    where = f"ROM offset {rom.find(data):#x}" + (f", {count} copies" if count > 1 else "")
    return True, f"{what} ({where})"


def check_gift(save_data, receiver_rom, sender_rom):
    """Return a list of (passed, description) for the received gift."""
    _, layout = gen3save.game_layout(receiver_rom)
    try:
        block = gen3save.Save(save_data).saveblock1()
    except ValueError as e:
        return [(False, f"receiver save: {e}")]
    card_crc, card, script_crc, script = gen3save.mystery_gift_data(block, layout)
    with open(sender_rom, "rb") as f:
        rom = f.read()

    results = []
    computed = gen3save.crc16(card)
    results.append((card_crc == computed,
                    f"WONDER CARD CRC16: saved {card_crc:#06x}, computed {computed:#06x}"))
    results.append(held_by(rom, card, f"WONDER CARD (flag id {card[0] | card[1] << 8:#06x}) is the sender's"))

    computed = gen3save.crc16(script)
    results.append((script_crc == computed,
                    f"RAM script CRC16: saved {script_crc:#06x}, computed {computed:#06x}"))
    header_ok = script[0] == gen3save.RAM_SCRIPT_MAGIC and script[1:4] == b"\xff\xff\xff"
    results.append((header_ok, f"RAM script header (magic, map, object): {script[:4].hex()}"))
    # The game keeps the 995 bytes it received. A sender may send its script
    # zero padded to that length or, like the original ROMs, the bytes that
    # follow it in its image; either way the script itself is what the save
    # holds up to its trailing zeros.
    body = script[4:4 + gen3save.RAM_SCRIPT_LENGTH].rstrip(b"\0")
    results.append(held_by(rom, body, f"RAM script body ({len(body)} bytes before the zero padding) is the sender's"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sender", required=True, help="sender ROM")
    parser.add_argument("--receiver", required=True, help="receiving game ROM")
    parser.add_argument("--save", required=True, help="receiving game save to start from")
    parser.add_argument("--input", required=True, help="receiver input script")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--expect-card", action="store_true",
                        help="fail unless the receiver saved the sender's card and script")
    parser.add_argument("--sender-input", help="sender input script (default: no input)")
    viewer.add_options(parser)
    args = parser.parse_args()
    viewer.check_options(parser, args)

    game, _ = gen3save.game_layout(args.receiver)
    os.makedirs(args.out, exist_ok=True)
    sender = host.Core(args.sender)
    receiver = host.Core(args.receiver)
    window = None
    try:
        receiver.load_save(args.save)
        link = host.Link([sender, receiver])
        sender_script = host.InputScript(args.sender_input, "sender_") if args.sender_input else None
        if args.watch:
            window = viewer.Viewer([sender, receiver], f"Sender | Pokemon {game}", args.fast)
        host.run([sender, receiver], [sender_script, host.InputScript(args.input)], args.out,
                 window and window.show)
        sender.write_png(os.path.join(args.out, "sender_end.png"))
        receiver.write_png(os.path.join(args.out, "receiver_end.png"))
        save_data = receiver.read_save(SAVE_SIZE)
    finally:
        if window:
            window.close()
        sender.close()
        receiver.close()

    out_save = os.path.join(args.out, "receiver.sav")
    with open(out_save, "wb") as f:
        f.write(save_data)
    print(f"{game}: {link.packets[0]} packets sender to receiver, "
          f"{link.packets[1]} receiver to sender")
    print(f"receiver save and screenshots in {args.out}")

    results = check_gift(save_data, args.receiver, args.sender)
    for passed, text in results:
        print(("PASS " if passed else "FAIL ") + text)
    if not args.expect_card:
        received = all(passed for passed, _ in results)
        print("outcome: the receiver " + ("saved" if received else "did not save") + " the sender's gift")
        return 0
    if all(passed for passed, _ in results):
        print("PASS: the receiver saved the sender's WONDER CARD and RAM script")
        return 0
    print("FAIL: the receiver did not save the sender's gift")
    return 1


if __name__ == "__main__":
    sys.exit(main())
