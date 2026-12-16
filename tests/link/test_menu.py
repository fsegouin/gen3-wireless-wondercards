"""The sender's menu and screens, driven by its buttons in an emulator with no
receiving game, read from the picture it shows (sender.py). Part of
`gmake link-test`.
"""
import unittest

import sender
from sender import (LIST_ROWS, STATE_MENU, STATE_NO_ADAPTER, STATE_SENDING, Sender, categories, events,
                    games_line, marks, menu_presses, sending_hints)

import pack_cards

# Going down, the cursor moves to the 5th row of the list, then the list
# scrolls under it; going up, it stops at the 3rd row. Left and Right move a
# page of LIST_ROWS events and stop at the ends; Up and Down go round.
DOWN_ROW, UP_ROW = 4, 2


def number_line(position, count):
    width = max(2, len(str(count)))
    return f'No. {position + 1:0{width}} of {count:0{width}}'


class Menu:
    """Where the menu's cursor and list should be: a category's event and the
    first event its list shows, for each category."""

    def __init__(self):
        self.category = 0
        self.positions = [0] * len(categories())
        self.scrolls = [0] * len(categories())
        self.japanese = False       # the language SELECT switches

    @property
    def count(self):
        return categories()[self.category].count

    @property
    def shown(self):
        return min(self.count, LIST_ROWS)

    def step(self, down, wrap=True):
        c, position, scroll = self.category, self.positions[self.category], self.scrolls[self.category]
        if down:
            if position == self.count - 1:
                if wrap:
                    position = scroll = 0
            else:
                position += 1
                if position - scroll > DOWN_ROW and scroll < self.count - self.shown:
                    scroll += 1
        else:
            if position == 0:
                if wrap:
                    position, scroll = self.count - 1, self.count - self.shown
            else:
                position -= 1
                if position - scroll < UP_ROW and scroll > 0:
                    scroll -= 1
        self.positions[c], self.scrolls[c] = position, scroll

    def press(self, *buttons):
        for button in buttons:
            if button == 'SELECT':
                self.japanese = not self.japanese
            elif button in ('L', 'R'):
                self.category = (self.category + (1 if button == 'R' else -1)) % len(categories())
            elif button in ('UP', 'DOWN'):
                self.step(button == 'DOWN')
            elif button in ('LEFT', 'RIGHT'):
                for _ in range(self.shown):
                    self.step(button == 'RIGHT', wrap=False)
        return self

    @property
    def event(self):
        return categories()[self.category].first + self.positions[self.category]

    def can_send(self, event):
        """Whether a game of the menu's language has a card of the event."""
        return bool(marks(event, self.japanese))

    @property
    def hints(self):
        position, count = self.positions[self.category], self.count
        if self.can_send(self.event):
            send = '(A) Start sending'
        else:
            send = 'No Japanese cards' if self.japanese else 'No international cards'
        return [number_line(position, count), send, '(SELECT) JPN' if self.japanese else '(SELECT) ENG']




class SenderTestCase(unittest.TestCase):
    maxDiff = None
    options = sender.host.CORE_OPTIONS

    @classmethod
    def setUpClass(cls):
        if not sender.SENDER_ROM.is_file() or not sender.SENDER_ELF.is_file():
            raise unittest.SkipTest(f'{sender.SENDER_ROM} is missing: run gmake')

    def setUp(self):
        self.sender = Sender(self.options)
        self.addCleanup(lambda: self.sender.close())
        self.sender.settle()
        self.menu = Menu()

    def press(self, *buttons):
        """Press the buttons on the sender, and follow them on the menu."""
        self.sender.press(*buttons)
        self.menu.press(*buttons)
        return self.sender.screen()

    def assertMenuShows(self, menu=None, screen=None):
        """The screen shows the menu as it should be: its category, the
        events of its list with their games, the cursor, the arrows, and
        where the cursor's event is in the category."""
        menu = menu or self.menu
        screen = screen or self.sender.screen()
        category = categories()[menu.category]
        position, scroll = menu.positions[menu.category], menu.scrolls[menu.category]
        shown = [category.first + scroll + row for row in range(menu.shown)]
        self.assertEqual(screen.title(), pack_cards.heading(category.name))
        self.assertEqual(screen.pips(), [i == menu.category for i in range(len(categories()))])
        self.assertEqual(screen.rows(), [(events()[event].name, marks(event, menu.japanese)) for event in shown]
                         + [('', '')] * (LIST_ROWS - len(shown)))
        # An event no game of the language has a card for is dimmed.
        self.assertEqual(screen.dimmed(), [row for row, event in enumerate(shown) if not menu.can_send(event)])
        self.assertEqual(screen.cursor(), position - scroll)
        self.assertEqual(screen.arrows(), (scroll > 0, scroll + menu.shown < category.count))
        self.assertEqual(screen.hints(), menu.hints)

    def assertSendingShows(self, event, screen=None, japanese=False):
        screen = screen or self.sender.screen()
        self.assertEqual(screen.title(), 'NOW SENDING')
        self.assertEqual(screen.wireless(), 'pulse')
        self.assertEqual(screen.plate(), (events()[event].name, games_line(event, japanese)))
        self.assertEqual(screen.hints(), sending_hints(japanese))


def longest():
    return max(categories(), key=lambda c: c.count)


def shortest():
    return min(categories(), key=lambda c: c.count)


class MenuTest(SenderTestCase):

    def test_opens_on_the_first_event(self):
        self.assertEqual(self.sender.state, STATE_MENU)
        self.assertMenuShows()

    def test_l_and_r_go_through_every_category_and_wrap(self):
        for _ in categories():
            self.assertMenuShows(screen=self.press('R'))
        self.assertEqual(self.menu.category, 0)
        for _ in categories():
            self.assertMenuShows(screen=self.press('L'))

    def test_down_moves_the_cursor_then_scrolls_the_list(self):
        category = longest()
        self.assertGreater(category.count, 2 * LIST_ROWS)
        self.press(*menu_presses(category.first))
        rows = []
        for _ in range(category.count):
            screen = self.press('DOWN')
            self.assertMenuShows(screen=screen)
            rows.append((screen.cursor(), self.menu.scrolls[self.menu.category]))
        # Down the first rows, scrolling in the middle, down the last rows,
        # then round to the top.
        last_scroll = category.count - LIST_ROWS
        self.assertEqual(rows[:DOWN_ROW + 1], [(row, 0) for row in range(1, DOWN_ROW + 1)] + [(DOWN_ROW, 1)])
        self.assertEqual(rows[-LIST_ROWS + DOWN_ROW - 1:],
                         [(row, last_scroll) for row in range(DOWN_ROW, LIST_ROWS)] + [(0, 0)])

    def test_up_goes_round_to_the_end_then_scrolls_at_the_third_row(self):
        category = longest()
        self.press(*menu_presses(category.first))
        last_scroll = category.count - LIST_ROWS
        screen = self.press('UP')
        self.assertMenuShows(screen=screen)
        self.assertEqual((screen.cursor(), self.menu.positions[self.menu.category]), (LIST_ROWS - 1,
                                                                                       category.count - 1))
        for row in range(LIST_ROWS - 2, UP_ROW - 1, -1):
            screen = self.press('UP')
            self.assertEqual((screen.cursor(), self.menu.scrolls[self.menu.category]), (row, last_scroll))
        screen = self.press('UP')
        self.assertMenuShows(screen=screen)
        self.assertEqual((screen.cursor(), self.menu.scrolls[self.menu.category]), (UP_ROW, last_scroll - 1))

    def test_left_and_right_move_a_page_and_stop_at_the_ends(self):
        category = longest()
        self.press(*menu_presses(category.first))
        while self.menu.positions[self.menu.category] < category.count - 1:
            self.assertMenuShows(screen=self.press('RIGHT'))
        self.assertMenuShows(screen=self.press('RIGHT'))
        self.assertEqual(self.menu.positions[self.menu.category], category.count - 1)
        while self.menu.positions[self.menu.category] > 0:
            self.assertMenuShows(screen=self.press('LEFT'))
        self.assertMenuShows(screen=self.press('LEFT'))
        # From the middle of a page: the cursor keeps its row.
        self.press('DOWN', 'DOWN', 'DOWN', 'DOWN', 'DOWN', 'DOWN')
        row = self.sender.screen().cursor()
        screen = self.press('RIGHT')
        self.assertMenuShows(screen=screen)
        self.assertEqual(screen.cursor(), row)

    def test_a_list_shorter_than_the_window(self):
        category = shortest()
        self.assertLess(category.count, LIST_ROWS)
        self.press(*menu_presses(category.first))
        self.assertMenuShows()
        self.assertEqual(self.sender.screen().arrows(), (False, False))
        for buttons in (['DOWN'] * category.count, ['UP'] * category.count, ['RIGHT'], ['RIGHT'], ['LEFT']):
            for button in buttons:
                self.assertMenuShows(screen=self.press(button))
        self.assertEqual(self.menu.positions[self.menu.category], 0)

    def test_arrows_show_only_when_there_is_more(self):
        category = longest()
        self.press(*menu_presses(category.first))
        self.assertEqual(self.sender.screen().arrows(), (False, True))
        self.press(*['DOWN'] * LIST_ROWS)
        self.assertEqual(self.sender.screen().arrows(), (True, True))
        self.press(*['UP'] * (LIST_ROWS + 1))
        self.assertEqual(self.sender.screen().arrows(), (True, False))

    def test_every_row_shows_its_events_games(self):
        # Every event of every category on a row, with the codes of the
        # games the manifest gives it cards for.
        for _ in categories():
            category = categories()[self.menu.category]
            self.assertMenuShows()
            seen = set(range(self.menu.shown))
            while len(seen) < category.count:
                self.assertMenuShows(screen=self.press('RIGHT'))
                scroll = self.menu.scrolls[self.menu.category]
                seen |= set(range(scroll, scroll + self.menu.shown))
            self.press('R')

    def test_holding_down_repeats(self):
        # The first move when pressed, then one 30 frames on and every 10 after.
        self.press(*menu_presses(longest().first))
        mask = sender.host.InputScript._mask('DOWN')
        for _ in range(60):
            self.sender.core.run_frame(mask)
        self.sender.press()
        self.menu.press(*['DOWN'] * 5)
        self.assertMenuShows()

    def test_holding_down_shows_every_move(self):
        # Each move is drawn before the next one comes.
        self.press(*menu_presses(longest().first))
        mask = sender.host.InputScript._mask('DOWN')
        cursors = []
        for _ in range(120):
            self.sender.core.run_frame(mask)
            screen = self.sender.screen()
            if not cursors or cursors[-1] != (screen.cursor(), screen.rows()[0]):
                cursors.append((screen.cursor(), screen.rows()[0]))
        # Moves when pressed, then at frames 30, 40 ... 110: ten in all.
        self.assertEqual(len(cursors), 1 + 10)

    def test_each_category_remembers_its_position(self):
        self.press(*['DOWN'] * (DOWN_ROW + 3))
        self.press('L', 'UP')
        self.assertMenuShows(screen=self.press('R'))
        self.assertMenuShows(screen=self.press('L'))

    def test_every_event_is_shown_and_sent(self):
        for category in categories():
            for event in range(category.first, category.first + category.count):
                with self.subTest(events()[event].name):
                    self.assertEqual(self.menu.event, event)
                    self.assertMenuShows()
                    self.press('A')
                    self.assertEqual(self.sender.state, STATE_SENDING)
                    self.assertEqual(self.sender.selected_event, event)
                    self.assertSendingShows(event)
                    # Stopping returns to the event sent.
                    self.press('B')
                    self.assertEqual(self.sender.state, STATE_MENU)
                    self.assertMenuShows()
                    self.press('DOWN')
            self.press('R')


class LanguageTest(SenderTestCase):
    """SELECT switches between the international games and the Japanese
    ones, in the menu only: the rows' codes, the dimmed events and the hints
    follow it, in every section, until it is switched again."""

    def test_select_switches_the_language_in_every_section(self):
        self.assertMenuShows()
        self.assertMenuShows(screen=self.press('SELECT'))
        for _ in categories():
            self.assertMenuShows(screen=self.press('R'))
        self.assertMenuShows(screen=self.press('SELECT'))

    def test_every_row_shows_its_events_japanese_games(self):
        self.press('SELECT')
        for _ in categories():
            category = categories()[self.menu.category]
            self.assertMenuShows()
            seen = set(range(self.menu.shown))
            while len(seen) < category.count:
                self.assertMenuShows(screen=self.press('RIGHT'))
                scroll = self.menu.scrolls[self.menu.category]
                seen |= set(range(scroll, scroll + self.menu.shown))
            self.press('R')

    def test_an_event_without_a_japanese_card_is_not_sent(self):
        self.press('SELECT')
        event = next(e for e in range(len(events())) if not marks(e, japanese=True))
        self.press(*menu_presses(event))
        self.assertMenuShows()
        self.press('A')
        self.assertEqual(self.sender.state, STATE_MENU)
        self.assertMenuShows()

    def test_every_event_with_a_japanese_card_is_sent_for_japanese_games(self):
        self.press('SELECT')
        for category in categories():
            for event in range(category.first, category.first + category.count):
                if not marks(event, japanese=True):
                    self.press('DOWN')
                    continue
                with self.subTest(events()[event].name):
                    self.press('A')
                    self.assertEqual(self.sender.state, STATE_SENDING)
                    self.assertEqual(self.sender.selected_event, event)
                    self.assertSendingShows(event, japanese=True)
                    # Back in the menu, still in Japanese.
                    self.press('B')
                    self.assertMenuShows()
                    self.press('DOWN')
            self.press('R')

    def test_hint_lines_are_centred(self):
        # As far as the text's shadow, a column right, and halving allow.
        # The menu in English, in Japanese, on an event without a Japanese card
        # (New York), sending in Japanese (Japan), then in English.
        for buttons in [(), ('SELECT',), ('R',), ('R', 'A'), ('B', 'SELECT', 'A')]:
            with self.subTest(buttons):
                left, right = self.press(*buttons).hint_margins()
                self.assertLessEqual(abs(left - right), 2, (left, right))

    def test_the_language_changes_in_the_menu_only(self):
        self.press('A')
        self.sender.press('SELECT')
        self.assertSendingShows(self.menu.event)
        self.press('B')
        self.assertMenuShows()


class SendingTest(SenderTestCase):

    def test_waiting_for_players(self):
        screen = self.press('A')
        self.assertSendingShows(0, screen)
        self.assertEqual(screen.lamps(), ['off'] * 4)
        self.assertEqual(screen.players(), 'PLAYERS 0/4')
        self.assertEqual(screen.counter_label(), 'DELIVERED')
        self.assertEqual(screen.counter(), '000')
        self.assertEqual(screen.box(), 'plain')
        self.assertEqual(screen.message(), ['Waiting for players...', 'Players: open MYSTERY GIFT on your game.'])
        self.assertFalse(screen.more())

    def test_wireless_icon_pulses(self):
        # It lights one more arc every 16 frames, then starts again.
        self.press('A')
        arcs = []
        for _ in range(4 * 16 * 2):
            self.sender.run(1)
            arcs.append(self.sender.screen().wireless_arcs())
        self.assertNotIn(None, arcs)
        changes = [i for i in range(1, len(arcs)) if arcs[i] != arcs[i - 1]]
        self.assertGreaterEqual(len(changes), 6)
        self.assertTrue(all(b - a == 16 for a, b in zip(changes, changes[1:])), changes)
        self.assertTrue(all(arcs[i] == (arcs[i - 1] + 1) % 4 for i in changes), arcs)

    def test_games_an_event_is_only_for_are_centred(self):
        for event, entry in enumerate(events()):
            games = games_line(event)
            if len(games) == 1:
                with self.subTest(entry.name):
                    self.sender.close()
                    self.sender = Sender(self.options)
                    self.sender.press(*menu_presses(event), 'A')
                    screen = self.sender.screen()
                    self.assertSendingShows(event, screen)
                    left, right = screen.plate_games_extent()
                    self.assertLessEqual(abs((left + right) / 2 - sender.SCREEN_WIDTH / 2), 1)

    def test_counter_digits(self):
        # Every count ends on the same column, within DELIVERED under it.
        self.press('A')
        rights = set()
        for count, shown in [(7, '007'), (999, '999'), (1000, '1000'), (9999, '9999')]:
            with self.subTest(count):
                self.sender.write('sDelivered', count, 2)
                self.sender.write('sRedraw', 1)
                self.sender.press()
                screen = self.sender.screen()
                self.assertEqual(screen.counter(), shown)
                self.assertLessEqual(screen.counter_right(), screen.counter_label_right())
                rights.add(screen.counter_right())
        self.assertEqual(len(rights), 1, rights)

    def test_adapter_lost_while_sending(self):
        # The link manager reports a fatal error when the adapter stops
        # answering: the sender pauses, and resumes with its count once the
        # adapter answers again.
        self.press('DOWN', 'A')
        self.sender.write('sDelivered', 5, 2)
        self.sender.write('gRfuFatalError', 1)
        self.sender.press()
        self.assertEqual(self.sender.state, STATE_NO_ADAPTER)
        screen = self.sender.screen()
        self.assertEqual(screen.title(), 'NO ADAPTER')
        self.assertEqual(screen.wireless(), 'missing')
        self.assertEqual(screen.adapter(), ['The Wireless Adapter was disconnected.', 'Paused:', events()[1].name])
        self.assertEqual(screen.hints(), ['(A) Try again', '(B) List'])
        screen = self.press('A')
        self.assertEqual(self.sender.state, STATE_SENDING)
        self.assertSendingShows(1, screen)
        self.assertEqual(screen.counter(), '005')

    def test_adapter_lost_then_back_to_the_list(self):
        self.press('DOWN', 'A')
        self.sender.write('gRfuFatalError', 1)
        self.sender.press()
        self.press('B')
        self.assertEqual(self.sender.state, STATE_MENU)
        self.assertMenuShows()


# How long the sender takes to give up on a missing adapter: three tries
ADAPTER_FRAMES = 3 * 30


class NoAdapterTest(SenderTestCase):
    options = sender.NO_ADAPTER_OPTIONS

    def test_missing_adapter(self):
        self.assertMenuShows()
        # Each try to wake the adapter takes about half a second.
        self.press('DOWN', 'A')
        self.sender.run_until(lambda: self.sender.state == STATE_NO_ADAPTER, ADAPTER_FRAMES)
        self.sender.press()
        screen = self.sender.screen()
        self.assertEqual(screen.title(), 'NO ADAPTER')
        self.assertEqual(screen.wireless(), 'missing')
        self.assertEqual(screen.adapter(), ["The Wireless Adapter isn't connected.", 'Ready to send:',
                                            events()[1].name])
        self.assertEqual(screen.hints(), ['(A) Try again', '(B) List'])
        self.sender.press('A')
        self.sender.run(ADAPTER_FRAMES)
        self.assertEqual(self.sender.state, STATE_NO_ADAPTER)
        self.press('B')
        self.assertEqual(self.sender.state, STATE_MENU)
        self.assertMenuShows()


if __name__ == '__main__':
    unittest.main()
