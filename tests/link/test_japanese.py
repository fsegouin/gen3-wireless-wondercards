"""The sender in Japanese mode, against Japanese Emerald over the emulated
wireless link (linkrig/). Part of `gmake link-test`.

linkrig/link_jp.py runs its paths and checks what the games saved: a new game
receives the JAPAN section's first event, and the deliveryman hands over its
Pokemon, legal for PKHeX; the game asks again and keeps its card; a game
holding another card declines to replace it; English Emerald doesn't find the
sender in Japanese mode, nor Japanese Emerald in English mode. The tests here
run them, then play the receive, held and declined sessions again with the
sender in this process, to check the card the game saved byte for byte, the
message the game ends on (a hash of its message box, recorded after looking at
each screenshot) and what the sender's screen says to the Japanese player.

Japanese Emerald is a dump the user supplies (linkrig/README.md, "Japanese
Emerald"): when linkrig/check_rom.sh emerald_jp fails, the tests are skipped,
saying why. Everything they make goes to build/link-test-japanese/.
"""
import re
import shutil
import subprocess
import sys
import unittest

import test_link
from sender import RIG, ROOT, SENDER_ROM, events, menu_presses, sending_hints
from test_link import LinkTestCase, Receiver, card_file, play_one, ribbons, statuses

import gen3save  # noqa: E402

OUT = ROOT / 'build' / 'link-test-japanese'
LINK_JP_PATHS = ['receive', 'held', 'decline', 'english', 'japanese']

# The SHA-1 (first 16 digits) of Japanese Emerald's message box at the end of
# a session, by message, as looked at in the session's screenshot.
EMERALD_JP_SCREENS = {
    'had_card': '32eda05ed8ac8015',     # おなじ ふしぎなカードを すでに もっています
    'canceled': '52b5b6bd898efaf4',     # つうしんを キャンセル しました (the game's own message)
}
EMERALD_JP = Receiver('emerald_jp', RIG / 'roms' / 'emerald_jp.gba', RIG / 'inputs' / 'emerald_jp_new_save.txt',
                      'Japanese/Emerald', EMERALD_JP_SCREENS)
SCRIPTS = RIG / 'inputs'
# How the sender names a Japanese player: their name is in kana, which its
# font doesn't have.
WHO = 'A TRAINER (Emerald, JPN)'

_link_test_out = test_link.OUT


def setUpModule():
    if not SENDER_ROM.is_file():
        raise unittest.SkipTest(f'{SENDER_ROM} is missing: run gmake')
    check = subprocess.run([str(RIG / 'check_rom.sh'), 'emerald_jp'], capture_output=True, text=True)
    if check.returncode != 0:
        raise unittest.SkipTest(f'Japanese Emerald is not set up (linkrig/check_rom.sh emerald_jp): '
                                f'{check.stderr.strip()}')
    shutil.rmtree(OUT, ignore_errors=True)
    test_link.OUT = OUT / 'sessions'


def tearDownModule():
    test_link.OUT = _link_test_out


def japanese_event():
    """The JAPAN section's first event, the one link_jp.py sends too."""
    return next(number for number, event in enumerate(events()) if event.category == 'JAPAN')


def sender_presses(event):
    """Japanese mode, the event, then sending."""
    return ['SELECT', *menu_presses(event), 'A']


def until_result(script):
    """A copy of one of the rig's input scripts, under OUT, that ends on its
    `shot result` screenshot: the session then ends on the game's message,
    where the rig's script would go on to leave it."""
    lines = (SCRIPTS / script).read_text(encoding='utf-8').splitlines()
    end = next(i for i, line in enumerate(lines) if line.split('#')[0].split() == ['shot', 'result'])
    path = OUT / 'inputs' / script
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines[:end + 1]) + '\n', encoding='utf-8')
    return path


def new_japanese_save():
    """A new Japanese Emerald game's save with Mystery Gift enabled, made by
    link_jp.py's own function."""
    import link_jp
    out = OUT / 'new_save'
    out.mkdir(parents=True, exist_ok=True)
    with open(link_jp.new_save(str(EMERALD_JP.rom), 'emerald_jp', str(out)), 'rb') as f:
        return f.read()


def holding_another_card(save):
    """The save holding the Japanese card of WISHMKR Jirachi, as a wireless
    receive leaves it."""
    _, layout = gen3save.game_layout(str(EMERALD_JP.rom))
    held = gen3save.Save(save)
    wishmkr = next(number for number, event in enumerate(events()) if event.label == 'WISHMKR Jirachi 2004')
    gen3save.receive_wc3(held, layout, card_file(EMERALD_JP, wishmkr).read_bytes())
    return bytes(held.data)


class RigPaths(unittest.TestCase):
    """linkrig/link_jp.py's paths, each with every check it makes."""

    @classmethod
    def setUpClass(cls):
        run = subprocess.run([sys.executable, str(RIG / 'link_jp.py'), '--sender', str(SENDER_ROM),
                              '--out', str(OUT / 'link_jp')], capture_output=True, text=True)
        cls.output = run.stdout + run.stderr
        cls.checks = re.findall(r'^(PASS|FAIL) (\w+): (.*)$', run.stdout, re.M)

    def assertPath(self, path):
        checks = [(verdict, text) for verdict, where, text in self.checks if where == path]
        self.assertTrue(checks, f'link_jp.py checked nothing for {path}:\n{self.output}')
        self.assertEqual([text for verdict, text in checks if verdict == 'FAIL'], [], self.output)

    def test_receive_and_pick_up(self):
        self.assertPath('receive')

    def test_card_already_held(self):
        self.assertPath('held')

    def test_replacement_declined(self):
        self.assertPath('decline')

    def test_english_emerald_does_not_find_the_sender_in_japanese(self):
        self.assertPath('english')

    def test_japanese_emerald_does_not_find_the_sender_in_english(self):
        self.assertPath('japanese')

    def test_every_path_ran(self):
        self.assertEqual(sorted({where for _, where, _ in self.checks}), sorted(LINK_JP_PATHS), self.output)


class SenderSessions(LinkTestCase):
    """Japanese Emerald and the sender in this process, in Japanese mode."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.event = japanese_event()
        cls.new_save = new_japanese_save()
        cls.received = play_one(EMERALD_JP, 'receive', cls.event, cls.new_save,
                                SCRIPTS / 'emerald_jp_wireless_card.txt', sender_presses=sender_presses(cls.event))

    def assertSenderSays(self, outcome, ribbon):
        """The sender's result for the Japanese player, inside its box; every
        status true; every sending screen saying the Japanese games find it."""
        self.assertEqual(ribbons(outcome), [ribbon])
        for screen in outcome.sender:
            if screen.ribbon():
                self.assertFits(screen)
                self.assertEqual(screen.hints(), sending_hints(japanese=True))
        self.assertStatusesTrue(outcome.sender, japanese=True)

    def assertShows(self, outcome, message):
        self.assertEqual(outcome.message, EMERALD_JP_SCREENS[message],
                         f'Japanese Emerald ends on a message box hashing {outcome.message}, not the {message!r} '
                         f'one: see {outcome.screenshot}')

    def test_receives_the_card(self):
        # The Japanese card, 164 bytes, and its RAM script, byte for byte.
        self.assertReceived(EMERALD_JP, self.event, self.received.save)
        self.assertSenderSays(self.received, ('delivered', WHO, 'received the WONDER CARD!'))
        self.assertEqual(self.received.sender[-1].counter(), '001')
        self.assertEqual(statuses(self.received)[0],
                         ['Waiting for players...', 'Players: open MYSTERY GIFT on your game.'])

    def test_already_holds_the_card(self):
        start = self.received.save
        outcome = play_one(EMERALD_JP, 'held', self.event, start, until_result('emerald_jp_wireless_card_held.txt'),
                           sender_presses=sender_presses(self.event))
        self.assertEqual(outcome.save, start, 'the game saved')
        self.assertShows(outcome, 'had_card')
        self.assertSenderSays(outcome, ('info', WHO, 'already has this WONDER CARD.'))

    def test_declines_to_replace_its_card(self):
        start = holding_another_card(self.new_save)
        outcome = play_one(EMERALD_JP, 'declined', self.event, start,
                           until_result('emerald_jp_wireless_card_decline.txt'),
                           sender_presses=sender_presses(self.event))
        self.assertEqual(outcome.save, start, 'the game saved')
        # The game's own "communication canceled" message, in Japanese
        self.assertShows(outcome, 'canceled')
        self.assertSenderSays(outcome, ('info', WHO, 'kept the WONDER CARD they had.'))


if __name__ == '__main__':
    unittest.main()
