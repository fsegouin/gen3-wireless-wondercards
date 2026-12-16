"""Link tests: the built sender ROM against receiving Pokemon games, linked by
emulated Wireless Adapters (linkrig/).

Each test picks an event in the sender's menu with its buttons, plays
Mystery Gift sessions on the receiving games and checks what they saved
against the .wc3 files. Outcomes that leave the save as it was are told apart
by the message the game ends on: a hash of its message box, recorded after
looking at the screenshot. The sender's screen is read from its pictures
(sender.py): its message box must say what happened to each player. Pick-up
chains then have the game hand over the gift: the card maker's gifts are
checked as its own tests check them (against the event list, their random
numbers and PKHeX's verdict), GB-Link's item card with linkrig/pickup.py.
Every session writes its screenshots and the save it ended with under
build/link-test/.

They take several minutes and are kept apart from the packer's tests: run
`gmake link-test` after `gmake`, with linkrig/ set up (linkrig/README.md).
`gmake link-test-full` runs every pick-up chain (full_pickup_chains.py).
"""
import functools
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import unicodedata
import unittest
from pathlib import Path
from typing import NamedTuple

import sender
from sender import (RIG, ROOT, SENDER_ELF, SENDER_ROM, STATE_SENDING, WC3, Sender, games_line, menu_presses,
                    run_linked, sending_hints)

import gen3save  # noqa: E402
import host  # noqa: E402
import kiosk_font  # noqa: E402
import pack_cards  # noqa: E402
from cardmaker import rig as cardmaker_rig  # noqa: E402
from cardmaker.tests.test_rig import PickupChecks  # noqa: E402
from cardmaker.tests.test_rig import load as load_description  # noqa: E402

OUT = ROOT / 'build' / 'link-test'
INPUTS = Path(__file__).resolve().parent / 'inputs'
SAVE_SIZE = 0x20000

# The name the players are given: as wide as a name can be in the sender's
# font. And the language of the receiving builds, as the sender says it.
PLAYER = 'WWWWWWW'
LANGUAGE_CODE = 'ENG'

# The message box at the bottom of the screen, left of the arrow that blinks
# while the game waits for a button.
MESSAGE_ROWS = range(112, 160)
MESSAGE_WIDTH = 208

# The SHA-1 (first 16 digits) of the message box at the end of a session, by
# message, as looked at in the session's screenshot.
FRLG_SCREENS = {
    'cant_accept': 'cb235d1c11d8e267',  # You can't accept a WONDER CARD from this TRAINER.
    'had_card': '9ec70fc4041dacb0',     # You already had that WONDER CARD.
    'canceled': '533ada9cc6edbf01',     # Communication has been canceled. (the game's own message)
}
EMERALD_SCREENS = {
    'cant_accept': 'c1d47ba4f4794083',
    'had_card': '9276cdc51f5a4f16',
    'canceled': 'b4244ea2f4d10643',     # Communication has been canceled.
}


class Receiver(NamedTuple):
    name: str        # its output directory
    rom: Path
    new_save: Path   # the input script that starts a new game and saves
    folder: str      # its cards, under the wc3 directory
    screens: dict    # its messages' hashes, as FRLG_SCREENS

    @property
    def game(self):
        """The game's name, as the sender's screen says it."""
        return self.folder.split('/')[1].split()[0]


def frlg(name, folder):
    return Receiver(name, RIG / 'roms' / f'{name}.gba', RIG / 'inputs' / 'firered_new_save.txt',
                    folder, FRLG_SCREENS)


# The receiving builds; a new one needs its ROM in linkrig/roms/ and an entry
# here. FireRed and LeafGreen of both revisions play the same menus and show
# the same messages. The first MAX_CONNECTIONS connect to the sender at once
# in one test, so they mix games and revisions.
RECEIVERS = [
    frlg('firered', 'English/FireRed 1.0'),
    Receiver('emerald', RIG / 'roms' / 'emerald.gba', RIG / 'inputs' / 'emerald_new_save.txt',
             'English/Emerald', EMERALD_SCREENS),
    frlg('leafgreen', 'English/LeafGreen 1.0'),
    frlg('firered_rev1', 'English/FireRed 1.1'),
    frlg('leafgreen_rev1', 'English/LeafGreen 1.1'),
]

# How many games the sender serves at once: one per slot (gSlotWork).
MAX_CONNECTIONS = 4

# The sending screen's hints while stopping, to the international games,
# which these tests' games are
STOPPING_HINTS = sending_hints(stopping=True)

# The pick-up chains: (card, choice). A card is the card maker's description
# (its stem in cardmaker/events or cardmaker/extras) or, for GB-Link's item
# card, its entry in linkrig/cards.json, which names its .wc3. choice is the
# gift to take on a card that offers several, from 1.
PICKUP_CARDS = [
    ('wishmkr-jirachi', None),                  # DISCS
    ('aura-mew', None),                         # US & EUROPE
    ('mystry-mew', None),
    ('doel-deoxys', None),
    ('pokemon-box-eggs', 1),                    # EGGS: Swablu
    ('master-ball', None),                      # EXTRAS: GB-Link's
    ('pcny-halloween-2003-lv50', 3),            # NEW YORK: Wailord
    ('hado-regis-2005', 2),                     # JAPAN: a Japanese Regice
    ('gather-more-3a-2006', 4),                 # GATHER MORE: a Japanese Growlithe
    ('pcjp-fifth-anniversary-eggs', None),      # EGGS: the card picks at random
    ('pokepark-meowth-2005', None),             # JAPAN: holding Mail
    ('european-tenth-anniversary', 7),          # US & EUROPE: Lugia
    ('berry-fix-zigzagoon', None),              # DISCS
    ('starter-egg', None),                      # EXTRAS: the card maker's
]


def is_emerald(folder):
    return folder.endswith('/Emerald')


@functools.cache
def cards():
    """Every card in the tree, by folder and NFC label."""
    return {f'{language.name}/{game.name}': {unicodedata.normalize('NFC', path.stem): path
                                            for path in game.glob('*.wc3')}
            for language in WC3.iterdir() if language.is_dir()
            for game in language.iterdir() if game.is_dir()}


EVENTS = pack_cards.read_manifest(ROOT / 'cards' / 'events.tsv')
DEFAULT_EVENT = 0


def card_file(receiver, event):
    """The .wc3 file of the event's card for the receiver's build, or None."""
    return cards()[receiver.folder].get(EVENTS[event].label)


def is_description(card):
    """Whether a pick-up card is the card maker's, rather than a
    linkrig/cards.json entry."""
    return any((ROOT / 'cardmaker' / folder / f'{card}.toml').exists() for folder in ('events', 'extras'))


def pickup_event(card):
    """The manifest event of a pick-up card."""
    if is_description(card):
        label = load_description(card).label
    else:
        entries = json.loads((RIG / 'cards.json').read_text(encoding='utf-8'))
        label = Path(entries[card]['wc3']).stem
    label = unicodedata.normalize('NFC', label)
    return next(event for event, entry in enumerate(EVENTS) if entry.label == label)


def flag_id(path):
    return struct.unpack_from('<H', path.read_bytes(), 4)[0]


def other_event():
    """The first event after the default that every receiver has a card for,
    with a different flag ID from the default's card."""
    for event in range(DEFAULT_EVENT + 1, len(EVENTS)):
        if all(card_file(r, event) and flag_id(card_file(r, event)) != flag_id(card_file(r, DEFAULT_EVENT))
               for r in RECEIVERS):
            return event
    raise LookupError('no event to select besides the default')


def refused_event(receiver):
    """The first event made only for the other games: only for FireRed and
    LeafGreen if the receiver is Emerald, only for Emerald otherwise."""
    for event, entry in enumerate(EVENTS):
        if not any(entry.label in labels for folder, labels in cards().items()
                   if is_emerald(folder) == is_emerald(receiver.folder)):
            return event
    raise LookupError(f'no event without a card for {receiver.name}')


def per_receiver(make):
    """Memoise make(receiver) by receiver name."""
    made = {}

    @functools.wraps(make)
    def get(receiver):
        if receiver.name not in made:
            made[receiver.name] = make(receiver)
        return made[receiver.name]
    return get


def named(save, name):
    """The save with its player renamed: capital letters, as the games
    encode them (charmap.txt)."""
    save = gen3save.Save(save)
    block = bytearray(save.saveblock2())
    block[gen3save.PLAYER_NAME:gen3save.PLAYER_NAME + 8] = \
        bytes(0xBB + ord(c) - ord('A') for c in name).ljust(8, b'\xff')
    save.write_saveblock2(bytes(block))
    return bytes(save.data)


@per_receiver
def new_save(receiver):
    """A new game's save with Mystery Gift enabled, as linkrig/make_save.py
    makes it, its player named PLAYER."""
    out = OUT / receiver.name / 'new_save'
    out.mkdir(parents=True)
    core = host.Core(str(receiver.rom))
    try:
        host.run([core], [host.InputScript(str(receiver.new_save))], str(out))
        save = gen3save.Save(core.read_save(SAVE_SIZE))
    finally:
        core.close()
    _, layout = gen3save.game_layout(str(receiver.rom))
    save.write_saveblock1(gen3save.set_flag(save.saveblock1(), layout, layout['mystery_gift_flag']))
    return named(bytes(save.data), PLAYER)


class Outcome(NamedTuple):
    save: bytes      # the receiver's save at the end
    saved: Path      # where it is written
    message: str     # the hash of its message box at the end
    screenshot: Path
    sender: list     # the sender's screens during the session, in order (sender.Screen)


def play(name, event, sessions, on_frame=None, paused=(), sender_presses=None):
    """Link the sender to every receiver in sessions, [(receiver, save, input
    script)], at once, and return their outcomes. The sender is picked the
    event in its menu and started, or pressed sender_presses if given.
    on_frame(frame, sender, receiver cores), if given, runs after each frame;
    a receiver core in paused stops running."""
    out = OUT / name
    out.mkdir(parents=True)
    sender = Sender()
    cores = []
    try:
        for receiver, save, _ in sessions:
            path = out / f'{receiver.name}_start.sav'
            path.write_bytes(save)
            cores.append(host.Core(str(receiver.rom)))
            cores[-1].load_save(str(path))
        sender.queue(*(sender_presses if sender_presses is not None else menu_presses(event) + ['A']))
        screens = run_linked(sender, cores, [host.InputScript(str(INPUTS / script)) for _, _, script in sessions],
                             str(out), on_frame and (lambda frame: on_frame(frame, sender, cores)), paused)
        sender.write_png(out / 'sender_end.png')
        outcomes = []
        for core, (receiver, _, _) in zip(cores, sessions):
            save = core.read_save(SAVE_SIZE)
            saved = out / f'{receiver.name}_end.sav'
            saved.write_bytes(save)
            screenshot = out / f'{receiver.name}_end.png'
            core.write_png(str(screenshot))
            data, _, _, pitch = core.frame
            box = b''.join(data[y * pitch:y * pitch + MESSAGE_WIDTH * 2] for y in MESSAGE_ROWS)
            outcomes.append(Outcome(save, saved, hashlib.sha1(box).hexdigest()[:16], screenshot, screens))
        return outcomes
    finally:
        for core in [sender] + cores:
            core.close()


def play_one(receiver, name, event, save, script, **options):
    return play(f'{receiver.name}/{name}', event, [(receiver, save, script)], **options)[0]


@per_receiver
def receiving_default(receiver):
    """The outcome of a new game receiving the default event's card."""
    return play_one(receiver, 'default_event', DEFAULT_EVENT, new_save(receiver), 'receive.txt')


def holding_default(receiver):
    """The save after a new game received the default event's card."""
    return receiving_default(receiver).save


def saved_gift(receiver, save):
    """(card CRC, card, RAM script CRC, RAM script data) the save holds."""
    _, layout = gen3save.game_layout(str(receiver.rom))
    return gen3save.mystery_gift_data(gen3save.Save(save).saveblock1(), layout)


def expected_gift(path):
    """What a game saves from the sender for this .wc3 file, which holds the
    card and RAM script regions of a save: the file's own bytes, except where
    the packer changes the card (docs/development.md): it may give an
    icon-less card the icon its metadata keeps, and sets the send type to 2,
    which changes the card's CRC with it."""
    layout = pack_cards.LAYOUTS['Japanese' in path.parts]
    data = path.read_bytes()
    at = pack_cards.CARD_AT
    card = bytearray(data[at:at + layout.card_size])
    icon = data[layout.icon_at:layout.icon_at + 2]
    if not pack_cards.plausible_icon(struct.unpack('<H', card[2:4])[0]) \
            and pack_cards.plausible_icon(struct.unpack('<H', icon)[0]):
        card[2:4] = icon
    card[8] = card[8] & 0x3f | pack_cards.SEND_TYPE_ALLOWED_ALWAYS << 6
    script_crc, = struct.unpack_from('<I', data, layout.script_at)
    script = data[layout.script_at + 4:layout.script_at + 4 + pack_cards.RAM_SCRIPT_DATA_SIZE]
    return gen3save.crc16(card), bytes(card), script_crc, script


def check_setup():
    """Skip unless the ROM is built and the rig set up; start from an empty output."""
    if not WC3.is_dir():
        raise unittest.SkipTest(f'{WC3} is missing: run gmake')
    for path in [SENDER_ROM, SENDER_ELF] + [r.rom for r in RECEIVERS]:
        if not path.is_file():
            raise unittest.SkipTest(f'{path} is missing: run gmake, and set up linkrig/')
    shutil.rmtree(OUT, ignore_errors=True)


setUpModule = check_setup


class LinkTestCase(PickupChecks, unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        # What the card maker's pick-up checks read (PickupChecks).
        cls.expectations = json.loads((RIG / 'cards.json').read_text(encoding='utf-8'))
        _, _, cls.pickup = cardmaker_rig.modules()
        cls.verdicts = {}

    def assertFits(self, screen):
        """The message box's lines are in the box, the second clear of the
        marker that more results wait."""
        first, second = screen.message_extents()
        self.assertLessEqual(first, sender.LINE_RIGHT)
        self.assertLessEqual(second, sender.MORE[0] - kiosk_font.TEXT_GAP)

    def assertStatusesTrue(self, screens, japanese=False):
        """Every screen between results says what is true for its lamps, and
        counts its players as they do; and which games find the sender."""
        for screen in screens:
            if screen.box() == 'plain':
                self.assertIn(screen.hints(), (sending_hints(japanese), sending_hints(japanese, stopping=True)))
                stopping = screen.hints() == sending_hints(japanese, stopping=True)
                self.assertEqual(screen.message(), true_status(screen, stopping), screen.lamps())
                linked = sum(lamp != 'off' for lamp in screen.lamps())
                self.assertEqual(screen.players(), f'PLAYERS {linked}/{MAX_CONNECTIONS}')

    def assertReceived(self, receiver, event, save):
        path = card_file(receiver, event)
        self.assertIsNotNone(path, f'{EVENTS[event].name} has no card for {receiver.name}')
        self.assertEqual(saved_gift(receiver, save), expected_gift(path),
                         f'{receiver.name} did not save {path.relative_to(WC3)}')

    def assertPickupChain(self, receiver, card, choice=None):
        """Pick the card's event in the sender's menu and deliver it to a new
        game, then have the game hand over its gift and check it."""
        event = pickup_event(card)
        outcome = play_one(receiver, f'pickup_{card}', event, new_save(receiver), 'receive.txt')
        self.assertReceived(receiver, event, outcome.save)
        out = OUT / receiver.name / f'pickup_{card}' / 'pickup'
        if not is_description(card):
            run = subprocess.run([sys.executable, str(RIG / 'pickup.py'), '--receiver', str(receiver.rom),
                                  '--save', str(outcome.saved), '--card', card, '--keep-card', '--out', str(out)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, f'{receiver.name} {card} pick-up:\n{run.stdout}{run.stderr}')
            return
        # The card the sender delivered stays in the save: the deliveryman
        # hands over its gift. For an official event, PKHeX checks the save
        # the game wrote and check_pickup holds the gift to its verdict
        # (assertLegalEvent); the card maker's own tests cover the extras.
        result = cardmaker_rig.collect(receiver.name, None, out, choice=choice, start=outcome.save)
        if result.saved and self.official(card):
            for report in cardmaker_rig.legality([result.save_path], receiver.name):
                self.verdicts[Path(report['path']).resolve()] = [report]
        self.check_pickup((card, receiver.name, choice), result)


def ribbons(outcome):
    """The sender's result ribbons during the session, each once, in order."""
    found = []
    for screen in outcome.sender:
        ribbon = screen.ribbon()
        if ribbon and (not found or found[-1] != ribbon):
            found.append(ribbon)
    return found


def who(receiver, player=PLAYER):
    """How the sender's message box names the receiver's player."""
    return f'TRAINER {player} ({receiver.game}, {LANGUAGE_CODE})'


def statuses(outcome):
    """What the sender's message box said between results, each once, in order."""
    found = []
    for screen in outcome.sender:
        if screen.box() == 'plain' and (not found or found[-1] != screen.message()):
            found.append(screen.message())
    return found


def true_status(screen, stopping):
    """What the message box must say between results, from the lamps the
    same picture shows: a player is linked while their lamp is lit, and
    communicating until their result is in."""
    lamps = screen.lamps()
    players = sum(lamp != 'off' for lamp in lamps)
    communicating = lamps.count('on')
    line = f'Communicating with {communicating} player{"" if communicating == 1 else "s"}...'
    if stopping:
        return ['Finishing the deliveries under way...' if communicating else
                'Waiting for the linked players to leave...', "New players can't join."]
    if players == 0:
        return ['Waiting for players...', 'Players: open MYSTERY GIFT on your game.']
    if players < MAX_CONNECTIONS:
        return [line if communicating else 'Waiting for more players...', 'Players: open MYSTERY GIFT on your game.']
    return ['All 4 places are taken.', line if communicating else 'A place frees up when a player leaves.']


def delayed(script, frames, name):
    """A copy of the input script under OUT that first waits the frames."""
    path = OUT / 'inputs' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'wait {frames}\n' + (INPUTS / script).read_text())
    return path


class Once:
    """Calls the function the first time the condition holds, from on_frame."""

    def __init__(self, condition, action):
        self.condition, self.action, self.done = condition, action, False

    def __call__(self, frame, sender, cores):
        if not self.done and self.condition(sender):
            self.done = True
            self.action(sender, cores)


def serving(sender):
    """Whether the sender's server has started a session with a player."""
    return sender.read('sServing') != 0


# Where the sender's server keeps a player's game data (MgLinkGameData): in
# its slot's work, gSlotWork[slot] (struct MgWork), at server.linkGameData.
SLOT_WORK_SIZE = 0x8000
GAME_DATA = 0x0B18 + 0x71C
GAME_DATA_SIZE = 0x64
GAME_CODE = 0x5C
REVISION = 0x60


class Staged:
    """An on_frame that changes the player's game data in the sender, as
    change(bytearray) does, the frame its server copies it in: the server
    runs one command of its script a frame, so it checks the changed data
    from the next. Real games send what the changes stand for: another
    revision, a game code none of the three games has, data the check
    refuses."""

    def __init__(self, change):
        self.change, self.done = change, False

    def __call__(self, frame, sender, cores):
        if self.done:
            return
        for slot in range(MAX_CONNECTIONS):
            offset = slot * SLOT_WORK_SIZE + GAME_DATA
            data = bytearray(sender.read_bytes('gSlotWork', GAME_DATA_SIZE, offset))
            if data[GAME_CODE]:
                self.change(data)
                sender.write_bytes('gSlotWork', data, offset)
                self.done = True


class LinkTest(LinkTestCase):

    def assertShows(self, receiver, outcome, message):
        self.assertEqual(outcome.message, receiver.screens[message],
                         f'{receiver.name} ends on a message box hashing {outcome.message}, not the '
                         f'{message!r} one: see {outcome.screenshot}')

    def assertRibbon(self, outcome, ribbon):
        self.assertEqual(ribbons(outcome), [ribbon], f'the sender ends on {outcome.sender[-1].message()}')
        for screen in outcome.sender:
            if screen.ribbon():
                self.assertFits(screen)
        self.assertStatusesTrue(outcome.sender)

    def assertDelivered(self, receiver, outcome):
        self.assertRibbon(outcome, ('delivered', who(receiver), 'received the WONDER CARD!'))
        self.assertIn('delivered', [lamp for screen in outcome.sender for lamp in screen.lamps()])
        self.assertEqual(outcome.sender[-1].counter(), '001')

    def test_default_event_delivered(self):
        # The menu opens on the default event: A alone sends it.
        self.assertEqual(menu_presses(DEFAULT_EVENT), [])
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                outcome = receiving_default(receiver)
                self.assertReceived(receiver, DEFAULT_EVENT, outcome.save)
                self.assertDelivered(receiver, outcome)
                waiting = ['Waiting for players...', 'Players: open MYSTERY GIFT on your game.']
                self.assertEqual(statuses(outcome)[0], waiting)
                self.assertIn(['Communicating with 1 player...', waiting[1]], statuses(outcome))

    def test_selected_event_delivered(self):
        event = other_event()
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                outcome = play_one(receiver, 'other_event', event, new_save(receiver), 'receive.txt')
                self.assertReceived(receiver, event, outcome.save)
                self.assertEqual(outcome.sender[-1].plate()[0], EVENTS[event].name)
                self.assertDelivered(receiver, outcome)

    def test_event_without_a_card_for_the_game_is_refused(self):
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                event = refused_event(receiver)
                self.assertIsNone(card_file(receiver, event))
                start = new_save(receiver)
                outcome = play_one(receiver, 'refused_event', event, start, 'receive.txt')
                self.assertEqual(outcome.save, start, 'the game saved')
                self.assertShows(receiver, outcome, 'cant_accept')
                reason = f"can't receive it: {games_line(event)[0]}."
                self.assertRibbon(outcome, ('warning', who(receiver), reason))
                self.assertEqual(outcome.sender[-1].counter(), '000')

    def test_same_card_again(self):
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                start = holding_default(receiver)
                outcome = play_one(receiver, 'same_card', DEFAULT_EVENT, start, 'receive_holding.txt')
                self.assertEqual(outcome.save, start, 'the game saved')
                self.assertShows(receiver, outcome, 'had_card')
                self.assertRibbon(outcome, ('info', who(receiver), 'already has this WONDER CARD.'))

    def test_different_card_replaces_the_one_held_if_the_player_agrees(self):
        event = other_event()
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                outcome = play_one(receiver, 'toss_accepted', event, holding_default(receiver), 'toss_accept.txt')
                self.assertReceived(receiver, event, outcome.save)
                self.assertDelivered(receiver, outcome)

    def test_different_card_not_delivered_if_the_player_declines(self):
        event = other_event()
        for receiver in RECEIVERS:
            with self.subTest(receiver.name):
                start = holding_default(receiver)
                outcome = play_one(receiver, 'toss_declined', event, start, 'toss_decline.txt')
                self.assertEqual(outcome.save, start, 'the game saved')
                self.assertShows(receiver, outcome, 'canceled')
                self.assertRibbon(outcome, ('info', who(receiver), 'kept the WONDER CARD they had.'))

    def test_variants_differ_between_builds(self):
        # Otherwise a build could pass by receiving another build's variant.
        gifts = [expected_gift(card_file(r, DEFAULT_EVENT)) for r in RECEIVERS]
        self.assertEqual(len(set(gifts)), len(gifts))

    def test_connections_at_once_each_get_their_build_variant(self):
        receivers = RECEIVERS[:MAX_CONNECTIONS]
        self.assertEqual(len(receivers), MAX_CONNECTIONS)
        shown = []  # [its place in the queue, the ribbon, the frames it was up]

        def watch(frame, sender, cores):
            if sender.read('sRibbonCount') == 0:
                return
            first = sender.read('sRibbonFirst')
            if not shown or shown[-1][0] != first:
                shown.append([first, None, 0])
            # The screen shows what was drawn a frame late: the last look counts.
            shown[-1][1:] = [sender.screen().ribbon(), shown[-1][2] + 1]

        outcomes = play('at_once', DEFAULT_EVENT, [(r, new_save(r), 'receive.txt') for r in receivers], watch)
        for receiver, outcome in zip(receivers, outcomes):
            with self.subTest(receiver.name):
                self.assertReceived(receiver, DEFAULT_EVENT, outcome.save)
        screens = outcomes[0].sender
        self.assertIn('PLAYERS 4/4', [s.players() for s in screens])
        self.assertIn(['All 4 places are taken.', 'Communicating with 4 players...'], statuses(outcomes[0]))
        self.assertEqual(screens[-1].counter(), '004')
        # Each result had its message, up long enough to read.
        self.assertEqual(sorted(ribbon for _, ribbon, _ in shown),
                         sorted(('delivered', who(r), 'received the WONDER CARD!') for r in receivers))
        self.assertTrue(all(frames >= 60 for _, _, frames in shown), shown)
        # More results waited behind the one shown, and the marker said so,
        # clear of the text.
        self.assertTrue(any(s.more() for s in screens))
        for screen in screens:
            if screen.ribbon():
                self.assertFits(screen)
        self.assertStatusesTrue(screens)

    def test_statuses_while_some_players_have_their_result(self):
        # Each result is taken down the frame it is up, so the message box
        # says how things stand while players with a result are still
        # linked, as it does once a result has been read. The Emerald game
        # already has the card: its result comes first.
        receivers = RECEIVERS[:MAX_CONNECTIONS]
        emerald = RECEIVERS[1]

        def cut(frame, sender, cores):
            if sender.read('sRibbonCount'):
                sender.write('sRibbonTimer', 0x8000, 2)   # past any time a result stays up

        outcomes = play('statuses', DEFAULT_EVENT,
                        [(r, holding_default(r) if r is emerald else new_save(r),
                          'receive_holding.txt' if r is emerald else 'receive.txt') for r in receivers], cut)
        screens = outcomes[0].sender
        self.assertStatusesTrue(screens)
        shown = statuses(outcomes[0])
        self.assertIn(['All 4 places are taken.', 'Communicating with 3 players...'], shown)
        self.assertIn(['Waiting for more players...', 'Players: open MYSTERY GIFT on your game.'], shown)
        # Players with a result and players still communicating at once
        mixed = [s for s in screens if s.box() == 'plain' and 'on' in s.lamps()
                 and {'delivered', 'info'} & set(s.lamps())]
        self.assertTrue(mixed)

    def test_link_lost_during_a_delivery(self):
        receiver = RECEIVERS[0]
        start = new_save(receiver)
        paused = set()
        started = []

        # The game is switched off two seconds into the session, once its
        # game data has come.
        def on_frame(frame, sender, cores):
            if not started and serving(sender):
                started.append(frame)
            if started and frame == started[0] + 120:
                paused.add(cores[0])

        outcome = play_one(receiver, 'link_lost', DEFAULT_EVENT, start, 'receive.txt',
                           on_frame=on_frame, paused=paused)
        self.assertEqual(outcome.save, start, 'the game saved')
        self.assertRibbon(outcome, ('warning', who(receiver), 'lost the link before the end.'))
        self.assertEqual(outcome.sender[-1].counter(), '000')

    def test_link_lost_before_the_game_says_which_it_is(self):
        receiver = RECEIVERS[0]
        start = new_save(receiver)
        paused = set()

        # The game is switched off the frame its session starts, before
        # its game data comes.
        def on_frame(frame, sender, cores):
            if serving(sender):
                paused.add(cores[0])

        outcome = play_one(receiver, 'link_lost_early', DEFAULT_EVENT, start, 'receive.txt',
                           on_frame=on_frame, paused=paused)
        self.assertEqual(outcome.save, start, 'the game saved')
        self.assertRibbon(outcome, ('warning', 'A TRAINER (game not known)', 'lost the link before the end.'))

    def assertStagedRefusal(self, name, change, first, second):
        receiver = RECEIVERS[0]
        start = new_save(receiver)
        staged = Staged(change)
        outcome = play_one(receiver, name, DEFAULT_EVENT, start, 'receive.txt', on_frame=staged)
        self.assertTrue(staged.done, 'the game data never came')
        self.assertEqual(outcome.save, start, 'the game saved')
        self.assertShows(receiver, outcome, 'cant_accept')
        self.assertRibbon(outcome, ('warning', first, second))
        self.assertEqual(outcome.sender[-1].counter(), '000')

    def test_revision_without_a_card_is_refused(self):
        def revision_2(data):
            data[REVISION] = 2

        self.assertStagedRefusal('no_card_for_revision', revision_2, who(RECEIVERS[0]),
                                 "can't receive it: no card for this version.")

    def test_game_none_of_the_three_is_refused(self):
        # The default event is for all three games, so the message names the
        # game by its code; W is the font's widest letter, E says English.
        def other_game(data):
            data[GAME_CODE:GAME_CODE + 4] = b'WWWE'

        self.assertStagedRefusal('other_game', other_game, f'TRAINER {PLAYER} (WWWE, {LANGUAGE_CODE})',
                                 "can't receive it on WWWE.")

    def test_game_data_the_check_refuses(self):
        def invalid(data):
            data[0:4] = bytes(4)   # validationVar

        self.assertStagedRefusal('invalid_game_data', invalid, who(RECEIVERS[0]), "can't receive WONDER CARDS.")

    def test_stopping_during_a_delivery_lets_it_finish(self):
        # The second game looks for the sender once it is stopping: it must
        # find none.
        first, late = RECEIVERS[0], RECEIVERS[2]
        late_start = new_save(late)
        stop = Once(serving, lambda sender, cores: sender.queue('B'))
        outcomes = play('stop_during_delivery', DEFAULT_EVENT,
                        [(first, new_save(first), 'receive.txt'),
                         (late, late_start, delayed('receive.txt', 600, 'late_receive.txt'))], stop)
        self.assertReceived(first, DEFAULT_EVENT, outcomes[0].save)
        self.assertEqual(outcomes[1].save, late_start, 'the late game saved')
        screens = outcomes[0].sender
        stopping = [s for s in screens if s.hints() == STOPPING_HINTS]
        self.assertTrue(stopping)
        self.assertIn(['Finishing the deliveries under way...', "New players can't join."],
                      [s.message() for s in stopping if s.box() == 'plain'])
        self.assertIn(('delivered', who(first), 'received the WONDER CARD!'), [s.ribbon() for s in stopping])
        self.assertTrue(all(s.players() in ('PLAYERS 0/4', 'PLAYERS 1/4') for s in screens if s.players()))
        self.assertStatusesTrue(screens)
        # Back on the menu, on the event sent.
        last = screens[-1]
        self.assertEqual(last.hints()[1], '(A) Start sending')
        self.assertEqual(last.rows()[last.cursor()][0], EVENTS[DEFAULT_EVENT].name)

    def test_stopping_waits_for_linked_players_to_leave(self):
        # Stopped while two games are served: both finish, and the sender
        # says so until the last has left, its lamp in its result's colour.
        receivers = [RECEIVERS[0], RECEIVERS[2]]
        stop = Once(lambda sender: sum(sender.read_bytes('sServing', MAX_CONNECTIONS)) == 2,
                    lambda sender, cores: sender.queue('B'))
        outcomes = play('stop_two', DEFAULT_EVENT, [(r, new_save(r), 'receive.txt') for r in receivers], stop)
        for receiver, outcome in zip(receivers, outcomes):
            with self.subTest(receiver.name):
                self.assertReceived(receiver, DEFAULT_EVENT, outcome.save)
        screens = outcomes[0].sender
        self.assertStatusesTrue(screens)
        stopping = [s for s in screens if s.hints() == STOPPING_HINTS and s.box() == 'plain']
        self.assertIn(['Finishing the deliveries under way...', "New players can't join."],
                      [s.message() for s in stopping])
        leaving = [s for s in stopping if s.message()[0] == 'Waiting for the linked players to leave...']
        self.assertTrue(leaving)
        self.assertTrue(all('delivered' in s.lamps() and 'on' not in s.lamps() for s in leaving))
        self.assertEqual(screens[-1].hints()[1], '(A) Start sending')

    def test_second_event_after_stopping(self):
        first, second = RECEIVERS[0], RECEIVERS[2]
        event = other_event()

        def restart(sender, cores):
            sender.queue('B', *menu_presses(event), 'A')

        # Once the first game has its card and has left, stop and send the
        # other event, which the second game asks for later.
        on_frame = Once(lambda sender: sender.read('sDelivered', 2) == 1 and sender.read('gRfuConnected') == 0,
                        restart)
        outcomes = play('second_event', DEFAULT_EVENT,
                        [(first, new_save(first), 'receive.txt'),
                         (second, new_save(second), delayed('receive.txt', 1500, 'later_receive.txt'))], on_frame)
        self.assertReceived(first, DEFAULT_EVENT, outcomes[0].save)
        self.assertReceived(second, event, outcomes[1].save)
        last = outcomes[0].sender[-1]
        self.assertEqual(last.plate()[0], EVENTS[event].name)
        self.assertEqual(last.counter(), '001')  # counted afresh for the new event

    def test_counter_past_999(self):
        receiver = RECEIVERS[0]
        for count, shown in [(999, '1000'), (9999, '9999')]:
            with self.subTest(count):
                start = Once(lambda sender: sender.state == STATE_SENDING,
                             lambda sender, cores, count=count: sender.write('sDelivered', count, 2))
                outcome = play_one(receiver, f'counter_{count}', DEFAULT_EVENT, new_save(receiver), 'receive.txt',
                                   on_frame=start)
                self.assertReceived(receiver, DEFAULT_EVENT, outcome.save)
                self.assertEqual(outcome.sender[-1].counter(), shown)

    def test_pickup_chains(self):
        # Every card and every build, each card once: full_pickup_chains.py
        # runs every card on every build.
        for index, (card, choice) in enumerate(PICKUP_CARDS):
            receiver = RECEIVERS[index % len(RECEIVERS)]
            with self.subTest(f'{receiver.name} {card}'):
                self.assertPickupChain(receiver, card, choice)


if __name__ == '__main__':
    unittest.main()
