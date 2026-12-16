"""Collecting the cards in emulated games through the link test rig
(linkrig/), several at a time. What each game gives is checked against
expectations derived apart from the engine: the event list
(data/events.tsv) field by field, PKHeX's legality check and the event it
matched, pidiv.py for the random values, linkrig/cards.json for the cards
rebuilt from the submodule's, and the bytes of an exact gift's file.

The everyday run collects every card once (each in one of the five games, in
turn), both Mail gifts through their summary, Mail and taking the Mail, a
full party, a second collection, an exact gift and a few random rolls. The
full run (CARDMAKER_FULL=1) collects every card in all five games, every
gift of every card at least once, and rolls each card with random picks
until each of its options has come up.

Needs the rig's ROMs (linkrig/README.md, "Setup"); the legality checks also
need linkrig/setup_legality.sh. Output goes to cardmaker/build/rig-tests/.
Run from the repository's root:
  python3 -m unittest cardmaker.tests.test_rig
  env CARDMAKER_FULL=1 python3 -m unittest cardmaker.tests.test_rig
"""

import concurrent.futures
import contextlib
import io
import json
import os
import struct
import tempfile
import unicodedata
import unittest
from pathlib import Path

from cardmaker import builder, description, pk3, rig, tables, text
from cardmaker.__main__ import GAME_NAMES, LANGUAGE_NAMES, RIBBON_BIT0
from cardmaker.tests import pidiv, sample_pk3
from cardmaker.tests.test_events import expected_item

ROOT = Path(__file__).resolve().parents[2]
CARDMAKER = ROOT / 'cardmaker'
OUT = CARDMAKER / 'build' / 'rig-tests'
CARDS_JSON = ROOT / 'linkrig' / 'cards.json'
FULL = os.environ.get('CARDMAKER_FULL') == '1'
WORKERS = max(1, (os.cpu_count() or 2) - 2)
ROLL_STEP = 13                  # frames between the waits of two rolls
ROLLS = 6                       # rolls of a card with random picks, everyday
MAX_ROLLS = 32                  # full run: at most this many, until every option came up
EGG_ROLLS = 40 if FULL else 12  # Starter Egg rolls in each of the five games
STARTERS = 9
# Methods drawing from a short list of seeds: Berry Fix's 214, MYSTRY's 430.
FEW_SEEDS = ('BACD_RBCD', 'BACD_M')
TABLE_ROLLS = 64                # the 5th anniversary table's eight entries

# The submodule's card each card rebuilds, by the name of its .wc3 in
# linkrig/cards.json.
ORIGINALS = {
    'wishmkr-jirachi': 'Jirachi (WISHMKR Event).wc3',
    'ten-aniv-celebi': 'Celebi (10 ANIV Event).wc3',
    'party-of-the-decade-kanto': 'Party of the Decade - Kanto (10 ANIV Event).wc3',
    'party-of-the-decade-legends': 'Party of the Decade - Legends (10 ANIV Event).wc3',
    'party-of-the-decade-johto-hoenn': 'Party of the Decade - Johto & Hoenn (10 ANIV Event).wc3',
    'doel-deoxys': 'Deoxys (DOEL Event).wc3',
    'space-c-deoxys': 'Deoxys (SPACE C Event).wc3',
    'aura-mew': 'Mew (Aura Event).wc3',
    'mystry-mew': 'Mew (MYSTRY Event).wc3',
    'rocks-metang': 'Metang (ROCKS Event).wc3',
    'channel-jirachi': 'Jirachi (Pokémon Channel Event).wc3',
    'pokemon-box-eggs': 'Pokémon Box Eggs (Special Moves).wc3',
    'colosseum-pikachu': 'Pikachu (Japanese Colosseum Bonus Disc).wc3',
    'ageto-celebi': 'Celebi (Japanese Colosseum Bonus Disc).wc3',
    'mattle-ho-oh': 'Ho-Oh (Colosseum Mt. Battle Prize).wc3',
    'starter-egg': 'Starter Egg (Random First Partner).wc3',
}
# PKHeX's encounter types: the Pokemon Center New York gifts, the Japanese
# "Gather More Pokemon!" ones, Colosseum's, and the wild Pokemon that the
# Trade and Battle Day ROM's are (PKHeX has no event for them).
NY, JPN, COLO, WILD, GIFT = 'EncounterGift3NY', 'EncounterGift3JPN', 'EncounterGift3Colo', 'EncounterSlot3', 'EncounterGift3'
GAME_FAMILY = {'firered': 'frlg', 'firered_rev1': 'frlg', 'leafgreen': 'frlg', 'leafgreen_rev1': 'frlg',
               'emerald': 'emerald'}
GAME_ORIGIN = {'firered': 'FireRed', 'firered_rev1': 'FireRed', 'leafgreen': 'LeafGreen',
               'leafgreen_rev1': 'LeafGreen', 'emerald': 'Emerald'}
POKEMON_MENU_FLAG = {'frlg': 0x828, 'emerald': 0x860}       # FLAG_SYS_POKEMON_GET: the menu's POKéMON
MAIL_OFFSET = {'frlg': 0x2CD0, 'emerald': 0x2BE0}           # SaveBlock1's Mail: 6 party, then 10 PC
MAIL_SIZE, PC_MAIL, MAIL_ITEM = 36, 6, 0x20
NO_MAIL = 0xFF
# After the gift: open the party, its summary, read the Mail, take it (to the
# PC's mailbox), and leave the start menu's cursor on BAG, so that the rig's
# own lines (START, DOWN 2, A) save the game.
MAIL_LINES = [
    'press START', 'wait 60', 'press A', 'wait 150',            # POKéMON
    'press A', 'wait 40', 'press A', 'wait 150', 'shot summary', 'press B', 'wait 150',
    'press DOWN', 'wait 10', 'press A', 'wait 40', 'press A', 'wait 200', 'shot read_mail', 'press B', 'wait 200',
    'press DOWN', 'wait 10', 'press A', 'wait 40', 'press DOWN', 'wait 10', 'press A', 'wait 90',
    'shot take_mail', 'press A', 'wait 90', 'shot mail_sent', 'press B', 'wait 90', 'press B', 'wait 150',
    'press DOWN', 'wait 10', 'press B', 'wait 60',
]
# A hatched Egg's map section: Route 1 in FireRed and LeafGreen, Route 101 in
# Emerald (wherever the Egg hatches is the met location).
HATCH_MAPSECS = {'frlg': 101, 'emerald': 16}
GAME_LANGUAGE_ENGLISH = 2
HATCHED_FRIENDSHIP = 120

ENVIRONMENT = rig.environment_problem()


def load(stem):
    for folder in ('events', 'extras'):
        path = CARDMAKER / folder / f'{stem}.toml'
        if path.exists():
            return description.load(path)
    return description.load(stem)          # a description outside the project (a test's own)


def stems(folder):
    return [p.stem for p in sorted((CARDMAKER / folder).glob('*.toml'))]


_built = {}


def collect(job):
    """One pick-up, in a worker process: job is (card stem or path, game,
    choice, wait, tag, options). Returns the rig's Pickup."""
    stem, game, choice, wait, tag, options = job
    if stem not in _built:
        _built[stem] = builder.build_card(load(stem))
    options = dict(options)
    wc3 = None if options.pop('keep_card', False) else _built[stem][rig.build_folder(game)][1]
    out = OUT / Path(stem).stem / game / f'{tag}gift-{choice or 0}-wait-{wait}'
    rig.clean(out)
    if options.pop('pokemon_menu', False):
        options['start'] = pokemon_menu_save(game)
    with contextlib.redirect_stdout(io.StringIO()):
        return rig.collect(game, wc3, out, choice=choice, wait=wait, **options)


def pokemon_menu_save(game):
    """The rig's save with POKéMON in the start menu."""
    gen3save, _, pickup = rig.modules()
    _, _, layout, _ = pickup.rom_info(str(rig.rom_path(game)))
    save = gen3save.Save(rig.base_save(game))
    save.write_saveblock1(gen3save.set_flag(save.saveblock1(), layout, POKEMON_MENU_FLAG[layout['family']]))
    return save.data


def run_all(jobs):
    with concurrent.futures.ProcessPoolExecutor(WORKERS) as pool:
        return dict(zip(jobs, pool.map(collect, jobs)))


def is_shiny(mon):
    pid = mon['personality']
    return ((pid >> 16) ^ (pid & 0xFFFF) ^ mon['ot_id'] ^ mon['secret_id']) < 8


def stats(mon):
    """Max HP, Attack, Defense, Speed, Sp. Atk, Sp. Def of a party Pokemon."""
    return list(struct.unpack_from('<6H', mon['raw'], 88))


def ivs(mon):
    return [mon['ivs'] >> (5 * i) & 31 for i in range(6)]


def name(mon, start, end):
    """A name field, its full-width letters as plain ones (the Japanese
    games' Ａ is the international games' A), as the list's names are read."""
    return plain(text.decode(mon['raw'][start:end], LANGUAGE_NAMES.get(mon['language']) == 'Japanese'))


def plain(value):
    return unicodedata.normalize('NFKC', value)


def rule_value(rule, language):
    """The value a fixed or by-language rule gives in a game of `language`."""
    return rule.value.get(language) if rule.kind == 'language' else rule.value


def row_differences(gift, mon, game, where, player_name):
    """How the Pokemon differs from its row of the event list (and from the
    card where the row leaves a choice): [what]."""
    row = tables.EVENTS[gift.event]
    found = []

    def compare(what, got, wanted):
        if got != wanted:
            found.append(f'{what}: the game gave {got!r}, the list says {wanted!r}')

    compare('species', tables.BY_INTERNAL[mon['species']].national, tables.species(row['species']).national)
    if where.startswith('party'):
        compare('level', mon['level'], int(row['level']))
    compare('egg', mon['egg'], row['egg'] == 'yes')
    language = 'Japanese' if gift.egg else LANGUAGE_NAMES.get(mon['language'])
    compare('language', LANGUAGE_NAMES.get(mon['language']),
            'Japanese' if gift.egg else 'English' if gift.language == description.RECEIVING else gift.language)
    trainer = name(mon, 0x14, 0x1B)
    if row['trainer']:
        if trainer not in plain(row['trainer']).split('|'):
            found.append(f'trainer: the game gave {trainer!r}, the list says {row["trainer"]!r}')
        if gift.trainer_name.kind in ('fixed', 'language'):
            compare('trainer', trainer, plain(rule_value(gift.trainer_name, language)))
    else:
        compare('trainer', trainer, player_name)
    gender = row['trainer_gender']
    if gender in ('male', 'female'):
        compare('trainer gender', mon['ot_gender'], ('male', 'female').index(gender))
    tid = row['trainer_id']
    if tid.isdigit():
        compare('trainer id', mon['ot_id'], int(tid))
    elif '-' in tid:
        first, last = map(int, tid.split('-'))
        if not first <= mon['ot_id'] <= last:
            found.append(f'trainer id {mon["ot_id"]} is not from {tid}')
    if row['secret_id'] == '0':
        compare('secret id', mon['secret_id'], 0)
    origin = row['origin']
    game_name = GAME_NAMES.get(mon['met_game'])
    if origin == 'receiving':
        compare('origin', game_name, GAME_ORIGIN[game])
    elif game_name not in origin.split('|'):
        found.append(f'origin: the game gave {game_name!r}, the list says {origin!r}')
    compare('moves', [m for m in mon['moves'] if m], [tables.move(m) for m in row['moves'].split('; ')])
    item = expected_item(row)
    if item is not None and mon['held_item'] not in item[1]:
        found.append(f'item: the game gave {mon["held_item"]}, the list says {row["item"]!r}')
    if item is None and not row['item']:
        compare('item', mon['held_item'], 0)
    compare('ball', mon['ball'], description.BALLS[row['ball']])
    compare('met level', mon['met_level'], int(row['met_level']))
    compare('met location', mon['met_location'], int(row['met_location']))
    national_ribbon = bool(mon['ribbons'] >> (description.RIBBONS['National'] - RIBBON_BIT0) & 1)
    compare('national ribbon', national_ribbon, row['ribbon'] == 'National')
    compare('fateful', bool(mon['fateful']), row['fateful'] == 'yes')
    shiny = row['shiny']
    if shiny in ('never', 'always'):
        compare('shiny', is_shiny(mon), shiny == 'always')
    if shiny == 'seed':
        compare('PID', mon['personality'], int(row['pid'], 16))
        if row['ivs']:
            compare('IVs', ivs(mon), list(map(int, row['ivs'].split('/'))))
        if row['stats'] and where.startswith('party'):
            compare('stats', stats(mon), list(map(int, row['stats'].split('/'))))
    return found


def picks(gift):
    """Whether a gift picks an item, a trainer or a trainer id at random."""
    rules = (gift.held_item, gift.trainer_name)
    return any(r is not None and r.kind in ('pick', 'call') for r in rules) or isinstance(gift.trainer_id, tuple)


def call_rules(gift, mon, row):
    """The picks a bit of the calls after the IVs makes: (bit, values, what
    the Pokemon has), for pidiv."""
    rules = []
    if row['trainer_gender'] in pidiv.CALL_BITS:
        rules.append((row['trainer_gender'], [0, 1], mon['ot_gender']))
    for rule, actual, form in ((gift.trainer_name, name(mon, 0x14, 0x1B), plain), (gift.held_item, mon['held_item'], int)):
        if rule is not None and rule.kind == 'call':
            rules.append((rule.by, list(map(form, rule.values)), actual))
    return rules


class PickupChecks:
    """The checks of one pick-up, for a TestCase that has, as attributes:
    verdicts, PKHeX's reports by save path ({path: [report]}, or None when
    the legality check is not set up); expectations, linkrig/cards.json; and
    pickup, the rig's pickup module. tests/link/ (the sender's link tests)
    uses them too, on cards the sender delivered."""

    def official(self, stem):
        return (CARDMAKER / 'events' / f'{stem}.toml').exists()

    def received(self, job, result):
        """The one Pokemon a pick-up gave: (where, decoded Pokemon)."""
        got = result.received()
        self.assertEqual(len(got), 1, f'one Pokemon given ({result.out})')
        where, mon = got[0]
        self.assertTrue(mon['checksum_ok'], result.out)
        self.assertTrue(result.saved and result.flag_after and not result.flag_before, result.out)
        return where, mon

    def gift_of(self, card, choice, mon):
        if choice:
            gift = card.gifts[choice - 1]
            self.assertEqual(mon['species'], gift.species.internal)
            return gift
        matching = [g for g in card.gifts if g.species.internal == mon['species']]
        self.assertTrue(matching, f'{mon["species"]} is none of the card\'s gifts')
        if card.choice == 'table':
            return self.table_gift(card, mon)
        moves = [m for m in mon['moves'] if m]
        return next((g for g in matching if g.moves is None or g.moves == moves), matching[0])

    def table_gift(self, card, mon):
        """The entry of the 5th anniversary table the Pokemon's random
        numbers picked, as pidiv.py works it out."""
        found = pidiv.table_origins(mon['personality'], mon['ivs'], mon['ot_id'] ^ mon['secret_id'])
        self.assertTrue(found, 'no table origin makes this PID and IVs')
        _, entry, wish, shiny = found[0]
        self.assertEqual(is_shiny(mon), shiny)
        gift = next(g for g in card.gifts if description.table_index(g.species, g.moves) == entry * 2 + wish)
        self.assertEqual(mon['species'], gift.species.internal)
        self.assertEqual([m for m in mon['moves'] if m], gift.moves)
        return gift

    def check_pickup(self, job, result):
        stem, game, choice = job[:3]
        card = load(stem)
        where, mon = self.received(job, result)
        gift = self.gift_of(card, choice, mon)
        if gift.exact:
            self.assertEqual(mon['raw'][:pk3.BOX_SIZE], gift.exact)
        if stem in ORIGINALS and where.startswith('party'):
            self.assertExpectations(stem, choice, result)
        if not self.official(stem):
            return gift, mon
        row = tables.EVENTS[gift.event]
        player_name = rig.player(result.after.data)[2]
        self.assertEqual(row_differences(gift, mon, game, where, player_name), [], result.out)
        method = row['method'].split('|')[0]
        if method not in ('Method_1', 'Method_4') and card.choice != 'table':
            self.assertIsNone(pidiv.check(method, mon, call_rules(gift, mon, row)), result.out)
        self.assertLegalEvent(row, gift, mon, where, result)
        return gift, mon

    def assertLegalEvent(self, row, gift, mon, where, result):
        """PKHeX finds the Pokemon legal, and matched with its own event."""
        if self.verdicts is None:
            self.skipTest(f'PKHeX legality check not set up: {rig.SETUP_HINT}')
        verdict = rig.verdict_for(self.verdicts[result.save_path.resolve()], where)
        self.assertIsNotNone(verdict)
        self.assertTrue(verdict['legal'], f'{verdict["problems"]} ({result.out})')
        encounter = verdict['encounter']
        self.assertEqual(verdict['species_id'], tables.species(row['species']).national)
        campaign = row['campaign']
        kind = NY if campaign.startswith('PCNY:') else JPN if 'Gather More' in campaign else \
            COLO if row['method'] == 'CXD' else WILD if row['method'] in ('Method_1', 'Method_4') else GIFT
        self.assertTrue(encounter['type'].startswith(kind), f'{encounter} is not a {kind}')
        if kind in (NY, JPN, COLO, GIFT):
            self.assertEqual(encounter['level'], int(row['level']))
        if kind == COLO:
            self.assertIn(f'ID {int(row["trainer_id"]):05}', encounter['name'])
        if kind == GIFT:
            tid = row['trainer_id']
            self.assertIn(f'ID {int(tid):05}' if tid.isdigit() else 'ID any', encounter['name'])
            trainer = 'the player' if not row['trainer'] else name(mon, 0x14, 0x1B)
            if row['trainer'] and gift.trainer_name.kind in ('fixed', 'language'):
                self.assertIn(f'OT {trainer}', plain(encounter['name']))
            self.assertIn(row['method'].split('|')[0] if gift.event not in ('E084', 'E085') else 'BACD_T',
                          encounter['name'])

    def assertExpectations(self, stem, choice, result):
        wc3 = ORIGINALS[stem]
        entry = next(e for e in self.expectations.values() if e.get('wc3') == wc3 and e.get('choice') == choice)
        if stem == 'starter-egg':
            entry = dict(entry)
            entry.pop('rng')
            entry['pokemon'] = dict(entry['pokemon'], met_location={'frlg': 146, 'emerald': 32})
        with contextlib.redirect_stdout(io.StringIO()):
            checks = self.pickup.check(entry, result.before, result.after, result.code, result.layout)
        self.assertEqual([what for passed, what in checks if not passed], [], f'{result.out}')


@unittest.skipIf(ENVIRONMENT, f'the link test rig cannot run: {ENVIRONMENT}')
class RigTest(PickupChecks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expectations = json.loads(CARDS_JSON.read_text(encoding='utf-8'))
        _, _, cls.pickup = rig.modules()
        OUT.mkdir(parents=True, exist_ok=True)
        cls.work = tempfile.TemporaryDirectory(dir=OUT)
        exact = Path(cls.work.name)
        (exact / 'eevee.pk3').write_bytes(sample_pk3.party_file())
        cls.exact_card = exact / 'exact-gift.toml'
        cls.exact_card.write_text(sample_pk3.card('eevee.pk3'), encoding='utf-8')

        cls.jobs = cls.plan()
        cls.results = run_all(cls.jobs)
        # The second collection starts from the first's save.
        second = [(job, ('aura-mew', job[1], None, 0, 'second-', (('start', result.save_path.read_bytes()), ('keep_card', True))))
                  for job, result in cls.results.items() if job[4] == 'first-']
        cls.second = {job: again for (job, _), again in
                      zip(second, run_all([j for _, j in second]).values())}
        cls.verdicts = cls.check_legality()

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @classmethod
    def plan(cls):
        """The pick-ups: (card, game, choice, wait, tag, options)."""
        jobs = []
        cards = [(stem, load(stem)) for stem in stems('events') + stems('extras')]
        for number, (stem, card) in enumerate(cards):
            choosing = len(card.gifts) > 1 and card.choice == 'player'
            games = [g for g in rig.GAMES if rig.build_folder(g) in {b.folder for b in card.builds()}]
            for game in games if FULL else games[number % len(games):][:1]:
                jobs.append((stem, game, 1 if choosing else None, 0, '', ()))
            if choosing:
                for choice in range(2, len(card.gifts) + 1):
                    if FULL or choice == len(card.gifts):
                        jobs.append((stem, games[(number + choice) % len(games)], choice, 0, '', ()))
            rolls = (TABLE_ROLLS if card.choice == 'table' else MAX_ROLLS) if FULL else ROLLS
            if cls.random_picks(card) and (FULL or number % 4 == 0 or card.choice == 'table'):
                game = games[number % len(games)]
                choice = next((i for i, g in enumerate(card.gifts, 1) if picks(g)), 1) if choosing else None
                jobs += [(stem, game, choice, ROLL_STEP * (i + 1), 'roll-', ()) for i in range(rolls - 1)]
        for stem, game in (('pokepark-meowth-2005', 'firered'), ('sunday-wobbuffet-2005', 'emerald')):
            jobs.append((stem, game, None, 0, 'mail-', (('pokemon_menu', True), ('shots_after', tuple(MAIL_LINES)))))
        jobs.append(('pokepark-meowth-2005', 'leafgreen', None, 0, 'full-party-',
                     (('party', sample_pk3.party_file()),)))
        jobs.append(('wishmkr-jirachi', 'firered', None, 0, 'full-party-', (('party', sample_pk3.party_file()),)))
        jobs.append(('aura-mew', 'leafgreen', None, 0, 'first-', ()))
        for game in rig.GAMES:
            jobs += [('starter-egg', game, None, ROLL_STEP * i + 7, 'egg-', ()) for i in range(EGG_ROLLS)]
        jobs.append((str(cls.exact_card), 'emerald', None, 0, '', ()))
        return jobs

    @staticmethod
    def random_picks(card):
        """Whether the card picks anything at random besides the values of
        its PID and IVs: a gift, an item, a trainer or a trainer id."""
        return (card.choice in ('random', 'table') and len(card.gifts) > 1) or any(map(picks, card.gifts))

    @classmethod
    def check_legality(cls):
        """PKHeX's verdicts for the official cards' saves and the Starter
        Egg's: {save path: report}."""
        verdicts = {}
        by_game = {}
        for job, result in cls.results.items():
            if ((CARDMAKER / 'events' / f'{job[0]}.toml').exists() or job[0] == 'starter-egg') and result.saved:
                by_game.setdefault(job[1], []).append(result.save_path)
        for game, paths in by_game.items():
            try:
                for report in rig.legality(paths, game):
                    verdicts[Path(report['path']).resolve()] = [report]
            except rig.LegalityMissing:
                return None
        return verdicts

    def test_every_pickup(self):
        for job, result in self.results.items():
            stem, game, choice, wait, tag, _ = job
            if tag in ('mail-', 'full-party-', 'first-'):
                continue
            with self.subTest(card=Path(stem).stem, game=game, choice=choice, wait=wait):
                self.check_pickup(job, result)

    def test_every_card_and_gift(self):
        """Every card in one game (everyday) or in all five (full); every
        gift of a card whose player picks collected (full)."""
        games_done, choices_done = {}, {}
        for stem, game, choice, *_ in self.results:
            games_done.setdefault(stem, set()).add(game)
            choices_done.setdefault(stem, set()).add(choice)
        for stem in stems('events') + stems('extras'):
            card = load(stem)
            with self.subTest(card=stem):
                games = {g for g in rig.GAMES if rig.build_folder(g) in {b.folder for b in card.builds()}}
                if FULL:
                    self.assertEqual(games_done[stem], games)
                    if len(card.gifts) > 1 and card.choice == 'player':
                        self.assertEqual(choices_done[stem], set(range(1, len(card.gifts) + 1)))
                else:
                    self.assertTrue(games_done[stem] & games)

    def test_random_options_each_come_up(self):
        """Full run: each option of every random pick came up."""
        if not FULL:
            self.skipTest('the full run rolls each random card until its options come up')
        rolls = {}
        for job, result in self.results.items():
            if job[4] in ('', 'roll-') and result.received() and self.official(job[0]):
                rolls.setdefault(job[0], []).append(result.received()[0][1])
        for stem, mons in rolls.items():
            card = load(stem)
            if not self.random_picks(card):
                continue
            with self.subTest(card=stem):
                if card.choice == 'table':
                    entries = {(m['species'], tuple(x for x in m['moves'] if x)) for m in mons}
                    self.assertEqual(len(entries), 8, 'each of the table\'s eight entries')
                    continue
                for gift in [g for g in card.gifts if picks(g)][:1]:
                    mine = [m for m in mons if m['species'] == gift.species.internal]
                    if gift.held_item is not None and gift.held_item.kind in ('pick', 'call'):
                        self.assertEqual({m['held_item'] for m in mine}, set(gift.held_item.values))
                    if gift.trainer_name is not None and gift.trainer_name.kind in ('pick', 'call'):
                        names = {name(m, 0x14, 0x1B) for m in mine}
                        self.assertEqual(names, set(map(plain, gift.trainer_name.values)))
                    if isinstance(gift.trainer_id, tuple):
                        self.assertGreater(len({m['ot_id'] for m in mine}), 1)

    def test_random_values_vary(self):
        rolls = {}
        for job, result in self.results.items():
            if job[4] == 'roll-' or (job[3] == 0 and job[4] == ''):
                if result.received():
                    rolls.setdefault((job[0], job[1], job[2]), []).append(result.received()[0][1])
        for key, mons in rolls.items():
            if len(mons) <= 2:
                continue
            pids = {m['personality'] for m in mons}
            if load(key[0]).gifts[0].method in FEW_SEEDS:
                self.assertGreater(len(pids), 1, key)          # repeats are expected among so few seeds
            else:
                self.assertEqual(len(pids), len(mons), key)

    def test_mail(self):
        """A Mail gift: its summary, its Mail read and taken to the PC's
        mailbox, the game saved; refused with a full party."""
        for job, result in self.results.items():
            if job[4] != 'mail-':
                continue
            with self.subTest(card=job[0], game=job[1]):
                where, mon = result.received()[0]
                self.assertEqual(where, 'party 1')
                self.assertTrue(result.saved and result.flag_after)
                card = load(job[0])
                gift = card.gifts[0]
                self.assertEqual((mon['held_item'], mon['raw'][0x55]), (0, NO_MAIL), 'the Mail was taken')
                for shot in ('summary', 'read_mail', 'take_mail', 'mail_sent'):
                    self.assertTrue((result.out / f'{shot}.png').exists())
                block = result.after.saveblock1()
                offset = MAIL_OFFSET[GAME_FAMILY[job[1]]]
                party_mail = block[offset:offset + MAIL_SIZE]
                pc_mail = block[offset + PC_MAIL * MAIL_SIZE:offset + (PC_MAIL + 1) * MAIL_SIZE]
                self.assertEqual(struct.unpack_from('<H', party_mail, MAIL_ITEM)[0], 0, 'the party slot is free')
                words = struct.unpack_from('<9H', pc_mail)
                self.assertEqual(list(words), gift.mail.words)
                self.assertEqual(struct.unpack_from('<IHH', pc_mail, 0x1A),
                                 (gift.mail.author_id, gift.species.internal, gift.held_item.value))
                self.assertEqual(text.decode(pc_mail[0x12:0x1A], True), gift.mail.author)
        for job, result in self.results.items():
            if job[4] == 'full-party-' and job[0] == 'pokepark-meowth-2005':
                with self.subTest(card=job[0], game=job[1], party='full'):
                    self.assertEqual(result.received(), [])
                    self.assertFalse(result.flag_after, 'refused, so it can be collected later')

    def test_full_party_sends_the_gift_to_the_pc(self):
        job, result = next((j, r) for j, r in self.results.items()
                           if j[4] == 'full-party-' and j[0] == 'wishmkr-jirachi')
        self.assertEqual(len(result.party_after), 6)
        where, _ = self.received(job, result)
        self.assertEqual(where, 'box 1 slot 1')

    def test_a_second_collection_is_refused(self):
        for job, again in self.second.items():
            self.assertEqual(again.received(), [])
            self.assertEqual(len(again.party_after), len(again.party_before))
            self.assertTrue(again.flag_before and again.flag_after)

    def test_starter_egg_is_an_ordinary_day_care_egg(self):
        """The Starter Egg, an extra presented as an ordinary Day Care Egg:
        PKHeX takes it for an Egg of the receiving game, with no PID/IV
        method behind it, in all five games over many rolls, and once
        hatched; each of the nine starters comes up (in each game, in the
        full run)."""
        if self.verdicts is None:
            self.skipTest(f'PKHeX legality check not set up: {rig.SETUP_HINT}')
        hatched, seen = {}, {}
        for job, result in self.results.items():
            if job[0] != 'starter-egg':
                continue
            with self.subTest(game=job[1], wait=job[3]):
                where, mon = self.received(job, result)
                verdict = rig.verdict_for(self.verdicts[result.save_path.resolve()], where)
                self.assertTrue(verdict['legal'] and verdict['egg'], f'{verdict["problems"]} ({result.out})')
                self.assertEqual((verdict['encounter']['type'], verdict['encounter']['pid_iv']),
                                 ('EncounterEgg3', 'None'))
                seen.setdefault(job[1], set()).add(mon['species'])
                path = result.out / 'hatched.pk3'
                path.write_bytes(hatch(mon['raw'], GAME_FAMILY[job[1]]))
                hatched.setdefault(job[1], []).append(path)
        for game, paths in hatched.items():
            for report in rig.legality(paths, game):
                with self.subTest(game=game, hatched=report['path']):
                    verdict = report['pokemon'][0]
                    self.assertTrue(verdict['legal'] and not verdict['egg'], verdict['problems'])
        self.assertEqual(set(seen), set(rig.GAMES))
        self.assertEqual(len(set().union(*seen.values())), STARTERS)
        if FULL:
            for game, species in seen.items():
                self.assertEqual(len(species), STARTERS, game)


def hatch(raw, family):
    """The 80 bytes of the Egg `raw` once hatched, as CreatedHatchedMon and
    AddHatchedMonToParty (the games' Day Care code) make them: the same PID,
    IVs, moves and trainer, the species' name, the game's language, met level
    0 where it hatched, friendship 120."""
    plain, _ = pk3.decode(raw[:pk3.BOX_SIZE])
    mon = bytearray(plain)
    species = tables.BY_INTERNAL[struct.unpack_from('<H', mon, 32)[0]]
    mon[8:18] = text.name_bytes(species.name, False, 10)
    mon[18] = GAME_LANGUAGE_ENGLISH
    mon[19] &= ~0x04                                    # no longer named as an Egg
    mon[32 + 9] = HATCHED_FRIENDSHIP
    misc = 32 + 36
    mon[misc + 1] = HATCH_MAPSECS[family]
    struct.pack_into('<H', mon, misc + 2, struct.unpack_from('<H', mon, misc + 2)[0] & ~0x7F)
    struct.pack_into('<I', mon, misc + 4, struct.unpack_from('<I', mon, misc + 4)[0] & ~(1 << 30))
    return pk3.encode(bytes(mon))


if __name__ == '__main__':
    unittest.main()
