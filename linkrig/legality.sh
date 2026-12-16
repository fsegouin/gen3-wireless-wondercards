#!/bin/sh
# Check the Pokemon in Generation III saves and .pk3 files with PKHeX's
# legality analysis. Works from any directory; set up once with
# setup_legality.sh.
#
# usage: legality.sh [--game firered|leafgreen|emerald] [--json] PATH...
#   PATH    a save (.sav), a .pk3 file, or a folder searched for both
#   --game  the save's game: FireRed and LeafGreen saves look alike, so
#           without it a FireRed or LeafGreen save is checked as FireRed
#   --json  print one JSON document instead of the readable verdicts
# Exits 0 when every Pokemon is legal, 1 when one is not, 2 when an input
# cannot be read.
rig=$(cd "$(dirname "$0")" && pwd)
program=$rig/third_party/legality/bin/Release/net10.0/Legality.dll
if [ ! -x "$rig/third_party/dotnet/dotnet" ] || [ ! -f "$program" ]; then
    echo "the legality check is not set up: run $rig/setup_legality.sh" >&2
    exit 2
fi
export DOTNET_ROOT="$rig/third_party/dotnet"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
exec "$rig/third_party/dotnet/dotnet" "$program" "$@"
