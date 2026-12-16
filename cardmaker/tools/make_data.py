"""Write the tables in cardmaker/data/ from a PKHeX checkout and pret's
pokeemerald and pokefirered sources.

usage: python3 -I cardmaker/tools/make_data.py PKHEX_CORE POKEEMERALD POKEFIRERED

PKHEX_CORE is PKHeX's PKHeX.Core folder. The tables are committed, so this
runs only when they need regenerating; the builder never reads the sources.

  species.tsv   national number, internal number, hatch cycles, the lowest
                level the species exists at, whether an Egg can hold it, and
                its Gen 3 name in Japanese, English, French, Italian, German
                and Spanish (PKHeX's SpeciesName rules for Generation 3)
  moves.tsv     move number and English name
  items.tsv     Gen 3 item number, English name, whether a Pokemon can hold it
  mystry.tsv    the 86 seeds of the MYSTRY Mew distribution
  levelup.tsv   each species' level-up learnset (level:move pairs in the
                games' order), from Emerald and from FireRed and LeafGreen
                (one row for both when they agree), for the moves CreateMon
                gives
  easy_chat.tsv the Easy Chat words a Mail can hold: each word's number
                ((group << 9) | index, the same in every language) and its
                name in pokeemerald's constants (EC_WORD_<name>)
  widths.tsv    glyph widths in pixels of the Latin fonts the Wonder Card and
                the message box use: Emerald's card font (FONT_SHORT_COPY_1),
                its message font (FONT_NORMAL), and FireRed and LeafGreen's
                font for both (FONT_NORMAL_COPY_2 and FONT_NORMAL)
"""

import re
import struct
import sys
import unicodedata
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / 'data'
LANGUAGES = ['ja', 'en', 'fr', 'it', 'de', 'es']
MAX_SPECIES = 386
MAX_MOVE = 354
# Species that never hatch (PKHeX Breeding.IsAbleToHatchFromEgg, Gen 1 to 3).
NEVER_HATCH = {132, 144, 145, 146, 150, 151, 201, 243, 244, 245, 249, 250, 251,
               377, 378, 379, 380, 381, 382, 383, 384, 385, 386}
EVOLUTION_LEVEL_UP = 4          # EvolutionType.LevelUp
EVOLUTION_ENTRY = 8
PERSONAL_ENTRY = 28
HATCH_CYCLES = 0x11
# FireRed's and Emerald's Sea and Lax Incense babies hatch only from parents
# holding the incense; without it the Egg holds the parent's species.
INCENSE_PARENTS = {183, 202}    # Marill, Wobbuffet


def csharp_array(source, name):
    """The numbers of a C# collection literal `name => [ ... ];`."""
    match = re.search(re.escape(name) + r'\s*=>\s*\[(.*?)\];', source, re.S)
    if not match:
        raise SystemExit(f'no {name} in the source')
    body = re.sub(r'//.*', '', match.group(1))
    return [int(token, 16) if 'x' in token else int(token)
            for token in re.findall(r'-?(?:0x[0-9A-Fa-f]+|\d+)', body)]


def internal_numbers(core):
    """National to internal species numbers (SpeciesConverter.GetInternal3)."""
    source = (core / 'PKM/Util/Conversion/SpeciesConverter.cs').read_text(encoding='utf-8')
    table = csharp_array(source, 'Table3NationalToInternal')
    first = 252                 # FirstUnalignedNational3
    return {n: n + table[n - first] if n >= first else n for n in range(1, MAX_SPECIES + 1)}


def gen3_name(name, language, national):
    """PKHeX SpeciesName.GetSpeciesName1234 for Generation 3."""
    if language == 'ja':
        return name
    name = name.upper()
    if language == 'fr':
        name = ''.join('E' if c in 'ÈÉÊ' else 'I' if c == 'Ï' else c for c in name)
    if national == 83 and language in ('en', 'it', 'es'):
        name = name[:-2] + "'" + name[-1]
    return name


def evolutions(core):
    """{species: [(evolution type, level, result)]} from PKHeX's evos_g3."""
    data = (core / 'Resources/byte/evolve/evos_g3.pkl').read_bytes()
    count, = struct.unpack_from('<H', data, 2)
    result = {}
    for species in range(count):
        start, end = struct.unpack_from('<HH', data, 4 + 2 * species)
        entries = []
        for at in range(start, end, EVOLUTION_ENTRY):
            kind, _, _, into, _, level = struct.unpack_from('<BBHHBB', data, at)
            entries.append((kind, level, into))
        result[species] = entries
    return result


def species_table(core):
    internal = internal_numbers(core)
    names = {}
    for language in LANGUAGES:
        lines = (core / f'Resources/text/other/{language}/text_Species_{language}.txt').read_text(
            encoding='utf-8').splitlines()
        names[language] = [gen3_name(lines[n], language, n) for n in range(MAX_SPECIES + 1)]
    personal = (core / 'Resources/byte/personal/personal_rs').read_bytes()
    evos = evolutions(core)
    parents = {}
    for species, entries in evos.items():
        for kind, level, into in entries:
            parents.setdefault(into, []).append((species, kind, level))

    lowest = {}

    def lowest_level(species):
        """1, or the lowest level its level-up evolutions reach it at."""
        if species not in lowest:
            lowest[species] = min((max(lowest_level(parent), level if kind == EVOLUTION_LEVEL_UP else 1)
                                   for parent, kind, level in parents.get(species, [])), default=1)
        return lowest[species]

    rows = []
    for n in range(1, MAX_SPECIES + 1):
        cycles = personal[n * PERSONAL_ENTRY + HATCH_CYCLES]
        hatches = n not in NEVER_HATCH and (n not in parents or n in INCENSE_PARENTS)
        rows.append([n, internal[n], cycles, lowest_level(n), int(hatches)] + [names[l][n] for l in LANGUAGES])
    return rows


def moves_table(core):
    lines = (core / 'Resources/text/other/en/text_Moves_en.txt').read_text(encoding='utf-8').splitlines()
    return [[n, lines[n]] for n in range(1, MAX_MOVE + 1)]


def items_table(core):
    lines = (core / 'Resources/text/items/gen3/text_ItemsG3_en.txt').read_text(encoding='utf-16').splitlines()
    storage = (core / 'Items/ItemStorage3RS.cs').read_text(encoding='utf-8')
    machines = csharp_array(storage, 'Machine')[:50]    # TMs; HMs cannot be held
    held = set()
    for name in ('General', 'Balls', 'Berry'):
        held.update(csharp_array(storage, name))
    held.update(machines)
    rows = []
    for n, name in enumerate(lines):
        if n == 0 or name == '???':
            continue
        rows.append([n, unicodedata.normalize('NFC', name), int(n in held)])
    return rows


def mystry_seeds(core):
    source = (core / 'Legality/RNG/ClassicEra/Gen3/MystryMew.cs').read_text(encoding='utf-8')
    return [[f'{seed:#06x}'] for seed in csharp_array(source, 'Seeds')]


def c_array(path, name):
    """The numbers of a C array `name[] = { ... };`."""
    source = path.read_text(encoding='utf-8')
    match = re.search(re.escape(name) + r'\[\]\s*=\s*\{(.*?)\};', source, re.S)
    if not match:
        raise SystemExit(f'no {name} in {path}')
    return [int(token) for token in re.findall(r'\d+', re.sub(r'//.*', '', match.group(1)))]


def widths_table(emerald, firered):
    card = c_array(emerald / 'src/fonts.c', 'gFontShortLatinGlyphWidths')
    message = c_array(emerald / 'src/fonts.c', 'gFontNormalLatinGlyphWidths')
    frlg = c_array(firered / 'src/text.c', 'sFontNormalLatinGlyphWidths')
    return [[f'{code:#04x}', card[code], message[code], frlg[code]] for code in range(256)]


def easy_chat_table(emerald):
    source = (emerald / 'include/constants/easy_chat.h').read_text(encoding='utf-8')
    groups = {name: int(number) for name, number in re.findall(r'#define EC_GROUP_(\w+)\s+(\d+)', source)}
    shift = int(re.search(r'#define EC_MASK_BITS\s+(\d+)', source).group(1))
    words = re.findall(r'#define EC_WORD_(\w+)\s+\(\(EC_GROUP_(\w+) << EC_MASK_BITS\) \| (\d+)\)', source)
    if not words:
        raise SystemExit('no EC_WORD_ constants in easy_chat.h')
    return [[f'{groups[group] << shift | int(index):#06x}', name] for name, group, index in words]


def learnsets(game):
    """{internal species: [(level, move)]} from a decomp's learnset tables."""
    moves = {name: int(n) for name, n in re.findall(r'#define MOVE_(\w+)\s+(\d+)',
                                                     (game / 'include/constants/moves.h').read_text())}
    species = {name: int(n) for name, n in re.findall(r'#define SPECIES_(\w+)\s+(\d+)',
                                                       (game / 'include/constants/species.h').read_text())}
    source = (game / 'src/data/pokemon/level_up_learnsets.h').read_text()
    tables = {name: [(int(level), moves[move]) for level, move in
                     re.findall(r'LEVEL_UP_MOVE\(\s*(\d+),\s*MOVE_(\w+)\)', body)]
              for name, body in re.findall(r'(s\w+LevelUpLearnset)\[\] = \{(.*?)\}', source, re.S)}
    pointers = (game / 'src/data/pokemon/level_up_learnset_pointers.h').read_text()
    return {species[name]: tables[table] for name, table in re.findall(r'\[SPECIES_(\w+)\] = (s\w+),', pointers)
            if name != 'NONE'}


def levelup_table(emerald, firered, internal):
    national = {i: n for n, i in internal.items()}
    tables = {'emerald': learnsets(emerald), 'frlg': learnsets(firered)}
    rows = []
    for species in sorted(tables['emerald'], key=lambda s: national.get(s, 0)):
        if species not in national:
            continue                    # the unused slots between Celebi and Treecko
        pairs = {family: ' '.join(f'{level}:{move}' for level, move in table[species])
                 for family, table in tables.items()}
        if pairs['emerald'] == pairs['frlg']:
            rows.append([national[species], 'both', pairs['emerald']])
        else:
            rows += [[national[species], family, pairs[family]] for family in ('emerald', 'frlg')]
    return rows


def write(name, header, rows):
    lines = ['\t'.join(header)] + ['\t'.join(str(v) for v in row) for row in rows]
    (OUT / name).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    core, emerald, firered = (Path(arg) for arg in sys.argv[1:])
    write('species.tsv', ['national', 'internal', 'hatch_cycles', 'lowest_level', 'hatches']
          + [f'name_{l}' for l in LANGUAGES], species_table(core))
    write('moves.tsv', ['number', 'name'], moves_table(core))
    write('items.tsv', ['number', 'name', 'holdable'], items_table(core))
    write('mystry.tsv', ['seed'], mystry_seeds(core))
    write('levelup.tsv', ['national', 'games', 'learnset'], levelup_table(emerald, firered, internal_numbers(core)))
    write('easy_chat.tsv', ['word', 'name'], easy_chat_table(emerald))
    write('widths.tsv', ['code', 'emerald_card', 'emerald_message', 'frlg'], widths_table(emerald, firered))


if __name__ == '__main__':
    main()
