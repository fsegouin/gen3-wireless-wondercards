"""Reading and checking a card description: one TOML file per card (the
format is documented in README.md). Errors name the file and the field."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import pk3, tables, text
from .roms import BUILDS, LANGUAGES, VERSIONS

GAMES = ('FireRed', 'LeafGreen', 'Emerald')
LANGUAGE_NAMES = tuple(name for name, _ in LANGUAGES.values())
RECEIVING = 'receiving'
# Flag IDs the games give a meaning: 0 is no card, and the first three of
# the Wonder Card flags hand out the AURORA TICKET, MYSTIC TICKET and OLD SEA
# MAP (sReceivedGiftFlags).
RESERVED_FLAGS = {0, 1000, 1001, 1002}
MAX_GIFTS = 32
MAX_TOTAL_WEIGHT = 255
POKE_BALL = 4
EVENT_LOCATION = 255
DAYCARE_LOCATION = 'Day Care'       # the receiving game's Day Care, where its Eggs are met
EGG_LEVEL = 5
BALLS = {'Master Ball': 1, 'Ultra Ball': 2, 'Great Ball': 3, 'Poké Ball': 4, 'Safari Ball': 5,
         'Net Ball': 6, 'Dive Ball': 7, 'Nest Ball': 8, 'Repeat Ball': 9, 'Timer Ball': 10,
         'Luxury Ball': 11, 'Premier Ball': 12}
BALL_NAMES = tables.Names('ball', {n: [b] for b, n in BALLS.items()})
RIBBONS = {'Champion': 67, 'Winning': 68, 'Victory': 69, 'Artist': 70, 'Effort': 71, 'Marine': 72,
           'Land': 73, 'Sky': 74, 'Country': 75, 'National': 76, 'Earth': 77, 'World': 78}
# PKHeX's PID/IV methods (PIDType) a card can use: the seed, the PID and
# whether that PID is never or always shiny.
METHODS = {
    'game': ('game', 'random'),             # CreateMon's own PID and IVs
    'DayCare': ('daycare', 'random'),       # an Egg's PID apart from its IVs, as breeding makes them
    'BACD_R': ('seed16', 'random'),
    'BACD_R_A': ('seed16', 'never'),
    'BACD_U': ('seed32', 'random'),
    'BACD_U_AX': ('seed32', 'never'),
    'BACD_RBCD': ('berry-fix', 'always'),
    'BACD_M': ('mystry', 'never'),
    'BACD_TA': ('table', 'never'),         # the shiny table entries of choice = "table" excepted
    'Method_2': ('method-2', 'random'),
    'Channel': ('channel', 'random'),
    'CXD': ('cxd', 'never'),
    'Method_1': ('stored', 'seed'),         # PID and IVs from the gift's own stored seed
    'Method_4': ('stored', 'seed'),
}
STORED_SEED = 'stored'
# The PCJP 5th anniversary table (PKHeX PCJPFifthAnniversary): eight entries
# of 125 in 1000, in this order, each a species index (GetIndex) and then
# without and with Wish; the first two, Pichu's, are shiny for 25 of their 125.
TABLE_ENTRIES = 8
WISH = 273
MAIL_ITEMS = range(121, 133)            # Orange Mail to Retro Mail
MAIL_WORDS = 9
MAIL_EMPTY_WORD = 0xFFFF
MAIL_AUTHOR_SIZE = 8
# The rules that take a value from a call of the LCG after the IVs (PKHeX
# GiftGender3): which call, and the bit it keeps.
CALL_RULES = {'D3': (0, '(call / 3) & 1'), 'S3': (0, '(call >> 3) & 1'),
              'S7': (0, '((call >> 7) & 1) ^ 1'), 'SG15': (1, 'call >> 15 of the second call')}
GENDERS = {'male': 0, 'female': 1}
MESSAGE_KEYS = ('received', 'offer', 'pc', 'already', 'refused')

# The engine's own messages, short to leave the card room. The Egg ones are
# used when every gift is an Egg. `refused` serves both a ROM the card was not
# built for and a full party and PC.
MESSAGES = {
    False: {
        'received': '{PLAYER} received {STR_VAR_1}!',
        'received_egg': '{PLAYER} received an EGG!',
        'offer': 'Take {STR_VAR_1}?',
        'offer_egg': 'Take a {STR_VAR_1} EGG?',
        'pc': 'Sent to the PC.',
        'already': 'Already received!',
        'refused': "It can't be received.",
    },
    True: {
        'received': '{PLAYER}は {STR_VAR_1}を\nうけとった！',
        'received_egg': '{PLAYER}は タマゴを\nうけとった！',
        'offer': '{STR_VAR_1}に しますか？',
        'offer_egg': '{STR_VAR_1}の タマゴに\nしますか？',
        'pc': 'パソコンに おくられた。',
        'already': 'もう うけとっています。',
        'refused': 'うけとれません。',
    },
}


class CardError(ValueError):
    pass


@dataclass
class Mail:
    """The Mail a gift holds, as the game keeps it in SaveBlock1 (struct
    Mail): Easy Chat word numbers, the author's name and trainer id."""
    words: list
    author: str
    author_id: int


@dataclass
class Rule:
    """A value that depends on the receiving game or on random numbers:
    `kind` is 'fixed' (value), 'language' (a value per gift language), 'pick'
    (values and weights, picked at random) or 'call' (values numbered by a
    CALL_RULES bit)."""
    kind: str
    value: object = None
    values: list = field(default_factory=list)
    weights: list = field(default_factory=list)
    by: str = ''


@dataclass
class Gift:
    weight: int
    species: tables.Species
    level: int = 0
    exact: bytes = b''               # the game's 80 bytes of an exact gift
    exact_fields: dict = None
    exact_path: object = None        # the .pk3 file an exact gift comes from
    egg: bool = False
    moves: list = None
    held_item: Rule = None
    origin: str = RECEIVING
    language: object = RECEIVING     # a language name, RECEIVING or a Rule
    nickname: object = None          # text, a Rule by language, or None
    ball: int = POKE_BALL
    met_location: object = EVENT_LOCATION   # a number or DAYCARE_LOCATION
    met_level: int = None
    fateful: bool = False
    ribbons: list = field(default_factory=list)
    method: str = 'game'
    trainer_name: Rule = None        # None: the player's
    trainer_gender: object = None    # Rule, 'player' or None
    trainer_id: object = 'player'    # a number, 'player' or (first, last)
    secret_id: object = None
    event: str = None                # the row of data/events.tsv it recreates
    seed: int = None                 # a stored-seed method's seed
    mail: Mail = None


@dataclass
class CardText:
    title: str
    subtitle: str
    body: list
    footer: list


@dataclass
class Card:
    path: Path
    label: str
    games: tuple
    languages: tuple
    choice: str
    texts: dict                      # False/True (Japanese): CardText
    messages: dict                   # False/True: {key: text}
    icon: int
    background: int
    flag_id: int
    id_number: int
    gifts: list

    def builds(self):
        """The builds this card is made for."""
        return [b for b in BUILDS if b.game in self.games and b.language in self.languages]


class _Reader:
    """Reads one table of the file, naming fields in its errors and
    rejecting keys it does not know."""

    def __init__(self, path, data, where=''):
        self.path, self.data, self.where = path, data, where
        if not isinstance(data, dict):
            self.fail('', 'must be a table')
        self.used = set()

    def name(self, key):
        return f'{self.where}.{key}' if self.where and key else self.where or key

    def fail(self, key, message):
        raise CardError(f'{self.path}: {self.name(key)}: {message}')

    def has(self, key):
        return key in self.data

    def get(self, key, kind=None, default=None, required=False):
        self.used.add(key)
        if key not in self.data:
            if required:
                self.fail(key, 'is missing')
            return default
        value = self.data[key]
        if kind is not None and not isinstance(value, kind) or isinstance(value, bool) and kind is int:
            names = {str: 'text', int: 'a whole number', bool: 'true or false', list: 'a list', dict: 'a table'}
            wanted = ' or '.join(names.get(k, k.__name__) for k in (kind if isinstance(kind, tuple) else (kind,)))
            self.fail(key, f'must be {wanted}, not {value!r}')
        return value

    def number(self, key, low, high, default=None, required=False):
        value = self.get(key, int, default, required)
        if value is not None and not low <= value <= high:
            self.fail(key, f'is {value}; it must be from {low} to {high}')
        return value

    def lookup(self, key, finder, value):
        try:
            return finder(value)
        except tables.UnknownName as error:
            self.fail(key, str(error))

    def child(self, key, default=None):
        value = self.get(key, dict)
        if value is None:
            return default
        return _Reader(self.path, value, self.name(key))

    def done(self):
        unknown = sorted(set(self.data) - self.used)
        if unknown:
            self.fail(unknown[0], 'is not a field this format knows (see the format in cardmaker/README.md)')


def _choices(reader, key, values):
    value = reader.get(key, str)
    if value is not None and value not in values:
        reader.fail(key, f'is {value!r}; it must be one of: {", ".join(values)}')
    return value


def _list(reader, key, allowed, default):
    value = reader.get(key, list, default)
    for item in value:
        if item not in allowed:
            reader.fail(key, f'has {item!r}; each must be one of: {", ".join(allowed)}')
    return tuple(value)


def _card_text(reader, japanese, has_id):
    """The card's texts, checked against what the games draw."""
    limits = (18, 13, 20) if japanese else (40, 40, 40)
    title = reader.get('title', str, required=True)
    subtitle = reader.get('subtitle', str, '')
    body = reader.get('body', list, [])
    footer = reader.get('footer', list, [])
    for key, lines, most in (('body', body, 4), ('footer', footer, 2)):
        if len(lines) > most:
            reader.fail(key, f'has {len(lines)} lines; a card has {most}')
        for line in lines:
            if not isinstance(line, str):
                reader.fail(key, f'lines are text, not {line!r}')
    checks = [('title', title, text.TITLE_WIDTH, limits[0]),
              ('subtitle', subtitle, text.SUBTITLE_WIDTH if has_id else text.TITLE_WIDTH, limits[1])]
    checks += [(f'body line {i + 1}', line, text.BODY_WIDTH, limits[2]) for i, line in enumerate(body)]
    checks += [(f'footer line {i + 1}', line, text.BODY_WIDTH, limits[2]) for i, line in enumerate(footer)]
    for key, line, room, limit in checks:
        try:
            text.check_card_line(line, japanese, room, limit)
        except text.TextError as error:
            reader.fail(key, str(error))
    reader.done()
    return CardText(title, subtitle, body, footer)


def _messages(reader, japanese):
    messages = dict(MESSAGES[japanese])
    if reader is None:
        return messages
    for key in MESSAGE_KEYS:
        value = reader.get(key, str)
        if value is not None:
            messages[key] = value
            if f'{key}_egg' in messages:
                messages[f'{key}_egg'] = value
    for key, value in messages.items():
        try:
            text.check_message(value, japanese)
        except text.TextError as error:
            reader.fail(key.removesuffix('_egg'), str(error))
    reader.done()
    return messages


def _rule(reader, key, convert, by_language=False):
    """A value written as itself, a table by language, {pick, weights} or
    {by, values}."""
    value = reader.get(key)
    if value is None:
        return None
    if isinstance(value, dict):
        sub = _Reader(reader.path, value, reader.name(key))
        if sub.has('pick'):
            values = [convert(sub, 'pick', v) for v in sub.get('pick', list)]
            weights = sub.get('weights', list, [1] * len(values))
            if len(weights) != len(values) or not all(isinstance(w, int) and w > 0 for w in weights):
                sub.fail('weights', f'needs one positive whole number for each of the {len(values)} choices')
            if sum(weights) > MAX_TOTAL_WEIGHT:
                sub.fail('weights', f'add up to {sum(weights)}; at most {MAX_TOTAL_WEIGHT}')
            sub.done()
            return Rule('pick', values=values, weights=weights)
        if sub.has('by'):
            by = _choices(sub, 'by', tuple(CALL_RULES))
            values = [convert(sub, 'values', v) for v in sub.get('values', list, required=True)]
            if len(values) != 2:
                sub.fail('values', 'needs two values: for the bit 0, then for the bit 1')
            sub.done()
            return Rule('call', values=values, by=by)
        if by_language:
            values = {}
            for language in value:
                if language not in LANGUAGE_NAMES:
                    sub.fail(language, f'is not a language; the languages are {", ".join(LANGUAGE_NAMES)}')
                values[language] = convert(sub, language, sub.get(language))
            return Rule('language', value=values)
        reader.fail(key, 'a table here needs `pick` (with `weights`) or `by` (with `values`)'
                    + (', or one entry per language' if by_language else ''))
    return Rule('fixed', value=convert(reader, key, value))


def _text_value(reader, key, value):
    if not isinstance(value, str):
        reader.fail(key, f'must be text, not {value!r}')
    return value


def _gift(reader, number, base):
    """One [[gift]], over the [pokemon] defaults (which an exact gift, being
    a whole Pokemon, does not take)."""
    data = {} if 'pk3' in reader.data else dict(base.data)
    data.update(reader.data)
    if isinstance(base.data.get('trainer'), dict) and isinstance(reader.data.get('trainer'), dict):
        data['trainer'] = {**base.data['trainer'], **reader.data['trainer']}
    gift = _Reader(reader.path, data, f'gift {number}')
    weight = gift.number('weight', 1, MAX_TOTAL_WEIGHT, 1)
    event = gift.get('event', str)
    if event is not None and event not in tables.EVENTS:
        gift.fail('event', f'{event!r} is not an event of data/events.tsv')

    pk3_path = gift.get('pk3', str)
    if pk3_path is not None:
        path = (reader.path.parent / pk3_path).resolve()
        try:
            plain, encrypted = pk3.decode(path.read_bytes())
        except OSError as error:
            gift.fail('pk3', f'cannot read {path}: {error.strerror}')
        except pk3.Pk3Error as error:
            gift.fail('pk3', f'{path}: {error}')
        values = pk3.fields(plain)
        species = tables.BY_INTERNAL.get(values['species'])
        if species is None:
            gift.fail('pk3', f'{path}: species number {values["species"]} is no Pokemon')
        for move in values['moves']:
            if move and move not in tables.MOVES:
                gift.fail('pk3', f'{path}: move number {move} is no move')
        if values['held_item'] and values['held_item'] not in tables.ITEMS:
            gift.fail('pk3', f'{path}: item number {values["held_item"]} is no item')
        if species.national in (tables.MEW, tables.DEOXYS) and not values['fateful'] and not values['egg']:
            gift.fail('pk3', f'{path}: {species.name.title()} needs the fateful encounter flag to obey its trainer')
        gift.done()
        return Gift(weight=weight, species=species, exact=encrypted, exact_fields=values, exact_path=path,
                    egg=values['egg'], event=event)

    species = gift.lookup('species', tables.species, gift.get('species', (str, int), required=True))
    egg = gift.get('egg', bool, False)
    level = gift.number('level', 1, 100, EGG_LEVEL if egg else None, required=not egg)
    if egg:
        if level != EGG_LEVEL:
            gift.fail('level', f'an Egg is level {EGG_LEVEL}')
        if not species.hatches:
            gift.fail('species', f'{species.name.title()} does not hatch from an Egg')
    elif level < species.lowest_level and not _official_level(event, species, level):
        gift.fail('level', f'{species.name.title()} cannot be below level {species.lowest_level}')

    moves = gift.get('moves', list)
    if moves is not None:
        if not 1 <= len(moves) <= 4:
            gift.fail('moves', f'has {len(moves)} moves; a Pokemon knows 1 to 4')
        moves = [gift.lookup('moves', tables.move, m) for m in moves]
        if 165 in moves:
            gift.fail('moves', 'Struggle cannot be learned')
        if len(set(moves)) != len(moves):
            gift.fail('moves', 'lists a move twice')

    def item(sub, key, value):
        if value == 'none':
            return 0
        number = sub.lookup(key, tables.item, value)
        if not tables.ITEMS[number][1]:
            sub.fail(key, f'{tables.ITEMS[number][0]} cannot be held')
        return number

    held_item = _rule(gift, 'held_item', item)

    origin = gift.get('origin', str, RECEIVING)
    if origin != RECEIVING and origin not in VERSIONS:
        gift.fail('origin', f'is {origin!r}; it must be {RECEIVING!r} or one of {", ".join(VERSIONS)}')
    language = gift.get('language', str, 'Japanese' if egg else RECEIVING)
    if language != RECEIVING and language not in LANGUAGE_NAMES:
        gift.fail('language', f'is {language!r}; it must be {RECEIVING!r} or one of {", ".join(LANGUAGE_NAMES)}')
    if egg and language != 'Japanese':
        gift.fail('language', 'an Egg is Japanese until it hatches, as the games make them')
    nickname = _rule(gift, 'nickname', _text_value, by_language=True)
    if nickname is not None and nickname.kind not in ('fixed', 'language'):
        gift.fail('nickname', 'is text, or a table of text by language')
    if egg and nickname is not None:
        gift.fail('nickname', 'an Egg is named EGG (タマゴ) until it hatches')

    ball_name = gift.get('ball', (str, int), 'Poké Ball')
    ball = gift.lookup('ball', BALL_NAMES.find, ball_name)
    method = gift.get('method', str, 'game')
    if method not in METHODS:
        gift.fail('method', f'is {method!r}; it must be one of {", ".join(METHODS)}')
    if method == 'DayCare':
        if not egg:
            gift.fail('method', 'DayCare makes Eggs, as the Day Care does: add `egg = true`')
        if origin != RECEIVING:
            gift.fail('origin', 'a DayCare Egg comes from the game that receives it')
        met_location = DAYCARE_LOCATION
        if gift.has('met_location'):
            gift.fail('met_location', "a DayCare Egg is met at the receiving game's Day Care")
    else:
        met_location = gift.number('met_location', 0, 255, EVENT_LOCATION)
    met_level = gift.number('met_level', 0, 100, 0 if egg else level)
    fateful = gift.get('fateful', bool, False)
    ribbons = list(_list(gift, 'ribbons', tuple(RIBBONS), []))
    if species.national in (tables.MEW, tables.DEOXYS) and not fateful and not egg:
        gift.fail('fateful', f'{species.name.title()} needs `fateful = true` to obey its trainer')

    shiny = _choices(gift, 'shiny', ('random', 'never', 'always'))
    if shiny is not None:
        implied = METHODS[method][1]
        upgraded = {('BACD_R', 'never'): 'BACD_R_A', ('BACD_U', 'never'): 'BACD_U_AX'}.get((method, shiny))
        if upgraded:
            method = upgraded
        elif shiny != implied:
            gift.fail('shiny', f'{method} makes {implied} shiny Pokemon, so it cannot be {shiny!r}')
    if method == 'Channel' and (held_item or origin != RECEIVING):
        gift.fail('method', 'Channel picks the held item and the game from its random numbers itself')
    seed = gift.number('seed', 0, 0xFFFFFFFF)
    if (seed is None) != (METHODS[method][0] != STORED_SEED):
        gift.fail('seed', f'goes with the stored-seed methods ({", ".join(m for m, v in METHODS.items() if v[0] == STORED_SEED)}), '
                          'and they need one')

    trainer = gift.child('trainer') or _Reader(reader.path, {}, f'gift {number}.trainer')
    trainer_name = _rule(trainer, 'name', _text_value, by_language=True)
    gender = trainer.get('gender', str)
    if gender is None:
        trainer_gender = None
    elif gender in GENDERS:
        trainer_gender = Rule('fixed', value=GENDERS[gender])
    elif gender in CALL_RULES:
        trainer_gender = Rule('call', values=[0, 1], by=gender)
    elif gender == 'player':
        trainer_gender = None
    else:
        trainer.fail('gender', f'is {gender!r}; it must be male, female, player or one of {", ".join(CALL_RULES)}')
    if method == 'Channel' and trainer_gender is not None:
        trainer.fail('gender', 'Channel picks the gender from its random numbers itself')
    trainer_id = trainer.get('id', (int, str, list), 'player')
    if isinstance(trainer_id, int):
        if not 0 <= trainer_id <= 0xFFFF:
            trainer.fail('id', 'must be from 0 to 65535')
    elif isinstance(trainer_id, list):
        if len(trainer_id) != 2 or not all(isinstance(v, int) for v in trainer_id) \
                or not 0 <= trainer_id[0] <= trainer_id[1] <= 0xFFFF:
            trainer.fail('id', 'a range is [first, last], two numbers from 0 to 65535')
        trainer_id = tuple(trainer_id)
    elif trainer_id != 'player':
        trainer.fail('id', "must be a number, [first, last] or 'player'")
    secret_id = trainer.number('secret_id', 0, 0xFFFF, None if trainer_id == 'player' else 0)
    if trainer_id == 'player' and secret_id is not None:
        trainer.fail('secret_id', "goes with a trainer id; with id = 'player' it is the player's")
    if method == 'Channel' and secret_id:
        trainer.fail('secret_id', 'Channel picks the secret id from its random numbers itself')
    trainer.done()
    mail = _mail(gift, held_item, egg, language, trainer_id, secret_id)
    gift.done()
    return Gift(weight=weight, species=species, level=level, egg=egg, moves=moves, held_item=held_item,
                origin=origin, language=language, nickname=nickname, ball=ball, met_location=met_location,
                met_level=met_level, fateful=fateful, ribbons=ribbons, method=method,
                trainer_name=trainer_name, trainer_gender=trainer_gender, trainer_id=trainer_id,
                secret_id=secret_id, event=event, seed=seed, mail=mail)


def _official_level(event, species, level):
    """Whether an official event gave this species at this level (the
    Gather More campaigns gave level 10 Electabuzz and Magmar, which the
    games' own evolutions reach at 30)."""
    row = tables.EVENTS.get(event)
    return row is not None and tables.species(row['species']) is species and int(row['level']) == level


def _mail(gift, held_item, egg, language, trainer_id, secret_id):
    """[gift.mail]: the Mail the gift's mail item carries, or None."""
    holds_mail = held_item is not None and any(v in MAIL_ITEMS for v in [held_item.value, *held_item.values])
    sub = gift.child('mail')
    if sub is None:
        if holds_mail:
            gift.fail('held_item', 'a mail item carries a Mail: add [gift.mail]')
        return None
    if not holds_mail or held_item.kind != 'fixed':
        gift.fail('mail', 'goes with a held_item that is one mail item')
    if egg:
        gift.fail('mail', 'an Egg holds nothing')
    if not isinstance(trainer_id, int):
        gift.fail('mail', "takes its author's trainer id from the gift's trainer.id, a number")
    words = []
    for word in sub.get('words', list, required=True):
        if not isinstance(word, str):
            sub.fail('words', f'are Easy Chat words or Pokemon names, not {word!r}')
        if word in tables.EASY_CHAT:
            words.append(tables.EASY_CHAT[word])
        else:
            words.append(sub.lookup('words', tables.species, word).internal)    # EC_GROUP_POKEMON is 0
    if not 1 <= len(words) <= MAIL_WORDS:
        sub.fail('words', f'has {len(words)} words; a Mail holds 1 to {MAIL_WORDS}')
    author = sub.get('author', str, required=True)
    japanese = language == 'Japanese'
    try:
        text.name_bytes(author, japanese, MAIL_AUTHOR_SIZE - 1 if not japanese else 5)
    except text.TextError as error:
        sub.fail('author', str(error))
    sub.done()
    return Mail(words=words + [MAIL_EMPTY_WORD] * (MAIL_WORDS - len(words)), author=author,
                author_id=trainer_id | (secret_id or 0) << 16)


def _check_shared(path, gifts):
    """The gift routine reads one method and trainer id per card, and keeps
    one value per call after the IVs."""
    recipes = [(i, g) for i, g in enumerate(gifts, 1) if not g.exact]
    if not recipes:
        return
    first_number, first = recipes[0]
    for number, gift in recipes[1:]:
        for name, key in (('method', _method_family), ('trainer id', 'trainer_id'), ('secret id', 'secret_id')):
            value = key(gift) if callable(key) else getattr(gift, key)
            if value != (key(first) if callable(key) else getattr(first, key)):
                raise CardError(f'{path}: gift {number}: its {name} differs from gift {first_number}\'s; '
                                f'the gifts of one card share their method, shininess, trainer id and secret id')
    calls = {}
    for number, gift in recipes:
        for name, rule in (('held_item', gift.held_item), ('trainer.name', gift.trainer_name),
                           ('trainer.gender', gift.trainer_gender)):
            if rule is not None and rule.kind == 'call':
                if first.method in ('game', 'DayCare', 'Channel', 'CXD'):
                    raise CardError(f'{path}: gift {number}.{name}: `by` takes a call after the IVs, '
                                    f'which method {first.method} does not have')
                call, _ = CALL_RULES[rule.by]
                if calls.setdefault(call, rule.by) != rule.by:
                    raise CardError(f'{path}: gift {number}.{name}: {rule.by} and {calls[call]} would both '
                                    f'read call {call + 1} after the IVs; one card keeps one value per call')


def _method_family(gift):
    """What the routine runs for a gift's method: the stored-seed methods are
    all one, their PID and IVs being worked out when the card is built."""
    return STORED_SEED if METHODS[gift.method][0] == STORED_SEED else gift.method


def table_index(species, moves):
    """A gift's entry in the 5th anniversary table (PKHeX GetIndex, then
    whether it has Wish)."""
    return ((species.national >> 2) + 1 & 3) * 2 + (WISH in (moves or []))


def _check_table(path, gifts):
    """choice = "table": the PCJP 5th anniversary eggs, whose entry the
    random numbers that make the Pokemon pick (asm/giftmon.s, F_TABLE)."""
    if len(gifts) != TABLE_ENTRIES:
        raise CardError(f'{path}: gift: the table has {TABLE_ENTRIES} entries; this card has {len(gifts)} gifts')
    for number, gift in enumerate(gifts, 1):
        if gift.exact or gift.method != 'BACD_TA':
            raise CardError(f'{path}: gift {number}.method: the table\'s gifts are made by BACD_TA')
        if table_index(gift.species, gift.moves) != number - 1:
            raise CardError(f'{path}: gift {number}: is not entry {number} of the table (Pichu, Bagon, Absol, '
                            'Ralts, each without then with Wish)')


def load(path):
    """The card described at `path`, checked; raises CardError."""
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except OSError as error:
        raise CardError(f'{path}: cannot read it: {error.strerror}')
    except tomllib.TOMLDecodeError as error:
        raise CardError(f'{path}: is not valid TOML: {error}')
    top = _Reader(path, data)
    label = top.get('label', str, required=True)
    if not label.strip() or any(c in '/\\:' or not c.isprintable() for c in label) or label.startswith('.'):
        top.fail('label', 'is the .wc3 file name: it cannot be empty, start with a dot or hold / \\ : '
                          'or a control character')
    games = _list(top, 'games', GAMES, list(GAMES))
    if not games:
        top.fail('games', f'lists no game; a card is for one or more of: {", ".join(GAMES)}')
    languages = _list(top, 'languages', LANGUAGE_NAMES, list(LANGUAGE_NAMES))
    if not languages:
        top.fail('languages', f'lists no language; a card is for one or more of: {", ".join(LANGUAGE_NAMES)}')
    choice = _choices(top, 'choice', ('player', 'random', 'table')) or 'player'

    card = top.child('card')
    if card is None:
        top.fail('card', 'is missing')
    flag_id = card.number('flag_id', 1, 0xFFFF, required=True)
    if flag_id in RESERVED_FLAGS:
        card.fail('flag_id', f'{flag_id} is reserved: 0 is no card, and 1000 to 1002 give the games\' '
                             'event tickets')
    id_number = card.number('id_number', 0, 0xFFFFFFFF, flag_id - 1000 if flag_id > 1000 else flag_id)
    background = card.number('background', 0, 7, 0)
    japanese_card = card.child('japanese')
    icon_value = card.get('icon', (str, int))

    base = top.child('pokemon') or _Reader(path, {}, 'pokemon')
    base.used.update(base.data)
    gift_tables = top.get('gift', list, required=True)
    if not 1 <= len(gift_tables) <= MAX_GIFTS:
        top.fail('gift', f'has {len(gift_tables)} gifts; a card has 1 to {MAX_GIFTS}')
    gifts = [_gift(_Reader(path, g, f'gift {i}'), i, base) for i, g in enumerate(gift_tables, 1)]
    if choice == 'random' and sum(g.weight for g in gifts) > MAX_TOTAL_WEIGHT:
        top.fail('gift', f'weights add up to {sum(g.weight for g in gifts)}; at most {MAX_TOTAL_WEIGHT}')
    if choice == 'table':
        _check_table(path, gifts)
    _check_shared(path, gifts)

    if icon_value is None:
        icon = tables.EGG if gifts[0].egg else gifts[0].species.internal
    elif isinstance(icon_value, str) and tables.key(icon_value) == 'egg':
        icon = tables.EGG
    else:
        icon = card.lookup('icon', tables.species, icon_value).internal

    has_id = id_number != 0
    texts = {}
    if any(language != 'Japanese' for language in languages):
        texts[False] = _card_text(card, False, has_id)
    else:
        for key in ('title', 'subtitle', 'body', 'footer'):
            card.used.add(key)
    if 'Japanese' in languages:
        if japanese_card is None:
            card.fail('japanese', "is needed for the Japanese games (or leave Japanese out of `languages`)")
        texts[True] = _card_text(japanese_card, True, has_id)
    card.done()

    messages_table = top.child('messages')
    japanese_messages = messages_table.child('japanese') if messages_table else None
    messages = {}
    if True in texts:
        messages[True] = _messages(japanese_messages, True)
    elif japanese_messages:
        japanese_messages.fail('', 'is for the Japanese games, which this card leaves out')
    if False in texts:
        messages[False] = _messages(messages_table, False)
    elif messages_table:
        messages_table.done()
    top.done()
    return Card(path=path, label=label, games=games, languages=languages, choice=choice, texts=texts,
                messages=messages, icon=icon, background=background, flag_id=flag_id, id_number=id_number,
                gifts=gifts)


def check_folder(cards):
    """Errors across the cards of one folder: labels and flag IDs used twice."""
    seen_flags, seen_labels = {}, {}
    for card in cards:
        for kind, key, seen in (('flag ID', card.flag_id, seen_flags), ('label', card.label, seen_labels)):
            if key in seen:
                raise CardError(f'{card.path}: card.flag_id: {kind} {key} is also used by {seen[key]}'
                                if kind == 'flag ID' else
                                f'{card.path}: label: {key!r} is also used by {seen[key]}')
            seen[key] = card.path
