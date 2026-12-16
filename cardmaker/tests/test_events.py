"""The official cards (cardmaker/events/) against the event list
(data/events.tsv): every gift recreates one row, field by field; every row
is given; no row is given twice without a reason; every card has its own
registered flag ID; random picks are even where the list does not settle
them. Fast: no emulator.

Run from the repository's root:  python3 -m unittest cardmaker.tests.test_events
"""

import unittest
from pathlib import Path

from cardmaker import datablock, description, tables

ROOT = Path(__file__).resolve().parents[2]
CARDMAKER = ROOT / 'cardmaker'
FOLDERS = ('events', 'extras')

# Rows the event list gives to two distributions at once, so two cards
# give them: the same Pokemon handed out by different Pokemon Center New
# York machines in each campaign.
SHARED_ROWS = {
    'E133': {'pcny-ex-dragon-2003', 'pcny-pokemon-box-2004'},       # Flygon
    'E141': {'pcny-ex-dragon-2003', 'pcny-unknown-spring'},         # Salamence
    # The list's one row for two Metang: ROCKS (English, Pokemon Rocks
    # America 2005) and フェスタ (Japanese, Pokemon Festa 2005).
    'E014': {'rocks-metang', 'festa-metang-2005'},
}
# PCNY campaigns and the machines (trainer names) PKHeX's EncounterGift3NY
# allows for each; the list gives a row's machines over all its campaigns.
PCNY_MACHINES = {
    'pcny-evolution-stones': {'PCNYb', 'PCNYc'},
    'pcny-dragon-week': {'PCNYc', 'PCNYd'},
    'pcny-monster-week': {'PCNYb', 'PCNYc'},
    'pcny-halloween-2003-lv50': {'PCNYb', 'PCNYc'},
    'pcny-halloween-2003-lv100': {'PCNYb', 'PCNYc'},
    'pcny-ex-dragon-2003': {'PCNYb', 'PCNYc'},
    'pcny-unknown-spring': {'PCNYc', 'PCNYd'},
    'pcny-colosseum-2004': {'PCNYc', 'PCNYd'},
    'pcny-pokemon-box-2004': {'PCNYc', 'PCNYd'},
}
GENDER_RULES = {'male': ('fixed', 0), 'female': ('fixed', 1)}
TWENTY_PERCENT = [1, 4]                 # weights of the item and of none


def cards(folder):
    return [description.load(path) for path in sorted((CARDMAKER / folder).glob('*.toml'))]


def rule_values(rule):
    """Every value a rule can give."""
    if rule is None:
        return set()
    if rule.kind == 'fixed':
        return {rule.value}
    if rule.kind == 'language':
        return set(rule.value.values())
    return set(rule.values)


def expected_item(row):
    """(kind, values, weights, by) the row's item column asks for."""
    item = row['item']
    if not item or item.startswith('Channel:'):
        return None
    by = ''
    if item.startswith('D3: '):
        by, item = 'D3', item[4:]
    if item.endswith(' 20%'):
        return ('pick', [tables.item(item[:-4]), 0], TWENTY_PERCENT, '')
    names = item.split('|')
    values = [tables.item(name) for name in names]
    if by:
        return ('call', values, [], by)
    if len(values) == 1:
        return ('fixed', values, [], '')
    return ('pick', values, [1] * len(values), '')


def differences(card, gift, row):
    """The fields in which `gift` does not recreate `row`."""
    found = []

    def compare(name, got, wanted):
        if got != wanted:
            found.append(f'{name}: the card has {got!r}, the list {wanted!r}')

    compare('species', gift.species.national, tables.species(row['species']).national)
    compare('level', gift.level, int(row['level']))
    compare('egg', gift.egg, row['egg'] == 'yes')
    names = rule_values(gift.trainer_name)
    if not (names <= set(row['trainer'].split('|')) and bool(names) == bool(row['trainer'])):
        found.append(f'trainer: the card has {names}, the list {row["trainer"]!r}')
    if card.path.stem in PCNY_MACHINES:
        machines = rule_values(gift.trainer_name)
        compare('machines', machines, PCNY_MACHINES[card.path.stem] & set(row['trainer'].split('|')))

    gender = row['trainer_gender']
    rule = gift.trainer_gender
    if gender in GENDER_RULES:
        compare('trainer gender', (rule.kind, rule.value) if rule else None, GENDER_RULES[gender])
    elif gender in description.CALL_RULES:
        compare('trainer gender', (rule.kind, rule.by) if rule else None, ('call', gender))
    elif gender == 'Channel':
        compare('method', gift.method, 'Channel')
    elif gender == 'player':
        compare('trainer gender', rule, None)
    # any: the list leaves it open (PCNY: PKHeX does not check it).

    tid = row['trainer_id']
    if tid == 'player':
        compare('trainer id', gift.trainer_id, 'player')
    elif '-' in tid:
        compare('trainer id', tuple(gift.trainer_id), tuple(map(int, tid.split('-'))))
    else:
        compare('trainer id', gift.trainer_id, int(tid))
    sid = row['secret_id']
    if sid == '0':
        compare('secret id', gift.secret_id, 0)
    elif sid == 'player':
        compare('secret id', (gift.trainer_id, gift.secret_id), ('player', None))
    else:                                   # any: Channel draws it
        compare('method', gift.method, 'Channel')

    language = row['language']
    if gift.egg:                            # an Egg is Japanese until it hatches
        compare('language', gift.language, 'Japanese')
    elif language == 'non-Japanese':
        if gift.language == description.RECEIVING:
            compare('Japanese builds', 'Japanese' in card.languages, False)
        else:
            compare('language is Japanese', gift.language == 'Japanese', False)
    elif language == 'receiving':
        compare('language', gift.language, description.RECEIVING)
    elif gift.language not in language.split('|'):
        found.append(f'language: the card has {gift.language!r}, the list {language!r}')
    origin = row['origin']
    if gift.method == 'Channel':
        compare('origin', origin, 'Ruby|Sapphire')      # Channel picks the game
    elif gift.origin not in origin.split('|'):
        found.append(f'origin: the card has {gift.origin!r}, the list {origin!r}')

    compare('moves', gift.moves, [tables.move(m) for m in row['moves'].split('; ')])
    item = gift.held_item
    got = (item.kind, [item.value] if item.kind == 'fixed' else item.values, item.weights, item.by) if item else None
    compare('item', got, expected_item(row))
    compare('ball', gift.ball, description.BALLS[row['ball']])
    compare('met level', gift.met_level, int(row['met_level']))
    compare('met location', gift.met_location, int(row['met_location']))
    compare('ribbons', gift.ribbons, [row['ribbon']] if row['ribbon'] else [])
    compare('fateful', gift.fateful, row['fateful'] == 'yes')

    methods = row['method'].split('|')
    compare('method', gift.method, methods[0])
    if row['shiny'] == 'table':
        compare('choice', card.choice, 'table')
    else:
        compare('shiny', description.METHODS[gift.method][1], row['shiny'])
    compare('seed', gift.seed, int(row['seed'], 16) if row['seed'] else None)
    if row['seed']:
        pid, _ = datablock.stored_pid_ivs(gift.method, gift.seed)
        compare('PID', pid, int(row['pid'], 16))
    return found


class TestOfficialCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = cards('events')

    def test_every_gift_recreates_its_row(self):
        for card in self.events:
            for number, gift in enumerate(card.gifts, 1):
                with self.subTest(card=card.path.stem, gift=number):
                    self.assertIsNotNone(gift.event, 'an official card gives listed events only')
                    self.assertEqual(differences(card, gift, tables.EVENTS[gift.event]), [])

    def test_every_row_is_given_once(self):
        givers = {}
        for card in self.events:
            for gift in card.gifts:
                givers.setdefault(gift.event, set()).add(card.path.stem)
        self.assertEqual(set(givers), set(tables.EVENTS), 'rows no card gives, or gifts of no row')
        for event, stems in givers.items():
            if len(stems) > 1:
                self.assertEqual(stems, SHARED_ROWS.get(event), f'{event} is given by {sorted(stems)}')

    def test_cards_sharing_a_row_give_all_its_trainers(self):
        for event in SHARED_ROWS:
            names = set()
            for card in self.events:
                for gift in card.gifts:
                    if gift.event == event:
                        names |= rule_values(gift.trainer_name)
            self.assertEqual(names, set(tables.EVENTS[event]['trainer'].split('|')), event)

    def test_a_card_gives_a_row_once(self):
        for card in self.events:
            events = [g.event for g in card.gifts]
            self.assertEqual(len(events), len(set(events)), card.path.stem)

    def test_unsettled_splits_are_even(self):
        """Where the list names two items or trainers without odds, the card
        draws them evenly; the only uneven odds are the list's 20%."""
        for card in self.events:
            for gift in card.gifts:
                for rule in (gift.held_item, gift.trainer_name):
                    if rule is not None and rule.kind == 'pick' and 0 not in rule.values:
                        self.assertEqual(len(set(rule.weights)), 1, card.path.stem)

    def test_japanese_builds(self):
        """Japanese games get every card of Japanese gifts."""
        for card in self.events:
            if {tables.EVENTS[g.event]['language'] for g in card.gifts} == {'Japanese'}:
                self.assertIn('Japanese', card.languages, card.path.stem)

    def test_labels_tell_cards_apart(self):
        labels = [c.label for c in self.events]
        self.assertEqual(len(labels), len(set(labels)))


class TestFlagIds(unittest.TestCase):
    def test_every_card_has_its_own_registered_flag(self):
        registered = {card: flag for flag, card in tables.FLAG_IDS.items()}
        self.assertEqual(len(registered), len(tables.FLAG_IDS), 'a card registered twice')
        for folder in FOLDERS:
            for card in cards(folder):
                with self.subTest(card=card.path.name):
                    self.assertEqual(registered.get(f'{folder}/{card.path.stem}'), card.flag_id)

    def test_registry_entries_name_cards_or_are_retired(self):
        for flag, card in tables.FLAG_IDS.items():
            with self.subTest(flag=flag):
                self.assertTrue(card.startswith('retired') or (CARDMAKER / f'{card}.toml').is_file(), card)
                self.assertTrue(1046 <= flag <= 1999 and flag not in description.RESERVED_FLAGS)


class TestStoredSeeds(unittest.TestCase):
    """Method 1 and Method 4 from the stored seed give the PID of the
    Trade and Battle Day ROM and the IVs of the saved page's tables."""

    def test_pid_and_ivs(self):
        checked = 0
        for row in tables.EVENTS.values():
            if not row['seed']:
                continue
            pid, ivs = datablock.stored_pid_ivs(row['method'], int(row['seed'], 16))
            self.assertEqual(pid, int(row['pid'], 16), row['event'])
            if row['ivs']:
                page = list(map(int, row['ivs'].split('/')))
                self.assertEqual([ivs >> (5 * i) & 31 for i in range(6)], page, row['event'])
                checked += 1
        self.assertEqual(checked, 9)


if __name__ == '__main__':
    unittest.main()
