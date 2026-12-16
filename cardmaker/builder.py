"""Building cards: descriptions in, one .wc3 per build out, in the folder
layout the project's packer reads (<Language>/<Game>[ 1.x]/<label>.wc3)."""

from pathlib import Path

from . import description, native, script, wc3

CARD_SUFFIX = '.toml'


class BuildError(ValueError):
    pass


def card_files(paths):
    """The card descriptions among `paths`, files or folders."""
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(p for p in path.iterdir() if p.suffix == CARD_SUFFIX)
        else:
            found.append(path)
    return found


def load_cards(paths):
    """The cards described at `paths`, checked together."""
    cards = [description.load(p) for p in card_files(paths)]
    description.check_folder(cards)
    return cards


def build_card(card):
    """{build folder: (build, wc3 bytes, sizes)} for every build the card is
    made for."""
    out = {}
    for build in card.builds():
        try:
            ram, sizes = script.build_script(card, build)
        except script.ScriptTooLong as error:
            raise BuildError(f'{card.path}: {error}')
        except description.CardError as error:
            raise BuildError(str(error))
        except native.AssemblyError as error:
            raise BuildError(f'{card.path}, {build.folder}: {error}')
        out[build.folder] = (build, wc3.wc3_bytes(card, build, ram), sizes)
    return out


def write_card(card, built, out_dir):
    """Writes the card's .wc3 files under out_dir; returns their paths."""
    paths = []
    for folder, (_, data, _) in built.items():
        path = Path(out_dir) / folder / f'{card.label}.wc3'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        paths.append(path)
    return paths
