"""An independent check of a received Pokemon's random values: does some origin
seed that the event's method allows give its PID, its IVs and the values
read after them? Written from PKHeX's definitions (CommonEvent3.cs,
CommonEvent3Checker.cs, EncounterGift3.cs, MystryMew.cs, MethodCXD.cs,
GenerateMethodH.cs, PCJPFifthAnniversary.cs) and sharing no code with the
engine.
"""

GBA_MULT, GBA_ADD, GBA_UNMULT = 0x41C64E6D, 0x6073, 0xEEB9EB65
XD_MULT, XD_ADD, XD_UNMULT = 0x000343FD, 0x00269EC3, 0xB9B33155
MASK = 0xFFFFFFFF
MYSTRY_SEEDS = (
    0x0652, 0x0932, 0x0C13, 0x0D43, 0x0EEE, 0x1263, 0x13C9, 0x1614, 0x1C09, 0x1EA5,
    0x20BF, 0x2389, 0x2939, 0x302D, 0x306E, 0x34F3, 0x45F3, 0x46CE, 0x4A0D, 0x4B63,
    0x4C79, 0x508E, 0x50AB, 0x5240, 0x5327, 0x56BA, 0x56CC, 0x5841, 0x5A60, 0x5BC1,
    0x5E2B, 0x5EF3, 0x6065, 0x643F, 0x6457, 0x67A3, 0x6944, 0x6E06, 0x6E62, 0x7667,
    0x77EF, 0x78D2, 0x8655, 0x8A92, 0x8B48, 0x93D0, 0x941D, 0x95A0, 0x967D, 0x9690,
    0x9C37, 0x9C40, 0x9D9C, 0x9DE4, 0x9E86, 0xA153, 0xA443, 0xA8AC, 0xAC08, 0xAFFB,
    0xB1F2, 0xB831, 0xBE96, 0xC2D4, 0xC385, 0xC6CE, 0xC92C, 0xC953, 0xC962, 0xCC43,
    0xCD47, 0xCD96, 0xD1E4, 0xDFED, 0xE62C, 0xE6CC, 0xE90A, 0xE95D, 0xE991, 0xEBB2,
    0xEE7F, 0xEE9F, 0xEFC8, 0xF0E4, 0xFE4E, 0xFE9D,
)
MYSTRY_RELEASED_SEED, MYSTRY_KEPT_SIBLING = 0x6065, 2
BERRY_FIX_LAST_SEED = 213           # the BCD digit sum of an hh:mm:ss time


class Rng:
    def __init__(self, seed, mult, add):
        self.seed, self.mult, self.add = seed, mult, add

    def next16(self):
        self.seed = (self.seed * self.mult + self.add) & MASK
        return self.seed >> 16


def gba(seed):
    return Rng(seed, GBA_MULT, GBA_ADD)


def gba_prev(seed):
    return ((seed - GBA_ADD) * GBA_UNMULT) & MASK


def gba_advance(seed, count):
    for _ in range(count):
        seed = (seed * GBA_MULT + GBA_ADD) & MASK
    return seed


def xd_prev(seed):
    return ((seed - XD_ADD) * XD_UNMULT) & MASK


def is_shiny(id_xor, pid):
    return ((pid >> 16) ^ (pid & 0xFFFF) ^ id_xor) < 8


def sequential_ivs(rng):
    """ClassicEraRNG.GetSequentialIVs: two calls of 15 bits."""
    low = rng.next16() & 0x7FFF
    return low | (rng.next16() & 0x7FFF) << 15


def generate(method, origin, id_xor):
    """(PID, IVs, the two 16-bit values after the IVs) that `method` makes
    from `origin`, as EncounterGift3.SetPINGA and GetSaneSeed do."""
    rng = gba(origin)
    if method == 'BACD_TA':
        rng.next16()                    # the table's two calls
        rng.next16()
    if method == 'BACD_RBCD':
        x16 = rng.next16()
        rng.next16()                    # A, unused
        b16 = rng.next16()
        pid = x16 << 16 | ((id_xor ^ x16) & 0xFFF8) | (b16 & 7)
    elif method == 'BACD_U_AX':
        a16 = rng.next16()
        while a16 & ~7 == 0:
            a16 = rng.next16()
        b16 = rng.next16()
        pid = (a16 ^ id_xor ^ b16) << 16 | b16
    elif method == 'Method_2':
        a16 = rng.next16()
        b16 = rng.next16()
        pid = b16 << 16 | a16
        rng.next16()                    # the VBlank's call
    else:
        a16 = rng.next16()
        pid = a16 << 16 | rng.next16()
        if method in ('BACD_R_A', 'BACD_TA', 'BACD_M') and is_shiny(id_xor, pid):
            pid = (pid + 8) & 0xFFFFFFF8
    ivs = sequential_ivs(rng)
    return pid, ivs, (rng.next16(), rng.next16())


def mystry_origins():
    """MystryMew: each table seed and the four Mew after it, five calls
    apart, except the released seed, of which only the second sibling."""
    origins = set()
    for table_seed in MYSTRY_SEEDS:
        seed = table_seed
        for sibling in range(5):
            if table_seed != MYSTRY_RELEASED_SEED or sibling == MYSTRY_KEPT_SIBLING:
                origins.add(seed)
            seed = gba_advance(seed, 5)
    return origins


def _states_with_top(top):
    return (top << 16 | low for low in range(0x10000))


def gba_origins(method, pid, ivs, id_xor):
    """Every origin `method` allows that makes this PID and these IVs."""
    if method in ('BACD_R', 'BACD_R_A'):
        candidates = range(0x10000)
    elif method == 'BACD_RBCD':
        candidates = range(BERRY_FIX_LAST_SEED + 1)
    elif method == 'BACD_TA':
        candidates = range(0x10000)
    elif method == 'BACD_M':
        candidates = mystry_origins()
    elif method == 'BACD_U':
        candidates = (gba_prev(s) for s in _states_with_top(pid >> 16))
    elif method == 'BACD_U_AX':
        b16 = pid & 0xFFFF
        candidates = (gba_prev(s) for s in _states_with_top((pid >> 16) ^ id_xor ^ b16))
    elif method == 'Method_2':
        candidates = (gba_prev(s) for s in _states_with_top(pid & 0xFFFF))
    else:
        raise ValueError(f'no GBA method {method}')
    found = []
    for origin in candidates:
        made_pid, made_ivs, after = generate(method, origin, id_xor)
        if made_pid == pid and made_ivs == ivs:
            found.append((origin, after))
    return found


def cxd_origins(pid, ivs, id_xor):
    """MethodCXD (Colosseum gifts): two IV calls of 15 bits, the ability's
    call, then PID calls, high half first, again while it is shiny."""
    found = []
    first = ivs & 0x7FFF
    for top in (first, first | 0x8000):
        for state in _states_with_top(top):
            rng = Rng(state, XD_MULT, XD_ADD)
            if rng.next16() & 0x7FFF != ivs >> 15:
                continue
            rng.next16()                # ability
            while True:
                made = rng.next16() << 16 | rng.next16()
                if not is_shiny(id_xor, made):
                    break
            if made == pid:
                found.append(xd_prev(state))
    return found


def channel_origins(pid, ivs, tid, sid):
    """ChannelJirachi.SetValuesFromSeedChannel, with the values it decides:
    [(origin, held item, version, trainer gender)]."""
    found = []
    for state in _states_with_top(sid):
        rng = Rng(state, XD_MULT, XD_ADD)
        pid1, pid2 = rng.next16(), rng.next16()
        made = pid1 << 16 | pid2
        if (0 if pid2 > 7 else 1) != (pid1 ^ sid ^ tid):
            made ^= 0x80000000
        if made != pid:
            continue
        item = (rng.next16() >> 15) + 169
        version = 1 + (rng.next16() >> 15)       # 1 Sapphire, 2 Ruby
        gender = rng.next16() >> 15
        made_ivs = 0
        for i in range(6):
            made_ivs |= (rng.next16() >> 11) << (5 * i)
        if made_ivs == ivs:
            found.append((xd_prev(state), item, version, gender))
    return found


# GiftGender3 and the events' other picks: a bit of the calls after the IVs
# chooses between two values (the trainer's gender, name or held item).
CALL_BITS = {
    'S7': lambda after: ((after[0] >> 7) & 1) ^ 1,
    'D3': lambda after: (after[0] // 3) & 1,
    'S3': lambda after: (after[0] >> 3) & 1,
    'SG15': lambda after: after[1] >> 15,
}


def periodic_weight(rand, period):
    """PCJPFifthAnniversary.GetPeriodicWeight."""
    high = rand >> 16
    first = ((high << 2) & 0xFFFF) + high
    second = ((rand & 0xFFFF) << 1) + (first >> 16)
    second += high + (second >> 16)
    return (period * (second & 0xFFFF)) >> 16


def table_origins(pid, ivs, id_xor):
    """The PCJP 5th anniversary eggs: [(origin, entry, with Wish, shiny)] of
    the 16-bit origins that make this PID and these IVs. Two calls pick the
    entry (eighths of 1000; the first two are Pichu's, shiny for the last 25
    of their 125); a shiny one is BACD_S, the rest BACD_A."""
    found = []
    for origin in range(0x10000):
        rng = gba(origin)
        weight = periodic_weight(rng.next16() << 16 | rng.next16(), 1000)
        eighth = weight // 125
        shiny = eighth >> 1 == 0 and weight % 125 >= 100
        if shiny:
            x16 = rng.next16()
            rng.next16()
            made = x16 << 16 | ((x16 ^ id_xor) & 0xFFF8) | (rng.next16() & 7)
        else:
            made = rng.next16() << 16 | rng.next16()
            if is_shiny(id_xor, made):
                made = (made + 8) & 0xFFFFFFF8
        if made == pid and sequential_ivs(rng) == ivs:
            found.append((origin, eighth >> 1, eighth & 1, shiny))
    return found


def check(method, mon, rules=()):
    """None when the Pokemon's random values follow `method`, else what does
    not. `mon` is the rig's decoding of it; `rules` are (CALL_BITS key, the
    two values, the value the Pokemon has)."""
    tid, sid, pid, ivs = mon['ot_id'], mon['secret_id'], mon['personality'], mon['ivs']
    id_xor = tid ^ sid
    if method == 'CXD':
        return None if cxd_origins(pid, ivs, id_xor) else 'no Colosseum seed makes this PID and these IVs'
    if method == 'Channel':
        for _, item, version, gender in channel_origins(pid, ivs, tid, sid):
            if (item, version, gender) == (mon['held_item'], mon['met_game'], mon['ot_gender']):
                return None
        return 'no Channel seed makes this PID, IVs, item, game and gender'
    origins = gba_origins(method, pid, ivs, id_xor)
    if not origins:
        return f'no {method} origin makes PID {pid:08X} and IVs {ivs:08X}'
    for origin, after in origins:
        if all(values[CALL_BITS[by](after)] == actual for by, values, actual in rules):
            return None
    return f'{len(origins)} {method} origins make this PID and IVs, none the picks {rules}'
