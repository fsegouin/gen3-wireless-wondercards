#!/bin/sh
# Collect a WONDER CARD's gift in game: create the game's Mystery Gift enabled
# save from a blank boot, give it the card, talk to the deliveryman on 2F of a
# Pokemon Center, save, and check what the game saved against cards.json.
#
# usage: ./pickup.sh [--out DIR] [--wait FRAMES] [--sender-input SCRIPT]
#                   [--legality] [--watch [--fast]] GAME CARD [SENDER_ROM]
#   GAME        firered, firered_rev1, leafgreen, leafgreen_rev1, emerald or
#               emerald_jp (Japanese Emerald, a dump you supply: README.md)
#   CARD        a card entry in cards.json
#   SENDER_ROM  receive the card from this sender over the Wireless Adapter
#               first (it must deliver), instead of putting the entry's .wc3
#               in the save
#   --wait      wait FRAMES frames before talking to the deliveryman, which
#               changes what the game's random number generator gives
#   --sender-input  the sender plays SCRIPT (same format as the receiver's
#               input scripts); without it, it gets no input
#   --legality  also check every Pokemon in the final save with PKHeX's
#               legality analysis (needs setup_legality.sh)
#   --watch     show the games in a live window as they play (needs ffplay,
#               which comes with ffmpeg), at the GBA's speed; with --fast, as
#               fast as the emulators go. Creating the save is not shown.
# Everything goes to DIR (default out/pickup/GAME/CARD/) and nothing is
# written elsewhere; exits non-zero unless the gift checks out.
set -e

usage() { sed -n '6,24p' "$0" >&2; exit 2; }
out=
wait=0
sender=
sender_input=
legality=
watch=
fast=
while [ $# -gt 0 ]; do
    case "$1" in
        --out) [ $# -ge 2 ] || usage; mkdir -p "$2"; out=$(cd "$2" && pwd); shift 2 ;;
        --wait) [ $# -ge 2 ] || usage; wait=$2; shift 2 ;;
        --sender-input)
            [ $# -ge 2 ] || usage
            [ -f "$2" ] || { echo "no input script at $2" >&2; exit 2; }
            sender_input=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); shift 2 ;;
        --legality) legality=--legality; shift ;;
        --watch) watch=--watch; shift ;;
        --fast) fast=--fast; shift ;;
        *) break ;;
    esac
done
if [ $# -lt 2 ] || [ $# -gt 3 ]; then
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
if [ $# -eq 3 ]; then
    [ -f "$3" ] || { echo "no sender ROM at $3" >&2; exit 2; }
    sender=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
elif [ -n "$sender_input" ]; then
    echo "--sender-input needs a SENDER_ROM" >&2
    exit 2
fi
cd "$(dirname "$0")"

case "$1" in
    firered|firered_rev1|leafgreen|leafgreen_rev1) inputs=firered ;;
    emerald) inputs=emerald ;;
    emerald_jp) inputs=emerald_jp ;;
    *) echo "unknown game: $1" >&2; exit 2 ;;
esac
game=$1
./check_rom.sh "$game"
card=$2
out=${out:-out/pickup/$game/$card}

mkdir -p "$out"
python3 make_save.py "roms/$game.gba" "inputs/${inputs}_new_save.txt" "$out/mg.sav" "$out/new_save"
if [ -n "$sender" ]; then
    python3 scenario.py --sender "$sender" --receiver "roms/$game.gba" \
        --save "$out/mg.sav" --input "inputs/${inputs}_wireless_card.txt" \
        --out "$out/wireless" --expect-card ${sender_input:+--sender-input "$sender_input"} $watch $fast
    python3 pickup.py --receiver "roms/$game.gba" --save "$out/wireless/receiver.sav" \
        --card "$card" --keep-card --wait "$wait" --out "$out" $legality $watch $fast
else
    python3 pickup.py --receiver "roms/$game.gba" --save "$out/mg.sav" \
        --card "$card" --wait "$wait" --out "$out" $legality $watch $fast
fi
