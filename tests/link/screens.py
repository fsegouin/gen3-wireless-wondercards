"""Write a 240x160 PNG of each of the sender's screens to build/screens/: the
menu on each category and scrolled, sending, each kind of result (from real
Mystery Gift sessions with the receiving games in linkrig/), more results
waiting, four players, stopping, and the Wireless Adapter missing or lost.
Run with `gmake screens` after `gmake`.

The events, player names and counts are the ones of the approved designs
where the games allow it: the receiving games are English, so a player's
language reads ENG. Each picture is taken with what moves (the bands, the
arrows, the marker, the wireless icon) at its start, as the designs show it.
"""
import shutil
import sys

import test_link
from sender import (NO_ADAPTER_OPTIONS, ROOT, SENDER_ELF, SENDER_ROM, STATE_NO_ADAPTER, STATE_SENDING, Sender,
                    categories, events, menu_presses)
from test_link import (DEFAULT_EVENT, RECEIVERS, STOPPING_HINTS, Linger, SwitchOff, holding_default, named,
                       new_save, other_event, play, play_one, refused_event)

import kiosk_font  # noqa: E402  (on the path sender.py sets)

OUT = ROOT / 'build' / 'screens'
CAPTURES = []   # the names of the screens sessions must bring


def event_named(name):
    return next(number for number, event in enumerate(events()) if event.name == name)


def at_rest(kiosk):
    """Start what moves over: two frames on, the screen shows it at rest."""
    kiosk.write('sFrame', 0xFF)


class Capture:
    """An on_frame for test_link.play that writes the sender's screen once
    the condition holds, what moves at rest."""

    def __init__(self, name, condition):
        self.name, self.condition, self.step = name, condition, 0
        CAPTURES.append(name)

    def __call__(self, frame, kiosk, cores):
        if self.step == 3:
            return
        if self.step == 0:
            if self.condition(kiosk.screen()):
                at_rest(kiosk)
                self.step = 1
        elif self.step == 1:
            self.step = 2
        elif self.condition(kiosk.screen()):
            kiosk.write_png(OUT / f'{self.name}.png')
            self.step = 3
        else:
            self.step = 0


class Session:
    """An on_frame running several captures, and setting the counter once
    sending starts."""

    def __init__(self, *captures, delivered=None, then=None):
        self.captures, self.delivered, self.then, self.started = captures, delivered, then, False

    def __call__(self, frame, kiosk, cores):
        if not self.started and kiosk.state == STATE_SENDING:
            self.started = True
            if self.delivered is not None:
                kiosk.write('sDelivered', self.delivered, 2)
                kiosk.write('sRedraw', 1)
        if self.then:
            self.then(frame, kiosk, cores)
        for capture in self.captures:
            capture(frame, kiosk, cores)


def shot(kiosk, name):
    at_rest(kiosk)
    kiosk.run(2)
    kiosk.write_png(OUT / f'{name}.png')


def result(kind, first=None):
    return lambda screen: screen.box() == kind and first in (None, screen.message()[0])


def slug(category):
    """A category's name for a file name: 'US & EUROPE' is us_europe."""
    return '_'.join(''.join(c if c.isalnum() else ' ' for c in category.name.lower()).split())


def widest(category):
    """The category's event with the widest display name."""
    return max(range(category.first, category.first + category.count), key=lambda e: kiosk_font.width(events()[e].name))


def alone():
    """The screens the sender shows by itself."""
    kiosk = Sender()
    try:
        kiosk.settle()
        shot(kiosk, 'menu_first_category')
        for number, category in enumerate(categories()[1:], 2):
            kiosk.press('R')
            shot(kiosk, f'menu_category_{number}_{slug(category)}')
        kiosk.press('R')
    finally:
        kiosk.close()

    # Each section on its widest display name, the cursor on it.
    for number, category in enumerate(categories(), 1):
        kiosk = Sender()
        try:
            kiosk.press(*menu_presses(widest(category)))
            shot(kiosk, f'menu_widest_{number}_{slug(category)}')
        finally:
            kiosk.close()

    # Japanese mode: SELECT on the menu. The New York section has no card for
    # the Japanese games, the Japan section has.
    for name, event, then in [('menu_japanese', 0, ()),
                              ('menu_japanese_no_card', event_named('Dragon Week 2003'), ()),
                              ('menu_japanese_japan', event_named('Hado Regis 2005'), ()),
                              ('sending_waiting_japanese', event_named('Hado Regis 2005'), ('A',))]:
        kiosk = Sender()
        try:
            kiosk.press('SELECT', *menu_presses(event), *then)
            shot(kiosk, name)
        finally:
            kiosk.close()

    for name, event in [('menu_scrolled', 'Move Relearner/Deleter/Tutor'),
                        ('menu_last_event', events()[categories()[0].first + categories()[0].count - 1].name),
                        ('menu_short_list', 'Master Ball'),
                        ('menu_middle_of_list', 'Feebas Finder (Route 119)')]:
        kiosk = Sender()
        try:
            kiosk.press(*menu_presses(event_named(event)))
            shot(kiosk, name)
        finally:
            kiosk.close()

    kiosk = Sender()
    try:
        kiosk.press(*menu_presses(event_named('Decade Party Johto+Hoenn 2006')), 'A')
        shot(kiosk, 'sending_waiting')
        kiosk.write('sDelivered', 1234, 2)
        kiosk.write('gRfuFatalError', 1)
        kiosk.press()
        shot(kiosk, 'no_adapter_lost')
        kiosk.press('A')
        shot(kiosk, 'sending_resumed_four_digits')
    finally:
        kiosk.close()

    kiosk = Sender(NO_ADAPTER_OPTIONS)
    try:
        kiosk.press(*menu_presses(event_named('Evolve Eevee: Espeon/Umbreon')), 'A')
        kiosk.run_until(lambda: kiosk.state == STATE_NO_ADAPTER, 3 * 30)
        kiosk.press()
        shot(kiosk, 'no_adapter_missing')
    finally:
        kiosk.close()


def serving_all(count):
    """Whether the sender's server has started a session with count players."""
    return lambda kiosk: sum(kiosk.read('sServing', 4).to_bytes(4, 'little')) == count


def sessions():
    """The screens players' sessions bring."""
    firered, emerald, leafgreen = RECEIVERS[0], RECEIVERS[1], RECEIVERS[2]

    play_one(leafgreen, 'delivered', DEFAULT_EVENT, named(new_save(leafgreen), 'MAXIMUS'), 'receive.txt',
             on_frame=Session(Capture('sending_communicating', result('plain', 'Communicating with 1 player...')),
                              Capture('sending_delivered', result('delivered'))))

    # A card only for Emerald, to a LeafGreen game, while an Emerald game
    # that has it asks too.
    feebas = event_named('Feebas Finder (Route 119)')
    holding = play_one(emerald, 'holding_feebas', feebas, named(new_save(emerald), 'A'), 'receive.txt').save
    play('only_for_emerald', feebas, [(leafgreen, new_save(leafgreen), 'receive.txt'),
                                      (emerald, holding, 'receive_holding.txt')],
         on_frame=Session(Capture('sending_card_only_for_other_game', result('warning')),
                          Capture('sending_already_has_card', result('info')), delivered=3))

    play_one(emerald, 'only_for_frlg', refused_event(emerald), new_save(emerald), 'receive.txt',
             on_frame=Session(Capture('sending_card_only_for_other_games', result('warning'))))
    play_one(firered, 'declined', other_event(), holding_default(firered), 'toss_decline.txt',
             on_frame=Session(Capture('sending_kept_their_card', result('info'))))

    paused = set()
    play_one(firered, 'link_lost', DEFAULT_EVENT, new_save(firered), 'receive.txt',
             on_frame=Session(Capture('sending_link_lost', result('warning')), then=SwitchOff(paused, 120)),
             paused=paused)

    # The games stay linked a while after their sessions, for the sender to
    # show it.
    still = set()
    linger = Linger([firered, leafgreen], still, [120, 120])

    def stop(frame, kiosk, cores):
        if serving_all(2)(kiosk) and kiosk.state == STATE_SENDING and not kiosk.pending:
            kiosk.queue('B')
        linger(frame, kiosk, cores)

    play('stopping', DEFAULT_EVENT, [(firered, new_save(firered), 'receive.txt'),
                                     (leafgreen, new_save(leafgreen), 'receive.txt')],
         on_frame=Session(Capture('sending_stopping',
                                  lambda screen: screen.hints() == STOPPING_HINTS
                                  and result('plain', 'Finishing the deliveries under way...')(screen)),
                          Capture('sending_stopping_players_leaving',
                                  result('plain', 'Waiting for the linked players to leave...')),
                          delivered=27, then=stop), paused=still)

    # Results taken down at once: how things stand while players with a
    # result are still linked, leaving one after the other.
    four = RECEIVERS[:4]
    held = set()
    linger_four = Linger(four, held, [60, 110, 160, 210])

    def cut(frame, kiosk, cores):
        if kiosk.read('sRibbonCount'):
            kiosk.write('sRibbonTimer', 0x8000, 2)
        linger_four(frame, kiosk, cores)

    play('some_done', DEFAULT_EVENT, [(r, holding_default(r) if r is emerald else new_save(r),
                                       'receive_holding.txt' if r is emerald else 'receive.txt')
                                      for r in four],
         on_frame=Session(Capture('sending_four_players_some_done',
                                  lambda screen: screen.box() == 'plain' and screen.message()
                                  == ['All 4 places are taken.', 'Communicating with 3 players...']),
                          Capture('sending_waiting_for_more_players', result('plain', 'Waiting for more players...')),
                          delivered=11, then=cut), paused=held)

    play('four_players', DEFAULT_EVENT, [(r, new_save(r), 'receive.txt') for r in RECEIVERS[:4]],
         on_frame=Session(Capture('sending_four_players',
                                  lambda screen: screen.players() == 'PLAYERS 4/4' and screen.box() == 'plain'),
                          Capture('sending_more_waiting', lambda screen: screen.box() not in (None, 'plain')
                                  and screen.more()),
                          delivered=11))


def main():
    for path in [SENDER_ROM, SENDER_ELF] + [r.rom for r in RECEIVERS]:
        if not path.is_file():
            sys.exit(f'{path} is missing: run gmake, and set up linkrig/')
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    test_link.OUT = OUT / 'sessions'
    alone()
    sessions()
    for path in sorted(OUT.glob('*.png')):
        print(path.relative_to(ROOT))
    missing = [name for name in CAPTURES if not (OUT / f'{name}.png').is_file()]
    if missing:
        sys.exit('the sessions never showed: ' + ', '.join(missing))


if __name__ == '__main__':
    main()
