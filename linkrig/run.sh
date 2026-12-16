#!/bin/sh
# Run a scenario end to end: create the receiving game's Mystery Gift enabled
# save from a blank boot, then link it to the sender and check the result.
#
# usage: ./run.sh [--out DIR] [--sender-input SCRIPT] [--watch [--fast]]
#                 SCENARIO SENDER_ROM
#   firered, firered_rev1, leafgreen, leafgreen_rev1
#             the sender must deliver its WONDER CARD and RAM script to that
#             build; exits non-zero unless the saved gift checks out
#   emerald, emerald_jp
#             records what English or Japanese Emerald does with the sender
#             (screenshots and the gift check); exits non-zero only on a rig
#             error. emerald_jp is a dump you supply (README.md)
# With --out, the save, every screenshot and the receiver's save go to DIR and
# nothing is written elsewhere, so runs with different directories can run at
# the same time. Without it they go to saves/SCENARIO_mg.sav, out/SCENARIO/ and
# out/<new save script>/. With --sender-input, the sender plays SCRIPT (same
# format as the receiver's input scripts); without it, it gets no input.
# With --watch, a live window shows both games as they play (needs ffplay,
# which comes with ffmpeg), at the GBA's speed; with --fast, as fast as the
# emulators go. Creating the save is not shown.
set -e

usage() { sed -n '5,21p' "$0" >&2; exit 2; }
out=
sender_input=
watch=
fast=
while [ $# -gt 0 ]; do
    case "$1" in
        --out) [ $# -ge 2 ] || usage; mkdir -p "$2"; out=$(cd "$2" && pwd); shift 2 ;;
        --sender-input)
            [ $# -ge 2 ] || usage
            [ -f "$2" ] || { echo "no input script at $2" >&2; exit 2; }
            sender_input=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); shift 2 ;;
        --watch) watch=--watch; shift ;;
        --fast) fast=--fast; shift ;;
        *) break ;;
    esac
done
if [ $# -ne 2 ]; then
    usage
fi
if [ -n "$fast" ] && [ -z "$watch" ]; then
    echo "--fast goes with --watch" >&2
    exit 2
fi
if [ -n "$watch" ] && ! command -v ffplay >/dev/null; then
    echo "--watch needs ffplay, which comes with ffmpeg: brew install ffmpeg" >&2
    exit 2
fi
[ -f "$2" ] || { echo "no sender ROM at $2" >&2; exit 2; }
sender=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
cd "$(dirname "$0")"

# FireRed and LeafGreen of every revision play the same menus, so they share
# the FireRed input scripts.
case "$1" in
    firered|firered_rev1|leafgreen|leafgreen_rev1) inputs=firered; expect=--expect-card ;;
    emerald) inputs=emerald; expect= ;;
    emerald_jp) inputs=emerald_jp; expect= ;;
    *) echo "unknown scenario: $1" >&2; exit 2 ;;
esac
game=$1
./check_rom.sh "$game"

if [ -n "$out" ]; then
    save=$out/mg.sav
    python3 make_save.py "roms/$game.gba" "inputs/${inputs}_new_save.txt" "$save" "$out/new_save"
else
    save=saves/${game}_mg.sav
    out=out/$game
    python3 make_save.py "roms/$game.gba" "inputs/${inputs}_new_save.txt" "$save"
fi
python3 scenario.py --sender "$sender" --receiver "roms/$game.gba" \
    --save "$save" --input "inputs/${inputs}_wireless_card.txt" \
    --out "$out" $expect ${sender_input:+--sender-input "$sender_input"} $watch $fast
