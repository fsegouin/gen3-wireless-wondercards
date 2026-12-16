#!/bin/sh
# Build the emulator core and obtain the receiving game ROMs.
#
# usage: ./setup.sh AGBCC_SRC [POKEFIRERED_CHECKOUT]
#
# AGBCC_SRC is a built agbcc source tree (the directory holding its
# install.sh). POKEFIRERED_CHECKOUT is an existing pret/pokefirered checkout:
# if it holds a built pokefirered.gba matching its firered.sha1, that ROM is
# copied and nothing in the checkout is touched. Otherwise FireRed is built in
# third_party/. FireRed revision 1, LeafGreen revisions 0 and 1 and Emerald
# are always built in third_party/.
set -e

GPSP_REPO=https://github.com/davidgfnet/gpsp.git
GPSP_COMMIT=602512d7c687acb84cd56265cbcf2d7b7c75fb37
FIRERED_REPO=https://github.com/pret/pokefirered.git
FIRERED_COMMIT=ce6406d8c2eaf46d543c8a2606de0c3cb1951982
EMERALD_REPO=https://github.com/pret/pokeemerald.git
EMERALD_COMMIT=6794a61d4d2d1efdc5a8002bd0fd05ac2a06f516

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
    sed -n '4,11p' "$0" >&2
    exit 2
fi
agbcc_src=$(cd "$1" && pwd)
firered_checkout=
if [ $# -eq 2 ]; then
    firered_checkout=$(cd "$2" && pwd)
fi

cd "$(dirname "$0")"
rig=$(pwd)
jobs=$(sysctl -n hw.ncpu)
mkdir -p third_party roms

# Clone REPO at COMMIT into third_party/NAME, once; fetch COMMIT when an
# earlier clone lacks it.
checkout() {
    if [ ! -d "third_party/$1" ]; then
        git clone "$2" "third_party/$1"
    fi
    git -C "third_party/$1" cat-file -e "$3^{commit}" 2>/dev/null || git -C "third_party/$1" fetch --quiet origin "$3"
    git -C "third_party/$1" checkout --quiet "$3"
}

# Print "yes" if ROM's SHA-1 is the one in SHA1_FILE.
rom_matches() {
    expected=$(cut -d ' ' -f 1 "$2")
    actual=$(shasum -a 1 "$1" | cut -d ' ' -f 1)
    [ "$expected" = "$actual" ] && echo yes || true
}

# Install agbcc and build the tools of the pret decompilation in third_party/NAME.
prepare_pret() {
    (cd "$agbcc_src" && ./install.sh "$rig/third_party/$1")
    make -C "third_party/$1" tools -j"$jobs"
}

# Build make target TARGET of third_party/NAME, check ROM against SHA1_FILE
# and copy it to roms/DEST.gba.
build_rom() {
    make -C "third_party/$1" $2 -j"$jobs"
    if [ "$(rom_matches "third_party/$1/$3" "third_party/$1/$4")" != yes ]; then
        echo "third_party/$1/$3 does not match $4" >&2
        exit 1
    fi
    cp "third_party/$1/$3" "roms/$5.gba"
}

echo "== gpSP libretro core"
checkout gpsp "$GPSP_REPO" "$GPSP_COMMIT"
make -C third_party/gpsp -j"$jobs"

echo "== FireRed and LeafGreen"
checkout pokefirered "$FIRERED_REPO" "$FIRERED_COMMIT"
prepare_pret pokefirered
if [ -n "$firered_checkout" ] && [ -f "$firered_checkout/pokefirered.gba" ] &&
   [ "$(rom_matches "$firered_checkout/pokefirered.gba" "$firered_checkout/firered.sha1")" = yes ]; then
    cp "$firered_checkout/pokefirered.gba" roms/firered.gba
else
    build_rom pokefirered firered pokefirered.gba firered.sha1 firered
fi
build_rom pokefirered firered_rev1 pokefirered_rev1.gba firered_rev1.sha1 firered_rev1
build_rom pokefirered leafgreen pokeleafgreen.gba leafgreen.sha1 leafgreen
build_rom pokefirered leafgreen_rev1 pokeleafgreen_rev1.gba leafgreen_rev1.sha1 leafgreen_rev1

echo "== Emerald"
checkout pokeemerald "$EMERALD_REPO" "$EMERALD_COMMIT"
prepare_pret pokeemerald
build_rom pokeemerald "" pokeemerald.gba rom.sha1 emerald

echo "== ROMs you supply (user_roms.sha1)"
while read -r sha1 path; do
    if [ -f "$path" ]; then
        ./check_rom.sh "$(basename "$path" .gba)"
    else
        echo "$path: not there (optional; see README.md)"
    fi
done < user_roms.sha1

shasum -a 1 roms/*.gba
