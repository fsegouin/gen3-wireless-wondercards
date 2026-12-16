"""Collecting a card's gift in an emulated game, through the link test rig
(linkrig/, used as a library): put the card in a Mystery Gift enabled save,
talk to the deliveryman, save, and read what the game saved. Also the rig's
PKHeX legality check (linkrig/legality.sh), when it is set up.

Everything is written under the output folder the caller gives."""

import contextlib
import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RIG = REPO / 'linkrig'
LEGALITY = RIG / 'legality.sh'
SAVES = REPO / 'cardmaker' / 'build' / 'saves'
GAMES = ('firered', 'firered_rev1', 'leafgreen', 'leafgreen_rev1', 'emerald')
# The PC (struct PokemonStorage): sectors 5 to 13 of a save slot, which
# start with the current box (u32), then 14 boxes of 30 box Pokemon.
STORAGE_SECTORS = range(5, 14)
BOX_MON_SIZE = 80
BOXES, BOX_SLOTS = 14, 30

_rig_loaded = False


class RigMissing(RuntimeError):
    pass


def modules():
    """Import the rig's modules: gen3save, host, pickup."""
    global _rig_loaded
    if not _rig_loaded:
        if not (RIG / 'pickup.py').exists():
            raise RigMissing(f'the link test rig is not at {RIG}')
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(RIG))
        _rig_loaded = True
    import gen3save
    import host
    import pickup
    return gen3save, host, pickup


def rom_path(game):
    path = RIG / 'roms' / f'{game}.gba'
    if not path.exists():
        raise RigMissing(f'{path} is missing: see linkrig/README.md, "Setup"')
    return path


def build_folder(game):
    """The .wc3 build folder (as under wc3/) that a rig game takes."""
    _, _, pickup = modules()
    return 'English/' + pickup.rom_info(str(rom_path(game)))[3]


def base_save(game):
    """A Mystery Gift enabled save for a game, made once by the rig's
    make_save from a blank boot and kept under cardmaker/build/saves."""
    path = SAVES / f'{game}_mg.sav'
    if not path.exists():
        modules()
        import make_save
        new_save = 'emerald_new_save.txt' if game == 'emerald' else 'firered_new_save.txt'
        with _quiet():
            save = make_save.create(str(rom_path(game)), str(RIG / 'inputs' / new_save), str(SAVES / f'{game}-shots'))
        path.write_bytes(save.data)
    return path.read_bytes()


def storage(save):
    """The PC's bytes (struct PokemonStorage) in a rig Save."""
    gen3save, _, _ = modules()
    return b''.join(bytes(save.data[save.sectors[i]:save.sectors[i] + gen3save.SECTOR_DATA_SIZE])
                    for i in STORAGE_SECTORS)


def _decoded(raw):
    """The rig's decoding of a Pokemon, with its bytes under 'raw'."""
    gen3save, _, _ = modules()
    mon = gen3save.decode_pokemon(raw.ljust(gen3save.POKEMON_SIZE, b'\0'))
    mon['raw'] = raw
    return mon


def party_pokemon(save, layout):
    """The decoded party Pokemon of a rig Save."""
    gen3save, _, _ = modules()
    block = save.saveblock1()
    size = gen3save.POKEMON_SIZE
    return [_decoded(block[layout['party'] + i * size:layout['party'] + (i + 1) * size])
            for i in range(min(block[layout['party_count']], gen3save.PARTY_SIZE))]


def pc_pokemon(save):
    """[(box, slot, decoded Pokemon)] for each filled PC slot, both from 1."""
    data = storage(save)
    found = []
    for box in range(BOXES):
        for slot in range(BOX_SLOTS):
            at = 4 + (box * BOX_SLOTS + slot) * BOX_MON_SIZE
            raw = data[at:at + BOX_MON_SIZE]
            if any(raw[:8]):
                found.append((box + 1, slot + 1, _decoded(raw)))
    return found


def fill_party(save, layout, mon):
    """Fill the party's six slots with the 100-byte Pokemon `mon`."""
    gen3save, _, _ = modules()
    block = bytearray(save.saveblock1())
    block[layout['party_count']] = gen3save.PARTY_SIZE
    for i in range(gen3save.PARTY_SIZE):
        at = layout['party'] + i * gen3save.POKEMON_SIZE
        block[at:at + gen3save.POKEMON_SIZE] = mon
    save.write_saveblock1(bytes(block))


@dataclass
class Pickup:
    game: str
    code: str               # the ROM's game code
    layout: dict            # gen3save's offsets for the game
    out: Path
    save_path: Path
    before: object          # gen3save.Save as the game started
    after: object           # gen3save.Save as the game saved it
    party_before: list
    party_after: list
    pc_before: list
    pc_after: list
    flag_before: bool
    flag_after: bool
    saved: bool             # the game saved (its counter went up)

    def received(self):
        """[(where, decoded Pokemon)] the game added to the party or the PC."""
        new = [(f'party {i + 1}', mon) for i, mon in enumerate(self.party_after)
               if i >= len(self.party_before)]
        before = {(box, slot) for box, slot, _ in self.pc_before}
        new += [(f'box {box} slot {slot}', mon) for box, slot, mon in self.pc_after
                if (box, slot) not in before]
        return new


def collect(game, wc3, out, choice=None, wait=0, party=None, start=None, shots_after=()):
    """Collect the gift of a card (.wc3 bytes; None keeps the card already in
    `start`) in a rig game, and return a Pickup. choice: the gift to say YES
    to on a card that offers several (from 1). wait: frames before talking,
    which changes the random numbers. party: a 100-byte Pokemon to fill the
    party with first. start: the save bytes to start from (default the rig's
    Mystery Gift enabled save). shots_after: input script lines to play after
    the gift (before saving), for screenshots."""
    gen3save, host, pickup = modules()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rom = rom_path(game)
    code, _, layout, _ = pickup.rom_info(str(rom))
    family = layout['family']
    save = gen3save.Save(start if start is not None else base_save(game))
    if wc3 is not None:
        gen3save.receive_wc3(save, layout, wc3)
    if party is not None:
        fill_party(save, layout, party)
    gen3save.set_continue_warp(save, layout, *pickup.DELIVERYMAN[family])
    before = gen3save.Save(save.data)
    start_path = out / 'start.sav'
    start_path.write_bytes(before.data)

    lines = pickup.compose_input(str(RIG / 'inputs' / f'{family}_pickup.txt'), choice, wait)
    if shots_after:
        at = next(i for i, line in enumerate(lines) if line.startswith('shot after_gift'))
        lines = lines[:at + 1] + list(shots_after) + lines[at + 1:]
    played = out / 'input.txt'
    played.write_text('\n'.join(lines) + '\n')
    with _quiet():
        core = host.Core(str(rom))
    try:
        core.load_save(str(start_path))
        host.run([core], [host.InputScript(str(played))], str(out))
        data = core.read_save(pickup.SAVE_SIZE)
    finally:
        core.close()
    save_path = out / 'picked_up.sav'
    save_path.write_bytes(data)
    after = gen3save.Save(data)
    done = layout['mystery_gift_done']
    return Pickup(game=game, code=code, layout=layout, out=out, save_path=save_path, before=before, after=after,
                  party_before=party_pokemon(before, layout),
                  party_after=party_pokemon(after, layout),
                  pc_before=pc_pokemon(before), pc_after=pc_pokemon(after),
                  flag_before=gen3save.flag_is_set(before.saveblock1(), layout, done),
                  flag_after=gen3save.flag_is_set(after.saveblock1(), layout, done),
                  saved=after.counter() > before.counter())


@contextlib.contextmanager
def _quiet():
    """Silence what the emulator core prints when it loads a ROM: the C
    library's output goes to file descriptor 1, below Python's sys.stdout."""
    sys.stdout.flush()
    saved = os.dup(1)
    with open(os.devnull, 'w') as devnull:
        os.dup2(devnull.fileno(), 1)
    try:
        yield
    finally:
        ctypes.CDLL(None).fflush(None)
        os.dup2(saved, 1)
        os.close(saved)


class LegalityError(RuntimeError):
    pass


class LegalityMissing(LegalityError):
    """The PKHeX check is not set up."""


SETUP_HINT = 'set it up once with linkrig/setup_legality.sh'


def legality(paths, game=None):
    """PKHeX's verdicts from linkrig/legality.sh --json: a list with one entry
    per file (path, kind, game, pokemon: [{where, legal, encounter, problems,
    ...}]). Raises LegalityMissing when the check is not set up."""
    if not LEGALITY.exists():
        raise LegalityMissing(f'{LEGALITY} is missing')
    command = [str(LEGALITY), '--json']
    if game is not None:
        command += ['--game', 'firered' if game.startswith('firered') else
                    'leafgreen' if game.startswith('leafgreen') else 'emerald']
    run = subprocess.run(command + [str(p) for p in paths], capture_output=True, text=True)
    if run.returncode not in (0, 1):
        message = run.stderr.strip() or f'legality.sh exited with {run.returncode}'
        raise (LegalityMissing if 'not set up' in message else LegalityError)(message)
    return json.loads(run.stdout)


def verdict_for(report, where):
    """The legality entry for the Pokemon at `where` ('party 2', 'box 1 slot
    1') in a one-file report, or None."""
    for mon in report[0]['pokemon']:
        if mon['where'].lower() == where.lower():
            return mon
    return None


def player(save_bytes):
    """(trainer id, secret id, name, gender) of the save's player."""
    gen3save, _, _ = modules()
    block2 = gen3save.Save(save_bytes).saveblock2()
    ids, = struct.unpack_from('<I', block2, gen3save.PLAYER_TRAINER_ID)
    return ids & 0xFFFF, ids >> 16, gen3save.player_name(block2), gen3save.player_gender(block2)


def environment_problem():
    """None when the rig can run here, else what is missing."""
    try:
        modules()
        for game in GAMES:
            rom_path(game)
    except (RigMissing, ImportError, OSError) as error:
        return str(error)
    return None


def clean(path):
    """Remove an output folder of an earlier run."""
    if os.path.isdir(path):
        shutil.rmtree(path)
