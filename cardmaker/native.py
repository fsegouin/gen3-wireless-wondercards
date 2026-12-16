"""Assembling the gift routine with the arm-none-eabi binutils."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

ASM_DIR = Path(__file__).resolve().parent / 'asm'
BUILD_DIR = Path(__file__).resolve().parent / 'build'

# The routine's optional parts (asm/giftmon.s); the builder sets each to 0 or 1.
FEATURES = (
    'F_RANDOM_GIFT', 'F_CHOOSE', 'F_EXACT', 'F_CALLS', 'F_OT_PLAYER', 'F_OT_RANDOM', 'F_GAME', 'F_CHANNEL',
    'F_CXD', 'F_GBA', 'F_GAMECUBE', 'F_SEED32', 'F_BERRY_FIX', 'F_MYSTRY', 'F_PID_ANTI_ADD',
    'F_PID_ANTI_XOR', 'F_PID_SHINY', 'F_PID_LOW_FIRST', 'F_PID_DAYCARE', 'F_POST_BIT7_INVERTED', 'F_POST_DIV3',
    'F_POST_BIT3', 'F_POST_BIT15', 'F_VALUE_PICK', 'F_VALUE_BY_REGISTER', 'F_MOVES', 'F_FIXED', 'F_TABLE',
    'F_MAIL',
)
# The ROM addresses the routine calls or reads (roms.mjs).
SYMBOLS = (
    'RANDOM', 'CREATE_MON', 'SET_MON_DATA', 'SET_MON_MOVE_SLOT', 'CALCULATE_STATS', 'SEND_MON_TO_PC',
    'SPECIES_TO_NATIONAL', 'GET_SET_POKEDEX_FLAG', 'PARTY', 'PARTY_COUNT', 'ENEMY_PARTY',
    'SPECIAL_VAR_8004', 'SPECIAL_VAR_RESULT', 'SB1_PTR', 'SB2_PTR',
)


class AssemblyError(Exception):
    pass


_cache = {}


def _run(args, cwd):
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    except FileNotFoundError:
        raise AssemblyError(f'{args[0]} not found: install the ARM GNU toolchain (README.md, "Prerequisites")')
    if result.returncode:
        raise AssemblyError(f'{args[0]} failed:\n{result.stderr.strip()}')
    return result.stdout


def assemble(source, defines, data=''):
    """(bytes, {label: offset}) of asm/<source>, with `defines` as --defsym and
    `data` as data.inc. Identical inputs are assembled once."""
    key = hashlib.sha256(repr((source, sorted(defines.items()), data)).encode()).hexdigest()
    if key in _cache:
        return _cache[key]
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD_DIR, prefix='asm-') as work:
        Path(work, 'data.inc').write_text(data, encoding='ascii')
        args = ['arm-none-eabi-as', '-mcpu=arm7tdmi', '-mthumb', '-I', work]
        for name, value in sorted(defines.items()):
            args += ['--defsym', f'{name}={value}']
        _run(args + ['-o', 'out.o', str(ASM_DIR / source)], work)
        _run(['arm-none-eabi-ld', '-Ttext=0', '-o', 'out.elf', 'out.o'], work)
        _run(['arm-none-eabi-objcopy', '-O', 'binary', 'out.elf', 'out.bin'], work)
        labels = {}
        for line in _run(['arm-none-eabi-nm', 'out.elf'], work).splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[1] in 'tT':
                value, _, name = fields
                labels[name] = int(value, 16)
        result = (Path(work, 'out.bin').read_bytes(), labels)
    _cache[key] = result
    return result
