"""Every pick-up chain: each card linkrig/pickup.py checks, delivered by the
sender to each receiving build and handed over in game. test_link.py runs one
chain per card; this runs them all. Run with `gmake link-test-full`.
"""
import unittest

from test_link import PICKUP_CARDS, RECEIVERS, LinkTestCase, check_setup

setUpModule = check_setup


class PickupChains(LinkTestCase):
    def test_every_card_on_every_build(self):
        for receiver in RECEIVERS:
            for card, choice in PICKUP_CARDS:
                with self.subTest(f'{receiver.name} {card}'):
                    self.assertPickupChain(receiver, card, choice)


if __name__ == '__main__':
    unittest.main()
