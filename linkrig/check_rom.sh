#!/bin/sh
# Check a ROM the user supplies (one listed in user_roms.sha1) before a run.
#
# usage: ./check_rom.sh GAME
#   GAME  the ROM's name in roms/, e.g. emerald_jp
# Exits 0 when roms/GAME.gba is there and its SHA-1 is the listed one, 1
# otherwise, saying what to do; exits 0 for a ROM setup.sh builds.
cd "$(dirname "$0")"
line=$(grep "  roms/$1.gba\$" user_roms.sha1)
if [ -z "$line" ]; then
    exit 0
fi
if [ ! -f "roms/$1.gba" ]; then
    echo "roms/$1.gba is missing: copy your own dump of the game there (see README.md, \"Japanese Emerald\")" >&2
    exit 1
fi
if ! echo "$line" | shasum -a 1 -c - >/dev/null 2>&1; then
    echo "roms/$1.gba is not the expected dump: its SHA-1 must be $(echo "$line" | cut -d ' ' -f 1)" >&2
    exit 1
fi
