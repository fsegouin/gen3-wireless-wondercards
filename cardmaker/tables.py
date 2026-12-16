"""The game data the builder checks cards against (data/*.tsv, written by
tools/make_data.py), and lookups by name."""

import csv
import difflib
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'
LANGUAGE_COLUMNS = {'Japanese': 'name_ja', 'English': 'name_en', 'French': 'name_fr',
                    'Italian': 'name_it', 'German': 'name_de', 'Spanish': 'name_es'}


def _rows(name):
    with open(DATA / name, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def key(name):
    """A name as lookups compare it: no case, accents, spaces or marks."""
    text = unicodedata.normalize('NFKD', str(name)).casefold()
    return ''.join(c for c in text if c.isalnum() or c in '♀♂')


class Species:
    def __init__(self, row):
        self.national = int(row['national'])
        self.internal = int(row['internal'])
        self.hatch_cycles = int(row['hatch_cycles'])
        self.lowest_level = int(row['lowest_level'])
        self.hatches = row['hatches'] == '1'
        self.names = {language: row[column] for language, column in LANGUAGE_COLUMNS.items()}

    @property
    def name(self):
        return self.names['English']


SPECIES = {s.national: s for s in map(Species, _rows('species.tsv'))}
BY_INTERNAL = {s.internal: s for s in SPECIES.values()}
MOVES = {int(r['number']): r['name'] for r in _rows('moves.tsv')}
ITEMS = {int(r['number']): (r['name'], r['holdable'] == '1') for r in _rows('items.tsv')}
MYSTRY_SEEDS = [int(r['seed'], 16) for r in _rows('mystry.tsv')]
LEARNSETS = {}
for _row in _rows('levelup.tsv'):
    for _family in (('emerald', 'frlg') if _row['games'] == 'both' else (_row['games'],)):
        LEARNSETS[int(_row['national']), _family] = [tuple(map(int, pair.split(':')))
                                                     for pair in _row['learnset'].split()]
EASY_CHAT = {r['name']: int(r['word'], 16) for r in _rows('easy_chat.tsv')}
# The official gifts (data/events.tsv), the facts the tests compare cards
# with, by event id; and the flag IDs given out (data/flag_ids.tsv: the card,
# as events/<stem> or extras/<stem>, or retired), which the tests hold the cards to.
EVENTS = {r['event']: r for r in _rows('events.tsv')}
FLAG_IDS = {int(r['flag_id']): r['card'] for r in _rows('flag_ids.tsv')}
WIDTHS = {}
for _row in _rows('widths.tsv'):
    for _font in ('emerald_card', 'emerald_message', 'frlg'):
        WIDTHS.setdefault(_font, {})[int(_row['code'], 16)] = int(_row[_font])

EGG = 412                       # the internal species number of an Egg's icon
MEW, DEOXYS = 151, 386


class UnknownName(ValueError):
    pass


class Names:
    """Lookups of one kind of thing by number or by name: `names` gives each
    number its names, the first the one hints show. Indexed once."""

    def __init__(self, kind, names):
        self.kind = kind
        self.names = names
        self.by_key = {}
        for number, aliases in names.items():
            for alias in aliases:
                self.by_key.setdefault(key(alias), number)

    def find(self, value):
        """The number for `value`, a number or a known name; else an error
        suggesting the closest names."""
        if isinstance(value, int) and not isinstance(value, bool):
            if value in self.names:
                return value
            raise UnknownName(f'there is no {self.kind} number {value}')
        if isinstance(value, str):
            wanted = key(value)
            if wanted in self.by_key:
                return self.by_key[wanted]
            close = difflib.get_close_matches(wanted, self.by_key, n=3, cutoff=0.6)
            hint = ''
            if close:
                shown = [self.names[self.by_key[c]][0] for c in close]
                hint = ' (did you mean ' + ' or '.join(dict.fromkeys(shown)) + '?)'
            raise UnknownName(f'there is no {self.kind} called {value!r}{hint}')
        raise UnknownName(f'a {self.kind} is a name or a number, not {value!r}')


SPECIES_NAMES = Names('species', {n: [s.name.title(), *s.names.values()] for n, s in SPECIES.items()})
MOVE_NAMES = Names('move', {n: [name] for n, name in MOVES.items()})
ITEM_NAMES = Names('item', {n: [name] for n, (name, _) in ITEMS.items()})


def initial_moves(species, level, family):
    """The moves CreateMon gives a Pokemon of `level` in a game of `family`
    (GiveBoxMonInitialMoveset): its level-up moves up to that level, in
    order, a known one skipped, the first forgotten when four are known."""
    moves = []
    for at, move in LEARNSETS[species.national, family]:
        if at > level:
            break
        if move not in moves:
            moves = (moves + [move])[-4:]
    return moves


def species(value):
    """A species by national number or by its name in any language."""
    return SPECIES[SPECIES_NAMES.find(value)]


def move(value):
    return MOVE_NAMES.find(value)


def item(value):
    return ITEM_NAMES.find(value)
