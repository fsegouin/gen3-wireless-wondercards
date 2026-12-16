"""The card's RAM script, which the deliveryman runs: it checks the ROM is the
one the card was built for, loads the trampoline that calls the card's code,
offers the gifts, gives one and says how it went. Its texts follow, then the
code (asm/giftmon.s and the data block)."""

import struct

from . import datablock, native, roms, text

VIRTUAL_BASE = 0x08000000
RAM_SCRIPT_SIZE = 995
CONTEXT_DATA = 0x64             # ScriptContext.data, which holds the trampoline
ROM_GAME, ROM_LANGUAGE, ROM_REVISION = 0x080000AE, 0x080000AF, 0x080000BC
VAR_0x8004, VAR_0x8006, VAR_RESULT = 0x8004, 0x8006, 0x800D
EQ, NE = 1, 5
MON_GIVEN_TO_PC, MON_CANT_GIVE = 1, 2
# What FireRed/LeafGreen and Emerald each keep the same across their ROMs:
# FLAG_MYSTERY_GIFT_DONE, which the game clears when a card arrives, the
# fanfare each plays for a gift Pokemon, and where SaveBlock1 keeps its Mail
# (SaveBlock1.mail, the same in every language, as PKHeX reads them).
FAMILIES = {'frlg': {'done_flag': 0x3D8, 'fanfare': 257, 'mail': 0x2CD0},
            'emerald': {'done_flag': 0x1E4, 'fanfare': 370, 'mail': 0x2BE0}}


class ScriptTooLong(ValueError):
    pass


def u16(value):
    return list(struct.pack('<H', value))


def u32(value):
    return list(struct.pack('<I', value))


# Script commands (the same opcodes in both games). A {'label': name} item is
# the label's address; {'define': name} marks where a label is.
def setvaddress(address): return [0xB8, *u32(address)]
def lock(): return [0x6A]
def faceplayer(): return [0x5A]
def compare_addr(address, value): return [0x1F, *u32(address), value]
def compare_var(var, value): return [0x21, *u16(var), *u16(value)]
def vgoto_if(condition, label): return [0xBB, condition, {'label': label}]
def vmessage(label): return [0xBD, {'label': label}]
def loadword(index, value): return [0x0F, index, *u32(value)]
def checkflag(flag): return [0x2B, *u16(flag)]
def setflag(flag): return [0x29, *u16(flag)]
def setvar(var, value): return [0x16, *u16(var), *u16(value)]
def bufferspeciesname(index, var): return [0x7D, index, *u16(var)]
def playfanfare(song): return [0x31, *u16(song)]
def waitfanfare(): return [0x32]
def waitmessage(): return [0x66]
def waitbuttonpress(): return [0x6D]
def closemessage(): return [0x68]
def release(): return [0x6C]
def end(): return [0x02]
def yesnobox(): return [0x6E, 20, 8]
def native_call(routine): return [{'native': routine}]


def say(label):
    return [*vmessage(label), *waitmessage(), *waitbuttonpress(), *closemessage(), *release(), *end()]


def _layout(items):
    """Bytes for items: ints, {'define'}, {'label'} (4 bytes), {'align'} and
    {'size', 'bytes': f(labels, at)}."""
    labels, at = {}, 0
    for item in items:
        if isinstance(item, dict) and 'define' in item:
            labels[item['define']] = at
        elif isinstance(item, dict):
            at += 4 if 'label' in item else (-at % item['align']) if 'align' in item else item['size']
        else:
            at += 1
    out = []
    for item in items:
        if isinstance(item, int):
            out.append(item)
        elif 'label' in item:
            out += u32(VIRTUAL_BASE + labels[item['label']])
        elif 'align' in item:
            out += [0] * (-len(out) % item['align'])
        elif 'bytes' in item:
            out += item['bytes'](labels, len(out))
    return bytes(out)


def body(card, build):
    """The script's commands and texts for one build: (items, texts)."""
    family = FAMILIES[build.family]
    messages = card.messages[build.japanese]
    eggs = all(g.egg for g in card.gifts)
    received = messages['received_egg' if eggs else 'received']
    offer = messages['offer_egg' if eggs else 'offer']
    choose = len(card.gifts) > 1 and card.choice == 'player'
    items = [*checkflag(family['done_flag']), *vgoto_if(EQ, 'already')]
    if choose:
        # `offer` moves VAR_0x8004 on to the next gift; No asks about that one.
        items += [*setvar(VAR_0x8004, 0), {'define': 'offer'},
                  *native_call('offer'),
                  *compare_var(VAR_RESULT, 0), *vgoto_if(EQ, 'done'),   # No to every one
                  *bufferspeciesname(0, VAR_0x8006),
                  *vmessage('offer_text'), *waitmessage(), *yesnobox(),
                  *compare_var(VAR_RESULT, 0), *vgoto_if(EQ, 'offer')]
    items += [*native_call('give_mon'),
              *compare_var(VAR_RESULT, MON_CANT_GIVE), *vgoto_if(EQ, 'refused'),
              *setflag(family['done_flag'])]
    if '{STR_VAR_1}' in received and not choose:      # a choice has the name in it already
        items += bufferspeciesname(0, VAR_0x8006)
    items += [*playfanfare(family['fanfare']), *vmessage('received_text'), *waitmessage(), *waitfanfare(),
              *waitbuttonpress(),
              *compare_var(VAR_RESULT, MON_GIVEN_TO_PC), *vgoto_if(EQ, 'pc'),
              {'define': 'done'}, *closemessage(), *release(), *end(),
              {'define': 'pc'}, *say('pc_text'),
              {'define': 'already'}, *say('already_text')]
    texts = {'received_text': received, 'pc_text': messages['pc'], 'already_text': messages['already']}
    if choose:
        texts['offer_text'] = offer
    texts['refused_text'] = messages['refused']
    return items, texts


def build_script(card, build):
    """The RAM script for `card` in `build`, and the size of its parts."""
    data, features = datablock.build(card, build)
    defines = {f: int(f in features) for f in native.FEATURES}
    defines.update({s: build.symbols[s] for s in native.SYMBOLS})
    defines['MAIL_OFFSET'] = FAMILIES[build.family]['mail']
    code, labels = native.assemble('giftmon.s', defines, data)
    trampoline, _ = native.assemble('trampoline.s', {})
    context = build.symbols['SCRIPT_CONTEXT'] + CONTEXT_DATA + 1

    def expand(item):
        if not (isinstance(item, dict) and 'native' in item):
            return [item]
        routine = labels[item['native']]
        return [0x23, *u32(context),
                {'size': 2, 'bytes': lambda l, at, r=routine: u16(l['code'] + r + 1 - (at - 2))}]

    commands, texts = body(card, build)
    items = [*setvaddress(VIRTUAL_BASE), *lock(), *faceplayer(),
             *compare_addr(ROM_GAME, ord(build.game_letter)), *vgoto_if(NE, 'refused'),
             *compare_addr(ROM_LANGUAGE, ord(build.language_letter)), *vgoto_if(NE, 'refused')]
    if any(b.revision != build.revision for b in roms.BUILDS
           if (b.game_letter, b.language_letter) == (build.game_letter, build.language_letter)):
        items += [*compare_addr(ROM_REVISION, build.revision), *vgoto_if(NE, 'refused')]
    for i in range(0, len(trampoline), 4):
        items += loadword(i // 4, struct.unpack_from('<I', trampoline, i)[0])
    items += commands + [{'define': 'refused'}, *say('refused_text')]
    for label, message in texts.items():
        items += [{'define': label}, *text.encode(message, build.japanese, placeholders=True), text.EOS]
    items += [{'align': 4}, {'define': 'code'}, *code]
    items = [part for item in items for part in expand(item)]
    script = _layout(items)
    sizes = {'code': labels['card_data'], 'data': len(code) - labels['card_data'],
             'script': len(script) - len(code)}
    if len(script) > RAM_SCRIPT_SIZE:
        raise ScriptTooLong(f'the script for {build.folder} is {len(script)} bytes, {len(script) - RAM_SCRIPT_SIZE} '
                            f'over the {RAM_SCRIPT_SIZE} a card holds (routine {sizes["code"]}, gift data '
                            f'{sizes["data"]}, commands and texts {sizes["script"]})')
    return script, sizes
