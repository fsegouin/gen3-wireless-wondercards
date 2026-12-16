"""Run the sender against Japanese Emerald over the emulated wireless link, on
every path of the protocol, and check what the games saved.

usage: python3 link_jp.py --sender ROM --out DIR [PATH ...]

PATH is one or more of (default all, in this order):
  receive    a new Japanese game receives the sender's first JAPAN event
             (inputs/sender_japanese.txt) and saves it intact (scenario.py
             --expect-card); then the deliveryman hands over its Pokemon,
             checked against cards.json's negai-boshi-jirachi and by PKHeX
  held       the game that received it asks again: it says it already has
             the card and keeps its save as it was
  decline    a game holding another card (cards.json's wishmkr-jirachi, the
             Japanese .wc3) refuses to throw it away: the game says the
             communication was canceled and keeps its card
  english    English Emerald does not find the sender in Japanese mode
  japanese   Japanese Emerald does not find the sender in English mode
             (inputs/sender_english.txt)

Each path's saves, screenshots (the receiver's and the sender's, sender_*)
and output go to DIR/PATH. Exits 0 when every path checks out.
"""

import argparse
import json
import os
import re
import subprocess
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402
import make_save  # noqa: E402
import pickup  # noqa: E402

RIG = host.RIG_DIR
INPUTS = os.path.join(RIG, "inputs")
ROMS = os.path.join(RIG, "roms")
PATHS = ["receive", "held", "decline", "english", "japanese"]
PACKETS = re.compile(r"(\d+) packets sender to receiver, (\d+) receiver to sender")


def run(args):
    """Run a rig script; return (exit status, output)."""
    done = subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=RIG)
    return done.returncode, done.stdout + done.stderr


def new_save(rom, prefix, out):
    """A new game's save with Mystery Gift enabled, made once per game."""
    path = os.path.join(out, f"{prefix}_mg.sav")
    if not os.path.exists(path):
        save = make_save.create(rom, os.path.join(INPUTS, f"{prefix}_new_save.txt"),
                                os.path.join(out, f"{prefix}_new_save"))
        with open(path, "wb") as f:
            f.write(save.data)
    return path


def session(sender, sender_input, rom, save, script, out, expect_card=False):
    """One linked session (scenario.py); returns (exit status, output,
    (packets sender to receiver, receiver to sender), the receiver's save)."""
    args = ["scenario.py", "--sender", sender, "--receiver", rom, "--save", save,
            "--input", os.path.join(INPUTS, script), "--out", out,
            "--sender-input", os.path.join(INPUTS, sender_input)]
    status, output = run(args + (["--expect-card"] if expect_card else []))
    found = PACKETS.search(output)
    packets = tuple(map(int, found.groups())) if found else None
    with open(os.path.join(out, "receiver.sav"), "rb") as f:
        return status, output, packets, f.read()


def card_of(data, layout):
    """(card, RAM script) saved, or None when the save holds no valid card."""
    card_crc, card, script_crc, script = gen3save.mystery_gift_data(gen3save.Save(data).saveblock1(), layout)
    if not any(card) or card_crc != gen3save.crc16(card) or script_crc != gen3save.crc16(script):
        return None
    return bytes(card), bytes(script)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sender", required=True, help="sender ROM")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("paths", nargs="*", metavar="PATH", help=" ".join(PATHS) + " (default all)")
    args = parser.parse_args()
    unknown = [path for path in args.paths if path not in PATHS]
    if unknown:
        parser.error(f"unknown path {unknown[0]!r}: choose from {', '.join(PATHS)}")
    args.paths = args.paths or PATHS
    sender = os.path.abspath(args.sender)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    jp_rom, en_rom = os.path.join(ROMS, "emerald_jp.gba"), os.path.join(ROMS, "emerald.gba")
    if subprocess.run([os.path.join(RIG, "check_rom.sh"), "emerald_jp"]).returncode != 0:
        return 2
    _, jp_layout = gen3save.game_layout(jp_rom)
    with open(pickup.CARDS_FILE, encoding="utf-8") as f:
        cards = json.load(f)
    results = []

    def note(path, passed, text):
        results.append((passed, f"{path}: {text}"))

    received = None
    if "receive" in args.paths or "held" in args.paths:
        where = os.path.join(out, "receive")
        os.makedirs(where, exist_ok=True)
        status, output, packets, received = session(sender, "sender_japanese.txt", jp_rom,
                                                    new_save(jp_rom, "emerald_jp", out),
                                                    "emerald_jp_wireless_card.txt", where, expect_card=True)
        note("receive", status == 0, f"the game saved the sender's card and RAM script intact ({packets})"
             if status == 0 else "the game did not save the sender's card:\n" + output)
        if status == 0 and "receive" in args.paths:
            status, output = run(["pickup.py", "--receiver", jp_rom, "--save", os.path.join(where, "receiver.sav"),
                                  "--card", "negai-boshi-jirachi", "--keep-card", "--legality",
                                  "--out", os.path.join(where, "pickup")])
            got = re.search(r"^PASS PKHeX: .*$", output, re.M)
            note("receive", status == 0, "the deliveryman handed over the Pokemon cards.json describes; "
                 + (got.group(0)[5:] if got else "") if status == 0 else "the pick-up failed:\n" + output)

    if "held" in args.paths and received is not None:
        where = os.path.join(out, "held")
        os.makedirs(where, exist_ok=True)
        start = os.path.join(out, "receive", "receiver.sav")
        before = card_of(received, jp_layout)
        status, output, packets, after = session(sender, "sender_japanese.txt", jp_rom, start,
                                                 "emerald_jp_wireless_card_held.txt", where)
        note("held", status == 0 and packets and packets[1] > 0,
             f"the game found the sender and talked to it ({packets})")
        note("held", gen3save.Save(after).counter() == gen3save.Save(received).counter()
             and before is not None and card_of(after, jp_layout) == before,
             "the game did not save again and still holds the card")

    if "decline" in args.paths:
        where = os.path.join(out, "decline")
        os.makedirs(where, exist_ok=True)
        entry = cards["wishmkr-jirachi"]
        with open(new_save(jp_rom, "emerald_jp", out), "rb") as f:
            save = gen3save.Save(f.read())
        folder = pickup.rom_info(jp_rom)[3]
        with open(pickup.find_wc3(folder, entry["wc3"], jp_layout["language"]), "rb") as f:
            gen3save.receive_wc3(save, jp_layout, f.read())
        start = os.path.join(where, "other_card.sav")
        with open(start, "wb") as f:
            f.write(save.data)
        before = card_of(save.data, jp_layout)
        status, output, packets, after = session(sender, "sender_japanese.txt", jp_rom, start,
                                                 "emerald_jp_wireless_card_decline.txt", where)
        note("decline", status == 0 and packets and packets[1] > 0,
             f"the game found the sender and talked to it ({packets})")
        note("decline", gen3save.Save(after).counter() == save.counter() and card_of(after, jp_layout) == before,
             "the game did not save and still holds its own card")

    for path, rom, prefix, sender_input in (("english", en_rom, "emerald", "sender_japanese.txt"),
                                            ("japanese", jp_rom, "emerald_jp", "sender_english.txt")):
        if path not in args.paths:
            continue
        where = os.path.join(out, path)
        os.makedirs(where, exist_ok=True)
        _, layout = gen3save.game_layout(rom)
        status, output, packets, after = session(sender, sender_input, rom, new_save(rom, prefix, out),
                                                 f"{prefix}_wireless_card.txt", where)
        note(path, status == 0 and packets is not None and packets[0] > 0 and packets[1] == 0,
             f"the game heard the sender and never answered it ({packets})")
        note(path, card_of(after, layout) is None, "the game saved no card")

    for passed, text in results:
        print(("PASS " if passed else "FAIL ") + text)
    if results and all(passed for passed, _ in results):
        print("PASS: every Japanese link path checks out")
        return 0
    print("FAIL: a Japanese link path did not check out")
    return 1


if __name__ == "__main__":
    sys.exit(main())
