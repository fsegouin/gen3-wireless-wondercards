"""Fast tests of the card maker: reading and checking descriptions, text
encoding, the gift data block, .wc3 output, and that the project's packer
(tools/pack_cards.py) takes every file the builder writes.

Run from the repository's root:  python3 -m unittest cardmaker.tests.test_cards
"""

import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cardmaker import builder, datablock, description, native, pk3, roms, script, tables, text, wc3
from cardmaker.tests import sample_pk3

ROOT = Path(__file__).resolve().parents[2]
CARDMAKER = ROOT / 'cardmaker'
EVENTS = CARDMAKER / 'events'
EXTRAS = CARDMAKER / 'extras'
WORK = CARDMAKER / 'build' / 'tests'
UPSTREAM_WC3 = ROOT / 'external' / 'gblink-wondercards' / 'wc3'

sys.path.insert(0, str(ROOT / 'tools'))
import pack_cards  # noqa: E402

MINIMAL = '''
label = "Test Card"
languages = ["English"]
[card]
title = "TEST CARD"
flag_id = 1200
[[gift]]
species = "Pikachu"
level = 5
'''


class Folder:
    """A scratch folder of card descriptions under cardmaker/build/tests."""

    def __init__(self):
        WORK.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.path = Path(self.tmp.name)

    def write(self, name, body):
        path = self.path / name
        path.write_text(body, encoding='utf-8')
        return path

    def close(self):
        self.tmp.cleanup()


class CardTest(unittest.TestCase):
    def setUp(self):
        self.folder = Folder()

    def tearDown(self):
        self.folder.close()

    def load(self, body, name='card.toml'):
        return description.load(self.folder.write(name, body))

    def assertCardError(self, body, field, *fragments):
        """Loading and building `body` fails, naming the file and `field`."""
        path = self.folder.write('bad.toml', body)
        with self.assertRaises((description.CardError, builder.BuildError)) as caught:
            builder.build_card(description.load(path))
        message = str(caught.exception)
        self.assertIn(str(path), message)
        self.assertIn(f': {field}: ' if field else '', message)
        for fragment in fragments:
            self.assertIn(fragment, message)
        return message


class TestParsing(CardTest):
    def test_minimal_card(self):
        card = self.load(MINIMAL)
        self.assertEqual(card.label, 'Test Card')
        self.assertEqual(card.flag_id, 1200)
        self.assertEqual(card.id_number, 200)
        self.assertEqual(card.icon, tables.species('Pikachu').internal)
        gift, = card.gifts
        self.assertEqual((gift.level, gift.method, gift.trainer_id, gift.ball), (5, 'game', 'player', 4))
        self.assertEqual(sorted(b.folder for b in card.builds()),
                         ['English/Emerald', 'English/FireRed 1.0', 'English/FireRed 1.1',
                          'English/LeafGreen 1.0', 'English/LeafGreen 1.1'])

    def test_every_card_builds_within_the_script_size(self):
        cards = builder.load_cards([EVENTS, EXTRAS])
        self.assertGreaterEqual(len(cards), 71)
        for card in cards:
            for folder, (build, data, sizes) in builder.build_card(card).items():
                self.assertLessEqual(sum(sizes.values()), script.RAM_SCRIPT_SIZE, f'{card.label} {folder}')

    def test_defaults_and_gift_override(self):
        card = self.load(MINIMAL.replace('[[gift]]', '[pokemon]\nlevel = 30\nfateful = true\n[[gift]]')
                         + '[[gift]]\nspecies = "Eevee"\n')
        self.assertEqual([g.level for g in card.gifts], [5, 30])
        self.assertTrue(all(g.fateful for g in card.gifts))

    def test_rules(self):
        card = self.load(MINIMAL + 'held_item = { pick = ["Oran Berry", "none"], weights = [3, 1] }\n'
                         'trainer = { name = { English = "ANNE" }, id = [10, 20], gender = "S7" }\n'
                         'method = "BACD_R"\n')
        gift, = card.gifts
        self.assertEqual((gift.held_item.kind, gift.held_item.values, gift.held_item.weights),
                         ('pick', [tables.item('Oran Berry'), 0], [3, 1]))
        self.assertEqual(gift.trainer_name.kind, 'language')
        self.assertEqual(gift.trainer_id, (10, 20))
        self.assertEqual((gift.trainer_gender.kind, gift.trainer_gender.by), ('call', 'S7'))

    def test_shiny_never_upgrades_the_method(self):
        card = self.load(MINIMAL + 'method = "BACD_R"\nshiny = "never"\ntrainer = { id = 5 }\n')
        self.assertEqual(card.gifts[0].method, 'BACD_R_A')

    def test_a_name_lookup_does_not_go_through_every_name(self):
        with mock.patch.object(tables, 'key', wraps=tables.key) as spy:
            self.assertEqual(tables.species('pikachu').national, 25)
            self.assertEqual(tables.move('Thunderbolt'), 85)
        self.assertEqual(spy.call_count, 2)

    def test_a_rom_symbol_without_a_trailing_comma_is_read(self):
        source = roms.ROMS_FILE.read_text(encoding='utf-8')
        stripped, count = re.subn(r',(\s*\})', r'\1', source)
        self.assertGreater(count, 0)
        path = self.folder.write('roms.mjs', stripped)
        self.assertEqual([b.symbols for b in roms.load_builds(path)], [b.symbols for b in roms.BUILDS])


class TestValidation(CardTest):
    def test_character_the_game_lacks(self):
        self.assertCardError(MINIMAL.replace('"TEST CARD"', '"TEST €"'), 'card.title', '€')

    def test_japanese_character_in_an_international_card(self):
        self.assertCardError(MINIMAL + '[gift.trainer]\nname = "ネガイ"\nid = 5\n', 'gift 1.trainer.name')

    def test_line_too_wide(self):
        self.assertCardError(MINIMAL.replace('[[gift]]', 'body = ["WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW"]\n[[gift]]'),
                             'card.body line 1', 'pixels wide')

    def test_line_too_long(self):
        self.assertCardError(MINIMAL.replace('"TEST CARD"', '"' + 'i' * 41 + '"'), 'card.title',
                             '41 characters, 1 more than the 40')

    def test_message_too_wide(self):
        self.assertCardError(MINIMAL + '[messages]\nreceived = "' + 'W' * 38 + '"\n', 'messages.received', 'pixels')

    def test_script_too_long_says_by_how_much(self):
        gifts = ''.join(f'[[gift]]\nspecies = {n}\nlevel = 50\nnickname = "NAME{n}"\n'
                        f'moves = ["Tackle", "Growl", "Ember", "Surf"]\nheld_item = "Oran Berry"\n'
                        f'trainer = {{ name = "OT{n}", id = 7, gender = "female" }}\n'
                        for n in range(1, 33))
        body = MINIMAL.split('[[gift]]')[0] + '[pokemon]\nfateful = true\n' + gifts
        message = self.assertCardError(body, '')
        over = re.search(r'is (\d+) bytes, (\d+) over the 995', message)
        self.assertIsNotNone(over, message)
        self.assertEqual(int(over.group(1)) - 995, int(over.group(2)))

    def test_unknown_species(self):
        self.assertCardError(MINIMAL.replace('"Pikachu"', '"Agumon"'), 'gift 1.species', 'Agumon')

    def test_species_by_number(self):
        self.assertEqual(self.load(MINIMAL.replace('"Pikachu"', '25')).gifts[0].species.national, 25)
        self.assertCardError(MINIMAL.replace('"Pikachu"', '387'), 'gift 1.species')

    def test_unknown_move(self):
        self.assertCardError(MINIMAL + 'moves = ["Thunder Shock", "Hyper Laser"]\n', 'gift 1.moves', 'Hyper Laser')

    def test_move_listed_twice(self):
        self.assertCardError(MINIMAL + 'moves = ["Growl", "Growl"]\n', 'gift 1.moves', 'twice')

    def test_impossible_levels(self):
        self.assertCardError(MINIMAL.replace('"Pikachu"', '"Charizard"'), 'gift 1.level', 'below level 36')
        self.assertCardError(MINIMAL.replace('level = 5', 'level = 101'), 'gift 1.level', 'from 1 to 100')
        self.assertCardError(MINIMAL.replace('level = 5', 'egg = true\nlevel = 10'), 'gift 1.level',
                             'an Egg is level 5')
        self.assertCardError(MINIMAL.replace('"Pikachu"', '"Mewtwo"').replace('level = 5', 'egg = true'),
                             'gift 1.species', 'does not hatch')

    def test_impossible_items(self):
        self.assertCardError(MINIMAL + 'held_item = "Excalibur"\n', 'gift 1.held_item', 'Excalibur')
        self.assertCardError(MINIMAL + 'held_item = "Bicycle"\n', 'gift 1.held_item', 'cannot be held')

    def test_duplicate_flag_ids_across_the_folder(self):
        first = self.folder.write('a.toml', MINIMAL)
        second = self.folder.write('b.toml', MINIMAL.replace('Test Card', 'Other Card'))
        with self.assertRaises(description.CardError) as caught:
            builder.load_cards([self.folder.path])
        message = str(caught.exception)
        self.assertIn(f'{second}: card.flag_id: flag ID 1200 is also used by {first}', message)

    def test_duplicate_labels_across_the_folder(self):
        self.folder.write('a.toml', MINIMAL)
        self.folder.write('b.toml', MINIMAL.replace('1200', '1201'))
        with self.assertRaisesRegex(description.CardError, 'label:.*also used'):
            builder.load_cards([self.folder.path])

    def test_reserved_flag_ids(self):
        for flag in (1000, 1001, 1002):
            self.assertCardError(MINIMAL.replace('1200', str(flag)), 'card.flag_id', 'reserved')
        self.assertCardError(MINIMAL.replace('1200', '0'), 'card.flag_id')

    def test_mew_and_deoxys_need_the_fateful_flag(self):
        for species, level in (('Mew', 10), ('Deoxys', 30)):
            body = MINIMAL.replace('"Pikachu"', f'"{species}"').replace('level = 5', f'level = {level}')
            self.assertCardError(body, 'gift 1.fateful', 'fateful = true')
            self.assertTrue(self.load(body + 'fateful = true\n').gifts[0].fateful)

    def test_unknown_field(self):
        self.assertCardError(MINIMAL + 'shinyness = "never"\n', 'gift 1.shinyness', 'not a field')

    def test_method_rules(self):
        self.assertCardError(MINIMAL + 'method = "DayCare"\n', 'gift 1.method', 'egg = true')
        self.assertCardError(MINIMAL + 'method = "BACD_RBCD"\nshiny = "never"\n', 'gift 1.shiny')
        self.assertCardError(MINIMAL + 'method = "Method_9"\n', 'gift 1.method')

    def test_gifts_share_their_method(self):
        body = MINIMAL + 'method = "BACD_R"\ntrainer = { id = 1 }\n[[gift]]\nspecies = "Eevee"\nlevel = 5\n'
        self.assertCardError(body, 'gift 2', 'its method differs')

    def test_bad_pk3(self):
        path = self.folder.write('broken.pk3', '')
        data = bytearray(sample_pk3.party_file())
        data[40] ^= 0xFF
        path.write_bytes(bytes(data))
        self.assertCardError(MINIMAL.replace('species = "Pikachu"\nlevel = 5', 'pk3 = "broken.pk3"'),
                             'gift 1.pk3', 'checksum')

    def test_a_card_is_for_a_game_and_a_language(self):
        self.assertCardError(MINIMAL.replace('languages = ["English"]\n', 'languages = ["English"]\ngames = []\n'),
                             'games', 'lists no game')
        self.assertCardError(MINIMAL.replace('languages = ["English"]', 'languages = []'),
                             'languages', 'lists no language')

    def test_label_without_control_characters(self):
        self.assertCardError(MINIMAL.replace('"Test Card"', '"Test\\u0000Card"'), 'label', 'control character')


class AssemblerMissingTest(unittest.TestCase):
    def test_a_missing_assembler_is_a_build_error(self):
        card = description.load(EVENTS / 'aura-mew.toml')
        saved = dict(native._cache)
        self.addCleanup(native._cache.update, saved)
        self.addCleanup(native._cache.clear)
        native._cache.clear()
        with mock.patch.object(native.subprocess, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(builder.BuildError, 'arm-none-eabi-as not found'):
                builder.build_card(card)


class TestPk3(unittest.TestCase):
    def test_both_readings_give_the_same_pokemon(self):
        encrypted = sample_pk3.party_file()
        plain_box = sample_pk3.plain()
        plain_file = bytearray(plain_box)
        struct.pack_into('<H', plain_file, 28, pk3.checksum(plain_box[32:80]))
        for raw in (encrypted, encrypted[:80], bytes(plain_file)):
            plain, game_form = pk3.decode(raw)
            self.assertEqual(game_form, encrypted[:80])
            fields = pk3.fields(plain)
            self.assertEqual((fields['species'], fields['held_item'], fields['moves']),
                             (133, 139, [33, 39, 270, 28]))
            self.assertEqual(text.decode(fields['nickname'], False), 'SPARKY')

    def test_wrong_size(self):
        with self.assertRaisesRegex(pk3.Pk3Error, '81 bytes'):
            pk3.decode(bytes(81))

    def test_exact_gift_carries_the_file(self):
        folder = Folder()
        self.addCleanup(folder.close)
        folder.write('eevee.pk3', '').write_bytes(sample_pk3.party_file())
        card = description.load(folder.write('exact.toml', sample_pk3.card('eevee.pk3')))
        gift, = card.gifts
        self.assertEqual(gift.exact, sample_pk3.party_file()[:80])
        data = block_bytes(card, build_for('English', 'FireRed', 0))
        offset = data[datablock.HEADER_SIZE] * 2
        species, _, flags = struct.unpack_from('<HBB', data, offset)
        self.assertEqual((species, flags), (133, datablock.GIFT_EXACT | datablock.GIFT_POKEDEX))
        self.assertEqual(data[offset + 4:offset + 84], gift.exact)


class TestText(unittest.TestCase):
    def test_international(self):
        self.assertEqual(text.encode('POKéMON 10!', False), bytes([0xCA, 0xC9, 0xC5, 0x1B, 0xC7, 0xC9, 0xC8,
                                                                   0x00, 0xA2, 0xA1, 0xAB]))
        self.assertEqual(text.decode(text.encode("It's a gift.", False) + b'\xff', False), "It’s a gift.")

    def test_japanese(self):
        encoded = text.encode('ネガイボシ', True)
        self.assertEqual(encoded, bytes([0x68, 0x87, 0x52, 0x9A, 0x5C]))
        self.assertEqual(text.encode('ＡＺ', True), text.encode('AZ', True))
        with self.assertRaises(text.TextError):
            text.encode('é', True)

    def test_placeholders_only_in_messages(self):
        self.assertEqual(text.encode('{PLAYER}!', False, placeholders=True), bytes([0xFD, 0x01, 0xAB]))
        with self.assertRaisesRegex(text.TextError, 'placeholder'):
            text.encode('{PLAYER}', False)

    def test_name_fields(self):
        self.assertEqual(text.name_bytes('MEW', False, 10), bytes([0xC7, 0xBF, 0xD1]) + b'\xff' * 7)
        self.assertEqual(text.name_bytes('ＡＺＵＳＡ', True, 7, 0), bytes([0xBB, 0xD4, 0xCF, 0xCD, 0xBB, 0xFF, 0x00]))
        with self.assertRaises(text.TextError):
            text.name_bytes('TOOLONGNAME', False, 10)

    def test_widths(self):
        line = text.encode('Hello', False)
        self.assertGreater(text.width(line, 'frlg'), 0)
        self.assertEqual(text.japanese_width(text.encode('あいう', True)), 3 * text.JAPANESE_GLYPH)


def build_for(language, game, revision):
    return next(b for b in roms.BUILDS if (b.language, b.game, b.revision) == (language, game, revision))


def block_bytes(card, build):
    """The data block's bytes, from the .byte lines datablock writes."""
    source, _ = datablock.build(card, build)
    return bytes(int(v, 16) for line in source.splitlines() for v in line.split('.byte')[1].split(','))


class TestDataBlock(unittest.TestCase):
    def test_header_of_a_card_with_a_trainer_id_range(self):
        card = description.load(EVENTS / 'pcny-dragon-week.toml')
        data = block_bytes(card, build_for('English', 'Emerald', 0))
        count, after, table, common, before, between, tid, sid, ids, keep0, keep1 = \
            struct.unpack_from('<BBHHBBHHHBB', data)
        self.assertEqual((count, after, before, between), (6, 0, 0, 0))
        self.assertEqual((tid, sid, ids), (1, 0, 2999))
        offsets = [data[datablock.HEADER_SIZE + i] * 2 for i in range(count)]
        self.assertIn(datablock.END, data[common:offsets[0]])
        self.assertEqual(offsets, sorted(offsets))
        for at, species in zip(offsets, ('Seadra', 'Seadra', 'Flygon', 'Altaria', 'Altaria', 'Salamence')):
            internal, level, flags = struct.unpack_from('<HBB', data, at)
            self.assertEqual(internal, tables.species(species).internal)
            self.assertEqual(level, 50 if species == 'Salamence' else 45)
            self.assertEqual(flags, datablock.GIFT_POKEDEX | datablock.GIFT_MOVES)
        self.assertEqual(data[-1], datablock.COMMON_NEXT)

    def test_fixed_trainer_and_gender_rule(self):
        card = description.load(EVENTS / 'wishmkr-jirachi.toml')
        data = block_bytes(card, build_for('English', 'FireRed', 1))
        count, after, *_ = struct.unpack_from('<BBHHBBHHHBB', data)
        tid, sid, ids = struct.unpack_from('<HHH', data, 8)
        self.assertEqual((count, tid, sid, ids), (1, 20043, 0, 0))
        self.assertEqual(after, 1)                       # the item's call after the IVs
        self.assertEqual(data[-1], datablock.END)

    def test_mystry_seed_table(self):
        card = description.load(EVENTS / 'mystry-mew.toml')
        data = block_bytes(card, build_for('English', 'FireRed', 0))
        table = struct.unpack_from('<H', data, 2)[0]
        self.assertEqual(table % 2, 0)
        seed, place, count = struct.unpack_from('<HBB', data, table)
        self.assertEqual((seed, place, count), (0x6065, 2, 86))
        seeds = struct.unpack_from(f'<{count}H', data, table + 4)
        self.assertEqual(list(seeds), tables.MYSTRY_SEEDS)

    def test_mail_is_a_whole_struct_mail(self):
        """The Mail follows the gift's header as the game's struct Mail, 36
        bytes with agbcc's padding (SaveBlock1 keeps 16 of them in 0x240),
        so that the routine copies it whole and finds the fields after it."""
        card = description.load(EVENTS / 'pokepark-meowth-2005.toml')
        gift, = card.gifts
        data = block_bytes(card, build_for('English', 'FireRed', 0))
        at = data[datablock.HEADER_SIZE] * 2
        species, level, flags = struct.unpack_from('<HBB', data, at)
        self.assertEqual(flags, datablock.GIFT_POKEDEX | datablock.GIFT_MAIL)
        mail = data[at + 4:at + 4 + 36]
        self.assertEqual(list(struct.unpack_from('<9H', mail)), gift.mail.words)
        self.assertEqual(mail[0x12:0x1A], text.name_bytes('ポケパーク', True, 8))
        self.assertEqual(struct.unpack_from('<IHHH', mail, 0x1A), (50318, species, tables.item('Glitter Mail'), 0))
        self.assertEqual(data[at + 40], 7)                          # then the first field, MON_DATA_OT_NAME

    def test_daycare_egg_met_location_follows_the_game(self):
        card = description.load(EXTRAS / 'starter-egg.toml')
        for game, mapsec in (('FireRed', 146), ('LeafGreen', 146), ('Emerald', 32)):
            data = block_bytes(card, build_for('English', game, 0))
            self.assertIn(bytes([datablock.MET_LOCATION, 1, mapsec]), data)


class TestWc3(unittest.TestCase):
    def test_crc_matches_the_original_files(self):
        for path in sorted(UPSTREAM_WC3.glob('*/*/*.wc3'))[:40]:
            data = path.read_bytes()
            japanese = len(data) == wc3.LAYOUTS[True][0]
            _, card_size, _, script_at, _ = wc3.LAYOUTS[japanese]
            self.assertEqual(wc3.crc16(data[4:4 + card_size]), struct.unpack_from('<H', data, 0)[0], path)
            self.assertEqual(wc3.crc16(data[script_at + 4:script_at + 1004]),
                             struct.unpack_from('<H', data, script_at)[0], path)

    def test_layout(self):
        card = description.load(EVENTS / 'negai-boshi-jirachi.toml')
        built = builder.build_card(card)
        for folder, (build, data, _) in built.items():
            size, card_size, icon_at, script_at, _ = wc3.LAYOUTS[build.japanese]
            self.assertEqual(len(data), size)
            flag, icon, number, kind = struct.unpack_from('<HHIB', data, 4)
            self.assertEqual((flag, icon, number), (card.flag_id, card.icon, card.id_number))
            self.assertEqual(kind >> 6, wc3.SEND_TYPE_ALLOWED_ALWAYS)
            self.assertEqual(struct.unpack_from('<H', data, icon_at)[0], card.icon)
            self.assertEqual(data[script_at + 4:script_at + 8], b'\x33\xff\xff\xff')
        title = built['Japanese/FireRed 1.0'][1][4 + 10:4 + 10 + 18]
        self.assertEqual(title.split(b'\xff')[0], text.encode(card.texts[True].title, True))

    def test_the_packer_takes_every_file(self):
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            out = Path(tmp) / 'wc3'
            cards = builder.load_cards([EVENTS])
            built = {card.label: builder.build_card(card) for card in cards}
            for card in cards:
                builder.write_card(card, built[card.label], out)
            manifest = Path(tmp) / 'events.tsv'
            manifest.write_text(''.join(f'pokemon\tCard {i}\t{card.label}\n' for i, card in enumerate(cards)),
                                encoding='utf-8')
            events = pack_cards.load(out, manifest)
            self.assertEqual(len(events), len(cards))
            for (event, variants), card in zip(events, cards):
                self.assertEqual(len(variants), len(card.builds()), card.label)
                for build, payload in variants:
                    data = built[card.label][build.folder][1]
                    script_at = wc3.LAYOUTS[build.japanese][3] + 8      # past the CRC and the header
                    self.assertEqual(payload.script, data[script_at:script_at + script.RAM_SCRIPT_SIZE].rstrip(b'\0'))
            index, blob, distinct = pack_cards.pack(events)
            self.assertGreater(distinct, 0)
            self.assertTrue(index and blob)


if __name__ == '__main__':
    unittest.main()
