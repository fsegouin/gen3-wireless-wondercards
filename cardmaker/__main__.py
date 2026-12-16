"""The card maker's command line.

  python3 -m cardmaker build [CARD_OR_FOLDER ...] [--out DIR]
      Build .wc3 files for every build a card is made for, in DIR (default
      cardmaker/build/wc3), from card descriptions (default cardmaker/events).

  python3 -m cardmaker check CARD [--game GAME] [--rolls N] [--choice N|all]
      Build CARD, put it in a save, collect it in the emulated game (the link
      test rig in linkrig/), and print what the game gave with PKHeX's verdict
      and the event it matched. GAME is firered (the default), firered_rev1,
      leafgreen, leafgreen_rev1, emerald or all. N rolls wait a different
      number of frames before talking, so random values differ. On a card
      whose player picks a gift, --choice picks which (from 1; all: each).
      Output goes to cardmaker/build/check/.
"""

import argparse
import string
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from . import builder, description, pk3, rig, script, tables, text  # noqa: E402
from .roms import LANGUAGES, VERSIONS  # noqa: E402

HERE = Path(__file__).resolve().parent
EVENTS = HERE / 'events'
BUILD = HERE / 'build'
ROLL_STEP = 13                  # frames between the waits of two rolls
GENDERS = ('male', 'female')
LANGUAGE_NAMES = {number: name for name, number in LANGUAGES.values()}
GAME_NAMES = {number: name for name, number in VERSIONS.items()}
BALL_NAMES = {number: name for name, number in description.BALLS.items()}
RIBBON_BIT0 = 52            # MON_DATA_CHAMPION_RIBBON (67) is bit 15 of the ribbons word


def build_command(args):
    try:
        cards = builder.load_cards(args.paths or [EVENTS])
        total = 0
        for card in cards:
            built = builder.build_card(card)
            builder.write_card(card, built, args.out)
            largest = max(sum(sizes.values()) for _, _, sizes in built.values())
            print(f'{card.label}: {len(built)} builds, largest script {largest} of {script.RAM_SCRIPT_SIZE} bytes')
            total += len(built)
    except (description.CardError, builder.BuildError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    print(f'wrote {total} .wc3 files under {args.out}')
    return 0


def _name(mon, start, end):
    """A name field of the Pokemon, in its language's character set."""
    return text.decode(mon['raw'][start:end], LANGUAGE_NAMES.get(mon['language']) == 'Japanese')


def describe(mon):
    """Lines describing a received Pokemon."""
    species = tables.BY_INTERNAL.get(mon['species'])
    name = string.capwords(species.name.lower()) if species else f'species {mon["species"]}'
    pid = mon['personality']
    shiny = ((pid >> 16) ^ (pid & 0xFFFF) ^ mon['ot_id'] ^ mon['secret_id']) < 8
    ivs = [(mon['ivs'] >> (5 * i)) & 31 for i in range(6)]
    moves = ', '.join(tables.MOVES.get(m, str(m)) for m in mon['moves'] if m) or 'none'
    item = tables.ITEMS.get(mon['held_item'], ('none',))[0] if mon['held_item'] else 'no item'
    ribbons = [n for n, field in description.RIBBONS.items() if mon['ribbons'] >> (field - RIBBON_BIT0) & 1]
    first = f'{"Egg of " if mon["egg"] else ""}{name} Lv{mon["level"]} "{_name(mon, 8, 18)}"'
    first += ', shiny' if shiny else ''
    first += ', fateful encounter' if mon['fateful'] else ''
    return [
        first,
        f'OT {_name(mon, 0x14, 0x1B)} ({GENDERS[mon["ot_gender"]]}) ID {mon["ot_id"]:05}/{mon["secret_id"]:05}, '
        f'{LANGUAGE_NAMES.get(mon["language"], mon["language"])}, '
        f'from {GAME_NAMES.get(mon["met_game"], mon["met_game"])}, met at {mon["met_location"]} '
        f'level {mon["met_level"]}, {BALL_NAMES.get(mon["ball"], mon["ball"])}',
        f'moves {moves}; {item}; PID {pid:08X}; IVs {"/".join(map(str, ivs))}'
        + (f'; ribbons {", ".join(ribbons)}' if ribbons else ''),
    ]


def verdict_lines(entry):
    if entry is None:
        return ['PKHeX: no verdict for this Pokemon (it was not in the report)']
    lines = [f'PKHeX: {"LEGAL" if entry["legal"] else "NOT LEGAL"}, matched {entry["encounter"]["name"]}']
    lines += [f'  {problem}' for problem in entry['problems']]
    return lines


class Legality:
    """The rig's PKHeX check, or, once it turns out not to be set up, a
    plain "not checked" for every Pokemon after a single warning."""

    def __init__(self):
        self.missing = None

    def check(self, path, game=None):
        """The one-file report for `path`, or None when not checked."""
        if self.missing is None:
            try:
                return rig.legality([path], game)
            except rig.LegalityMissing as error:
                self.missing = str(error)
                print(f'LEGALITY NOT CHECKED ({self.missing}): {rig.SETUP_HINT}. '
                      'Nothing below is known to be legal.')
        return None


def check_command(args):
    problem = rig.environment_problem()
    if problem:
        print(f'error: the link test rig cannot run: {problem}', file=sys.stderr)
        return 1
    try:
        card = description.load(args.card)
        built = builder.build_card(card)
    except (description.CardError, builder.BuildError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    legality = Legality()

    for number, gift in enumerate(card.gifts, 1):
        if gift.exact:
            report = legality.check(gift.exact_path)
            print(f'gift {number}, the file {gift.exact_path.name}:')
            for line in verdict_lines(report[0]['pokemon'][0]) if report else ['PKHeX: not checked']:
                print(f'    {line}')

    games = rig.GAMES if args.game == 'all' else (args.game,)
    choosing = len(card.gifts) > 1 and card.choice == 'player'
    if not choosing:
        choices = [None]
    elif args.choice == 'all':
        choices = list(range(1, len(card.gifts) + 1))
    else:
        choices = [int(args.choice)]
    all_received = True
    for game in games:
        folder = rig.build_folder(game)
        if folder not in built:
            print(f'{game}: the card is not made for {folder}')
            continue
        wc3 = built[folder][1]
        for choice in choices:
            for roll in range(args.rolls):
                tag = game + (f', gift {choice}' if choice else '') + (f', roll {roll + 1}' if args.rolls > 1 else '')
                out = BUILD / 'check' / Path(args.card).stem / game / f'gift-{choice or 0}-roll-{roll + 1}'
                rig.clean(out)
                result = rig.collect(game, wc3, out, choice=choice, wait=roll * ROLL_STEP)
                received = result.received()
                if not received:
                    all_received = False
                    print(f'{tag}: received NOTHING (screenshots in {out})')
                    continue
                report = legality.check(result.save_path, game)
                for where, mon in received:
                    first, *rest = describe(mon)
                    print(f'{tag}: {where}: {first}')
                    for line in rest:
                        print(f'    {line}')
                    exact = next((g for g in card.gifts if g.exact and g.species.internal == mon['species']), None)
                    if exact is not None:
                        same = mon['raw'][:pk3.BOX_SIZE] == exact.exact
                        print(f'    {"the same 80 bytes as" if same else "DIFFERENT from"} {exact.exact_path.name}')
                    lines = verdict_lines(rig.verdict_for(report, where)) if report else ['PKHeX: not checked']
                    for line in lines:
                        print(f'    {line}')
    return 0 if all_received else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python3 -m cardmaker', description='Wonder Card maker')
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build', help='build .wc3 files')
    build.add_argument('paths', nargs='*', help='card descriptions or folders of them (default: cardmaker/events)')
    build.add_argument('--out', default=BUILD / 'wc3', type=Path, help='output folder (default: cardmaker/build/wc3)')
    check = commands.add_parser('check', help='collect a card in the emulated game and check what it gives')
    check.add_argument('card', help='a card description (.toml)')
    check.add_argument('--game', default='firered', choices=rig.GAMES + ('all',))
    check.add_argument('--rolls', type=int, default=1, help='how many different random rolls to try (default 1)')
    check.add_argument('--choice', default='1', help='which gift to pick on a card that offers several (default 1), or all')
    args = parser.parse_args(argv)
    if args.command == 'check' and (args.rolls < 1 or not (args.choice == 'all' or args.choice.isdigit())):
        parser.error('--rolls is 1 or more; --choice is a number from 1 or all')
    return build_command(args) if args.command == 'build' else check_command(args)


if __name__ == '__main__':
    sys.exit(main())
