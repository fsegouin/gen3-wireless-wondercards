"""The 22 builds the cards are made for, and the addresses of each ROM, read
from the GB-Link card repository's tools/native-cards/roms.mjs."""

import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
ROMS_FILE = ROOT / 'external' / 'gblink-wondercards' / 'tools' / 'native-cards' / 'roms.mjs'

# The ROM header's language letter, the language's name and the number the
# games give it (GAME_LANGUAGE).
LANGUAGES = {'J': ('Japanese', 1), 'E': ('English', 2), 'F': ('French', 3),
             'I': ('Italian', 4), 'D': ('German', 5), 'S': ('Spanish', 7)}
GAMES = {'E': 'Emerald', 'R': 'FireRed', 'G': 'LeafGreen'}
# The version numbers the games give their Pokemon (MON_DATA_MET_GAME).
VERSIONS = {'Sapphire': 1, 'Ruby': 2, 'Emerald': 3, 'FireRed': 4, 'LeafGreen': 5, 'Colosseum': 15}


class Build(NamedTuple):
    rom_id: str          # roms.mjs's key, e.g. 'BPRE 1.1'
    family: str          # 'frlg' or 'emerald'
    game: str            # 'Emerald', 'FireRed' or 'LeafGreen'
    game_letter: str     # the ROM header's third game-code letter
    language: str        # 'English', ...
    language_letter: str
    revision: int
    folder: str          # under the card tree: '<Language>/<Game>[ 1.x]'
    symbols: dict

    @property
    def japanese(self):
        return self.language == 'Japanese'

    @property
    def language_number(self):
        return LANGUAGES[self.language_letter][1]

    @property
    def version(self):
        return VERSIONS[self.game]


_ENTRY = re.compile(
    r"'(?P<id>BP[A-Z]{2} \d\.\d)':\s*\{\s*family:\s*'(?P<family>\w+)',\s*game:\s*'(?P<game>\w)',\s*"
    r"language:\s*'(?P<language>\w)',\s*revision:\s*(?P<revision>\d+),\s*symbols:\s*\{(?P<symbols>[^}]*)\}")
# Applied to the text between a ROM's symbol braces, so its end is the
# closing brace: the last symbol may have no comma after it.
_SYMBOL = re.compile(r'(\w+):\s*(0x[0-9a-fA-F]+|\d+)\s*(?:,|$)')


def load_builds(path=ROMS_FILE):
    """Every ROM roms.mjs knows, in its order."""
    text = path.read_text(encoding='utf-8')
    builds = []
    for match in _ENTRY.finditer(text):
        letter, language = match['game'], match['language']
        game = GAMES[letter]
        revision = int(match['revision'])
        language_name = LANGUAGES[language][0]
        two_revisions = language in 'EJ' and game != 'Emerald'
        folder = f'{language_name}/{game}' + (f' 1.{revision}' if two_revisions else '')
        symbols = {name: int(value, 0) for name, value in _SYMBOL.findall(match['symbols'])}
        builds.append(Build(match['id'], match['family'], game, letter, language_name, language,
                            revision, folder, symbols))
    if len(builds) != 22 or len({b.folder for b in builds}) != 22:
        raise ValueError(f'{path}: expected the 22 builds, read {len(builds)}')
    return builds


BUILDS = load_builds()
