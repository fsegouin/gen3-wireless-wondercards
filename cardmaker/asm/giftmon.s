@ Gift Pokemon, from the card's data block (card_data, in data.inc, which the
@ builder writes): which Pokemon there are, and how the game makes them. One
@ routine serves every card and every game. The builder sets each F_ symbol
@ to 1 only when the card's data uses that part, to keep the card small; the
@ game's addresses (roms.mjs) are --defsym parameters too.
@
@ `give_mon` makes the Pokemon in ENEMY_PARTY's first slot, puts it in the
@ next party slot or else the PC (by the routine GiveMonToPlayer uses, which
@ unlike GiveMonToPlayer keeps the OT), and registers it in the Pokedex
@ unless the gift says not to (an Egg). VAR_RESULT = MON_GIVEN_TO_PARTY,
@ MON_GIVEN_TO_PC or MON_CANT_GIVE; VAR_0x8006 = its species, for messages.
@
@ `offer`, on cards whose player chooses: the species of gift VAR_0x8004 in
@ VAR_0x8006 and VAR_RESULT 1, or VAR_RESULT 0 past the last gift.
@
@ ---- the data block (offsets count from card_data)
@  0  u8 gift count, u8 calls after the IVs (two at most)
@  2  u16 offset of the table: the pick table that chooses a gift at
@     random, or the MYSTRY seed table
@  4  u16 offset of the common fields, which every gift gets
@  6  u8 calls before the PID, u8 calls between the PID and the IVs
@  8  u16 trainer id, u16 secret id, u16 how many trainer ids (with
@     F_OT_RANDOM: one of that many, from the trainer id up)
@ 14  u8 what each call after the IVs keeps (POST_*) in registers 0 and 1
@ 16  u8 offset of each gift / 2 (each 2-aligned)
@
@ Every gift of a card shares its method, so the builder sets one F_ symbol
@ for the method (F_GAME, F_CHANNEL, F_CXD or F_GBA with at most one of
@ F_SEED32, F_BERRY_FIX, F_MYSTRY), at most one for the PID (F_PID_*) and
@ at most one for the trainer id (F_OT_PLAYER, F_OT_RANDOM; neither: the
@ card's own), and the routine has only that code.
@
@ A gift: u16 species (the games' internal number), u8 level, u8 flags
@ (GIFT_*), then with GIFT_EXACT the 80 bytes of a box Pokemon, encrypted as
@ the game keeps it, and nothing else; or with F_FIXED its u32 PID and u32
@ IVs (as halfwords: the gift is only 2-aligned); with GIFT_MOVES u16
@ moves[4], set with SetMonMoveSlot so that their PP are too; with GIFT_MAIL
@ the 36 bytes of the Mail it holds (struct Mail); then the gift's fields.
@ A gift with Mail goes to the party only, its Mail into the first free one
@ of SaveBlock1's six party Mail, as GiveMailToMon does: with the party full
@ or no Mail free, it cannot be given.
@
@ Fields: u8 MON_DATA_* field, u8 length, the payload (SetMonData reads its
@ values a byte at a time, so they need no alignment); 0xFF ends the list,
@ and 0xFE in a gift's list goes on to the common fields.
@ The value SetMonData gets is
@   length < 0x80: the payload itself;
@   length 0x80 | n: an n-byte payload starting with a kind:
@     VALUE_REGISTER, r: register r;
@     VALUE_BY_REGISTER, r, size, 0, entries: the entry register r numbers;
@     VALUE_PICK, size, pick table, entries: an entry picked by Random().
@ A pick table: u8 count, u8 total weight (255 at most), a u8 weight per
@ entry. Entries are `size` bytes each.
@
@ The MYSTRY seed table: u16 the seed that has only one Pokemon, u8 that
@ one's place, u8 count, u16 seeds.
@
@ Registers are three words in give_mon's frame: what the calls after the
@ IVs keep, or Pokemon Channel's berry, game and OT gender bits.
@
@ ---- the methods (PKHeX's names in brackets)
@ F_GBA: the origin seed is Random() [BACD_R]; with F_SEED32, two calls of
@ Random(), the first the low half [BACD_U]; with F_BERRY_FIX, Random() % 214
@ [BACD_RBCD]; with F_MYSTRY, seed number Random() % count of the table,
@ then (Random() & 3) + 1 Pokemon along at 5 calls each, or the given place
@ for the seed that has only one [BACD_M].
@ The GBA LCG then runs the calls before the PID, the PID, the calls
@ between, two calls of IVs (15 bits each: HP, Attack, Defense, then Speed,
@ Sp. Atk, Sp. Def) and the calls after.
@ The PID: high half, low half; with F_PID_ANTI_ADD, +8 and rounded down to
@ a multiple of 8 where that would be shiny. F_PID_ANTI_XOR: a high call A
@ of 8 or more, a low call B, PID (A ^ B ^ TID ^ SID) << 16 | B.
@ F_PID_SHINY: X, an unused call, B; PID X << 16 | ((X ^ TID ^ SID) & ~7) |
@ (B & 7). F_PID_LOW_FIRST: low half, high half [Method_2].
@ F_GAME: CreateMon's own PID and IVs, from Random(). With F_PID_DAYCARE,
@ the PID is ours, made as the Day Care makes an Egg's: the low half
@ Random() % 0xFFFE + 1, drawn when the Egg appears; DAYCARE_GAP calls later
@ the high half, drawn when the player takes it; one call more, then the IVs
@ CreateMon draws. Drawn next to each other, the halves and the IVs would
@ follow an event method (BACD), which PKHeX refuses for an Egg.
@ F_CHANNEL: Pokemon Channel's GameCube LCG run [Channel].
@ F_CXD: COLOSSEUM's GameCube LCG run, never shiny [CXD].
@ F_FIXED: the gift's own PID and IVs, worked out by the builder from the
@ seed the original stored [Method_1, Method_4].
@ F_TABLE: the PCJP 5th anniversary table [BACD_TA, BACD_TS]: after the
@ origin seed, two calls pick one of the eight gifts (1000 split in eighths)
@ and whether it is shiny (Pichu's last 25 of 125); then the PID, F_PID_SHINY
@ for a shiny one, else F_PID_ANTI_ADD.

    .syntax unified
    .thumb
    .text
    .align 2

    .equ M_AFTER, 1
    .equ TABLE, 2
    .equ COMMON, 4
    .equ M_BEFORE, 6
    .equ M_BETWEEN, 7
    .equ TRAINER_ID, 8
    .equ TRAINER_IDS, 12
    .equ M_KEEP, 14
    .equ GIFTS, 16
    .equ POST_KINDS, F_POST_BIT7_INVERTED + F_POST_DIV3 + F_POST_BIT3 + F_POST_BIT15
    .equ REGISTERS_USED, POST_KINDS + F_CHANNEL     @ fields can read the registers
    .equ GIFT_POKEDEX, 1
    .equ DAYCARE_GAP, 16
    .equ GIFT_MOVES, 2
    .equ GIFT_EXACT, 4
    .equ GIFT_MAIL, 8
    .equ FIELDS_AT, 4 + 8 * F_FIXED     @ where a gift's moves, Mail and fields start
    .equ MAIL_SIZE, 36
    .equ MAIL_ITEM, 0x20                @ Mail.itemId; 0 is a free Mail
    .equ TABLE_ENTRY, 125
    .equ TABLE_SHINY_FROM, 100
    .equ END, 0xFF
    .equ COMMON_NEXT, 0xFE
    .equ VALUE_REGISTER, 0
    .equ VALUE_BY_REGISTER, 1
    .equ VALUE_PICK, 2
    .equ POST_SKIP, 0
    .equ POST_BIT7_INVERTED, 1          @ (~call >> 7) & 1
    .equ POST_DIV3, 2                   @ (call / 3) & 1
    .equ POST_BIT3, 3                   @ (call >> 3) & 1
    .equ POST_BIT15, 4                  @ call >> 15

    .equ PARTY_SIZE, 6
    .equ MON_SIZE, 100
    .equ BOX_MON_SIZE, 80
    .equ MON_MAIL, 0x55
    .equ MAIL_NONE, 0xFF
    .equ OT_ID_PRESET, 1
    .equ USE_RANDOM_IVS, 32
    .equ MON_DATA_HP_IV, 39
    .equ MON_GIVEN_TO_PARTY, 0
    .equ MON_CANT_GIVE, 2
    .equ FLAG_SET_SEEN, 2
    .equ FLAG_SET_CAUGHT, 3
    .equ SB2_TRAINER_ID, 0x0A           @ SaveBlock2.playerTrainerId
    .equ BERRY_FIX_SEEDS, 214           @ PKHeX: the seed is at most 213
    .equ MYSTRY_CALLS, 5                @ calls per MYSTRY Mew

    .equ VAR_RESULT, SPECIAL_VAR_RESULT - SPECIAL_VAR_8004   @ from VAR_0x8004
    .equ VAR_0x8006, 4

    @ give_mon's frame: CreateMon's four stack arguments (hasFixedPersonality,
    @ the PID, otIdType, the OT id), then:
    .equ OT_ID, 12
    .equ IVS, 16                        @ packed as the game keeps them; -1: CreateMon's
    .equ VALUE, 20                      @ a value for SetMonData
    .equ REGISTERS, 24                  @ three words
    .equ FRAME, 36

@ r4 = the gift, r5 = card_data, r6 = the LCG's state, r7 = the PID.
give_mon:
    push {r4, r5, r6, r7, lr}
    sub sp, #FRAME
.if F_RANDOM_GIFT
    adr r0, card_data
    ldrh r1, [r0, #TABLE]
    adds r0, r0, r1
    bl pick
.elseif F_CHOOSE
    ldr r0, p_var_8004
    ldrh r0, [r0]
    subs r0, #1                         @ offer counted it
.else
    movs r0, #0
.endif
    bl gift
.if F_EXACT
    ldrb r0, [r4, #3]
    lsrs r0, r0, #3                     @ GIFT_EXACT
    bcc 3f
    ldr r1, p_mon                       @ the box Pokemon, then the party
    movs r2, #0                         @ Pokemon's zeros
1:  movs r3, #0
    cmp r2, #BOX_MON_SIZE
    bcs 2f
    adds r3, r4, r2
    ldrh r3, [r3, #4]
2:  strh r3, [r1, r2]
    adds r2, #2
    cmp r2, #MON_SIZE
    bcc 1b
    movs r0, #MAIL_NONE
    adds r1, #MON_MAIL
    strb r0, [r1]
    b stats
3:
.endif
    ldr r7, [r5, #TRAINER_ID]           @ and the secret id
.if F_OT_PLAYER
    ldr r2, p_sb2
    ldr r2, [r2]
    ldrh r7, [r2, #SB2_TRAINER_ID]
    ldrh r0, [r2, #SB2_TRAINER_ID + 2]
    lsls r0, r0, #16
    orrs r7, r0
.elseif F_OT_RANDOM
    bl random
    ldrh r1, [r5, #TRAINER_IDS]
    svc #6                              @ Div: r1 = Random() % how many
    adds r7, r7, r1
.endif
    str r7, [sp, #OT_ID]
    movs r0, #OT_ID_PRESET
    str r0, [sp, #8]
.if F_GAME
    movs r0, #0
    mvns r0, r0
    str r0, [sp, #IVS]                  @ CreateMon makes the IVs
.if F_PID_DAYCARE
    bl random
    movs r1, #1
    lsls r1, r1, #16
    subs r1, #2
    svc #6                              @ Div: r1 = Random() % 0xFFFE
    adds r7, r1, #1                     @ the low half
    movs r6, #DAYCARE_GAP
1:  bl random
    subs r6, #1
    bne 1b
    bl random
    lsls r0, r0, #16
    orrs r7, r0                         @ the high half
    str r7, [sp, #4]
    bl random                           @ the call between the PID and the IVs
    movs r0, #1                         @ the PID is ours
.else
    movs r0, #0                         @ and the PID
.endif
    str r0, [sp, #0]
    movs r3, #USE_RANDOM_IVS
    b create
.elseif F_CHANNEL
    b channel
.elseif F_CXD
    b cxd
.elseif F_FIXED
    ldrh r0, [r4, #4]
    ldrh r1, [r4, #6]
    lsls r1, r1, #16
    orrs r0, r1
    str r0, [sp, #4]                    @ the PID
    ldrh r0, [r4, #8]
    ldrh r1, [r4, #10]
    lsls r1, r1, #16
    orrs r0, r1
    str r0, [sp, #IVS]
    b fixed_pid
.elseif F_GBA
    bl random
    lsls r6, r0, #16
    lsrs r6, r6, #16                    @ the origin seed
.if F_SEED32
    bl random
    lsls r0, r0, #16
    orrs r6, r0
.elseif F_BERRY_FIX
    movs r0, r6
    movs r1, #BERRY_FIX_SEEDS
    svc #6                              @ Div: r1 = Random() % 214
    movs r6, r1
.elseif F_MYSTRY
    ldrh r7, [r5, #TABLE]
    adds r7, r5, r7
    movs r0, r6
    ldrb r1, [r7, #3]
    svc #6                              @ Div: r1 = Random() % count
    lsls r1, r1, #1
    adds r1, r7, r1
    lsls r2, r6, #30
    lsrs r2, r2, #30
    adds r2, #1                         @ 1 to 4 along
    ldrh r6, [r1, #4]                   @ the seed
    ldrh r0, [r7]
    cmp r0, r6
    bne 1f
    ldrb r2, [r7, #2]                   @ the one place this seed has
1:  movs r1, #MYSTRY_CALLS
    muls r2, r1
    bl calls
.endif
.if F_TABLE
    bl rand16
    movs r7, r0                         @ the high half
    bl rand16                           @ and the low half: PKHeX GetPeriodicWeight
    lsls r1, r7, #18
    lsrs r1, r1, #16
    adds r1, r1, r7
    lsrs r1, r1, #16                    @ (((high << 2) & 0xFFFF) + high) >> 16
    lsls r0, r0, #1
    adds r0, r0, r1
    lsrs r1, r0, #16
    adds r0, r0, r1
    adds r0, r0, r7
    lsls r0, r0, #16
    lsrs r0, r0, #16
    movs r1, #TABLE_ENTRY
    lsls r1, r1, #3
    muls r0, r1
    lsrs r0, r0, #16                    @ 0 to 999
    movs r1, #TABLE_ENTRY
    svc #6                              @ Div: r0 = the gift, r1 = the place in its 125
    movs r7, #0
    cmp r0, #2
    bcs 1f
    cmp r1, #TABLE_SHINY_FROM
    bcc 1f
    movs r7, #1                         @ shiny
1:  bl gift
.endif
.if F_CALLS
    ldrb r2, [r5, #M_BEFORE]
    bl calls
.endif
.if F_PID_SHINY
.if F_TABLE
    cmp r7, #0
    beq 5f
.endif
    bl rand16
    movs r7, r0                         @ X
    bl rand16                           @ unused
    bl rand16                           @ B
    movs r1, #7
    ands r0, r1
    ldr r1, [sp, #OT_ID]
    eors r1, r7
    lsrs r2, r1, #16
    eors r1, r2
    lsrs r1, r1, #3
    lsls r1, r1, #19
    lsrs r1, r1, #16                    @ (X ^ TID ^ SID) & 0xFFF8
    orrs r0, r1
    lsls r7, r7, #16
    orrs r7, r0
.if F_TABLE
    b 6f
5:
.endif
.endif
.if F_PID_ANTI_XOR
1:  bl rand16
    lsrs r1, r0, #3
    beq 1b                              @ A must be 8 or more
    movs r7, r0
    bl rand16
    eors r7, r0
    ldr r1, [sp, #OT_ID]
    eors r7, r1
    lsrs r1, r1, #16
    eors r7, r1
    lsls r7, r7, #16
    orrs r7, r0
.elseif F_PID_LOW_FIRST
    bl rand16
    movs r7, r0
    bl rand16
    lsls r0, r0, #16
    orrs r7, r0
.elseif F_PID_SHINY == 0 || F_TABLE
    bl rand16
    lsls r7, r0, #16
    bl rand16
    orrs r7, r0
.if F_PID_ANTI_ADD
    bl shiny_bits
    bne 1f
    adds r7, #8
    lsrs r7, r7, #3
    lsls r7, r7, #3
1:
.endif
.endif
6:  str r7, [sp, #4]
.if F_CALLS
    ldrb r2, [r5, #M_BETWEEN]
    bl calls
.endif
    bl rand16
    lsls r2, r0, #17
    lsrs r2, r2, #17
    bl rand16
    lsls r0, r0, #17
    lsrs r0, r0, #2
    orrs r0, r2
    str r0, [sp, #IVS]
.if POST_KINDS
    movs r2, #0
1:  ldrb r0, [r5, #M_AFTER]             @ the calls after the IVs
    cmp r2, r0
    bcs fixed_pid
    bl rand16
.if POST_KINDS > 1
    adds r1, r5, r2
    ldrb r1, [r1, #M_KEEP]
.endif
.if F_POST_BIT7_INVERTED
.if POST_KINDS > 1
    cmp r1, #POST_BIT7_INVERTED
    bne 2f
.endif
    mvns r0, r0
    lsrs r0, r0, #7
2:
.endif
.if F_POST_DIV3
.if POST_KINDS > 1
    cmp r1, #POST_DIV3
    bne 2f
.endif
    movs r1, #3
    svc #6                              @ Div: r0 = call / 3
2:
.endif
.if F_POST_BIT3
.if POST_KINDS > 1
    cmp r1, #POST_BIT3
    bne 2f
.endif
    lsrs r0, r0, #3
2:
.endif
.if F_POST_BIT15
.if POST_KINDS > 1
    cmp r1, #POST_BIT15
    bne 2f
.endif
    lsrs r0, r0, #15
2:
.endif
    movs r1, #1
    ands r0, r1
    lsls r1, r2, #2
    add r1, sp
    str r0, [r1, #REGISTERS]
    adds r2, #1
    b 1b
.endif
.endif
fixed_pid:
    movs r0, #1
    str r0, [sp, #0]                    @ the PID is ours
    movs r3, #0                         @ IVs 0, set below
create:
    ldr r0, p_mon
    ldrh r1, [r4]
    ldrb r2, [r4, #2]
    ldr r7, p_create_mon
    bl call_r7                          @ CreateMon(mon, species, level, IVs, ...)
    ldr r6, [sp, #IVS]
.if F_GAME
    adds r0, r6, #1
    beq 5f                              @ CreateMon's own
.endif
    movs r7, #MON_DATA_HP_IV
4:  movs r0, #31                        @ each IV, five bits apiece from HP
    ands r0, r6
    lsrs r6, r6, #5
    movs r1, r7
    bl set_value
    adds r7, #1
    cmp r7, #MON_DATA_HP_IV + 6
    bne 4b
5:  movs r7, #FIELDS_AT                 @ the gift's fields, which may go on to the common ones
    adds r7, r4, r7
.if F_MOVES
    ldrb r0, [r4, #3]
    lsrs r0, r0, #2                     @ GIFT_MOVES
    bcc 1f
    adds r7, #8
1:
.endif
.if F_MAIL
    ldrb r0, [r4, #3]
    lsrs r0, r0, #4                     @ GIFT_MAIL
    bcc 1f
    adds r7, #MAIL_SIZE
1:
.endif
1:  ldrb r1, [r7]
    cmp r1, #COMMON_NEXT
    bne 2f
    ldrh r7, [r5, #COMMON]
    adds r7, r5, r7
    b 1b
2:  cmp r1, #END
    beq moves
    ldrb r3, [r7, #1]
    adds r2, r7, #2                     @ the payload
    lsls r0, r3, #25
    lsrs r0, r0, #25
    adds r7, r2, r0                     @ the next field
    cmp r3, #0x80
    bcc 8f                              @ the payload is the value
.if REGISTERS_USED && F_VALUE_PICK
    ldrb r0, [r2]                       @ else its kind
.endif
.if F_VALUE_PICK
.if REGISTERS_USED
    cmp r0, #VALUE_PICK
    bne 3f
.endif
    ldrb r3, [r2, #1]                   @ the entries' size
    lsls r3, r3, #8
    orrs r3, r1
    str r3, [sp, #VALUE]
    adds r0, r2, #2
    bl pick
    ldr r3, [sp, #VALUE]
    lsrs r2, r3, #8
    muls r0, r2
    adds r2, r1, r0                     @ the entry
    lsls r1, r3, #24
    lsrs r1, r1, #24                    @ the field
    b 8f
3:
.endif
.if REGISTERS_USED
.if F_VALUE_BY_REGISTER && F_VALUE_PICK == 0
    ldrb r0, [r2]                       @ the kind
.endif
    ldrb r3, [r2, #1]                   @ the register
    lsls r3, r3, #2
    add r3, sp
    ldr r3, [r3, #REGISTERS]
.if F_VALUE_BY_REGISTER
    cmp r0, #VALUE_BY_REGISTER
    bne 4f
    ldrb r0, [r2, #2]                   @ the entries' size
    muls r3, r0
    adds r2, #4
    adds r2, r2, r3                     @ the entry
    b 8f
4:
.endif
    movs r0, r3                         @ VALUE_REGISTER
    bl set_value
    b 1b
.endif
8:  bl set_data
    b 1b
moves:
.if F_MOVES
    ldrb r0, [r4, #3]
    lsrs r0, r0, #2                     @ GIFT_MOVES
    bcc stats
    movs r6, #0
5:  lsls r1, r6, #1                     @ each move, and its PP
    adds r1, r4, r1
    ldrh r1, [r1, #FIELDS_AT]
    movs r2, r6
    ldr r0, p_mon
    ldr r3, p_set_move_slot
    bl call_r3
    adds r6, #1
    cmp r6, #4
    bne 5b
.endif
stats:
    ldr r0, p_mon
    ldr r7, p_calculate_stats
    bl call_r7
    ldr r0, p_mon
.if PARTY_COUNT + 3 == ENEMY_PARTY
    subs r6, r0, #3                     @ the party count
.else
.if PARTY_COUNT + 3 != PARTY
    .error "the party count is next to neither party"
.endif
    ldr r6, p_party
    subs r6, #3                         @ the party count, just before the party
.endif
    ldrb r7, [r6]
.if F_MAIL
    ldrb r1, [r4, #3]
    lsrs r1, r1, #4                     @ GIFT_MAIL
    bcc 1f
    movs r0, #MON_CANT_GIVE
    cmp r7, #PARTY_SIZE
    bcs 8f                              @ Mail goes to the party only
    ldr r1, p_sb1
    ldr r1, [r1]
    ldr r2, p_mail
    adds r1, r1, r2                     @ SaveBlock1's party Mail
    movs r2, #0
2:  ldrh r3, [r1, #MAIL_ITEM]
    cmp r3, #0
    beq 3f
    adds r1, #MAIL_SIZE
    adds r2, #1
    cmp r2, #PARTY_SIZE
    bcc 2b
    b 8f                                @ none free
3:  ldr r0, p_mon
    adds r0, #MON_MAIL
    strb r2, [r0]                       @ the Pokemon's Mail is that one
    movs r2, #FIELDS_AT
    adds r2, r4, r2
.if F_MOVES
    ldrb r0, [r4, #3]
    lsrs r0, r0, #2                     @ GIFT_MOVES
    bcc 4f
    adds r2, #8
4:
.endif
    movs r3, #MAIL_SIZE - 2
5:  ldrh r0, [r2, r3]
    strh r0, [r1, r3]
    subs r3, #2
    bpl 5b
    ldr r0, p_mon
1:
.endif
    cmp r7, #PARTY_SIZE
    bcc 6f
    ldr r3, p_send_to_pc
    bl call_r3
    b 8f
6:  movs r1, #MON_SIZE                  @ into the next party slot
    muls r1, r7
    ldr r2, p_party
    adds r1, r1, r2
    movs r2, #MON_SIZE - 4
7:  ldr r3, [r0, r2]
    str r3, [r1, r2]
    subs r2, #4
    bpl 7b
    adds r7, #1
    strb r7, [r6]
    movs r0, #MON_GIVEN_TO_PARTY
8:  ldr r1, p_var_8004
    strh r0, [r1, #VAR_RESULT]
    cmp r0, #MON_CANT_GIVE
    beq 9f
    ldrb r0, [r4, #3]
    lsrs r0, r0, #1                     @ GIFT_POKEDEX
    bcc 9f
    ldrh r0, [r4]
    ldr r3, p_species_to_national
    bl call_r3
    movs r6, r0
    movs r1, #FLAG_SET_SEEN
    ldr r7, p_pokedex_flag
    bl call_r7
    movs r0, r6
    movs r1, #FLAG_SET_CAUGHT
    bl call_r7
9:  add sp, #FRAME
    pop {r4, r5, r6, r7, pc}

.if F_CHANNEL
@ Pokemon Channel's calls (PKHeX ChannelJirachi), from a 32-bit seed: until
@ the seed's top two bits have been 1, 2 and 3, the menu's; four calls, a 25%
@ call and one call if it passed, else a 33% call and one call if that
@ passed, else two, to accept; then the secret id, the PID (bit 31 flipped
@ unless (low half < 8) is high half ^ secret id ^ trainer id), the top bit
@ of a call each for registers 0 to 2 (the berry, the game, the OT's gender)
@ and each IV from the top five bits of a call.
channel:
    bl seed32
    movs r2, #0
1:  bl rand16
    lsrs r0, r6, #30
    movs r1, #1
    lsls r1, r0
    orrs r2, r1
    cmp r2, #14
    bcc 1b
    bl rand16
    bl rand16
    bl rand16
    bl rand16
    bl rand16
    movs r1, #1
    lsls r1, r1, #14
    cmp r0, r1
    bls 2f
    bl rand16
    ldr r1, p_third
    cmp r0, r1
    bls 2f
    bl rand16
2:  bl rand16
    bl rand16
    movs r2, r0                         @ the secret id
    bl rand16
    lsls r7, r0, #16
    bl rand16
    orrs r7, r0                         @ the PID
    movs r1, #1
    cmp r0, #8
    bcc 3f
    movs r1, #0
3:  lsrs r0, r7, #16
    eors r0, r2
    ldr r3, [sp, #OT_ID]
    eors r0, r3
    cmp r0, r1
    beq 4f
    movs r0, #1
    lsls r0, r0, #31
    eors r7, r0
4:  str r7, [sp, #4]
    lsls r2, r2, #16
    orrs r3, r2
    str r3, [sp, #OT_ID]
    add r7, sp, #REGISTERS
    movs r3, #0
5:  bl rand16
    lsrs r0, r0, #15
    str r0, [r7, r3]
    adds r3, #4
    cmp r3, #12
    bne 5b
    movs r2, #0
    movs r3, #0
6:  bl rand16
    lsrs r0, r0, #11
    lsls r0, r3
    orrs r2, r0
    adds r3, #5
    cmp r3, #30
    bne 6b
    str r2, [sp, #IVS]
    b fixed_pid
.endif

.if F_CXD
@ COLOSSEUM's calls, from a 32-bit seed: two of IVs, the ability's, then the
@ PID's high and low halves; while that PID is shiny, again from the next
@ seed along.
cxd:
    bl seed32
    movs r2, r6                         @ the first seed
1:  movs r6, r2
    bl rand16
    lsls r7, r0, #17
    lsrs r7, r7, #17
    bl rand16
    lsls r0, r0, #17
    lsrs r0, r0, #2
    orrs r7, r0
    str r7, [sp, #IVS]
    bl rand16                           @ the ability's call
    bl rand16
    lsls r7, r0, #16
    bl rand16
    orrs r7, r0                         @ the PID
    bl shiny_bits
    bne 2f
    movs r6, r2
    bl rand16
    movs r2, r6
    b 1b
2:  str r7, [sp, #4]
    b fixed_pid
.endif

.if F_CHANNEL || F_CXD
@ r6 = a 32-bit seed from two calls of Random(), the first the low half.
seed32:
    push {lr}
    bl random
    movs r6, r0
    bl random
    lsls r0, r0, #16
    orrs r6, r0
    pop {pc}
.endif

.if F_CALLS
@ r2 calls of the LCG.
calls:
    push {lr}
1:  subs r2, #1
    bmi 2f
    bl rand16
    b 1b
2:  pop {pc}
.endif

.if F_PID_ANTI_ADD || F_CXD
@ Z set when the PID in r7 is shiny for the OT id. Called from give_mon's
@ frame.
shiny_bits:
    ldr r1, [sp, #OT_ID]
    lsrs r0, r1, #16
    eors r0, r1
    eors r0, r7
    lsrs r1, r7, #16
    eors r0, r1
    lsls r0, r0, #16
    lsrs r0, r0, #19
    bx lr
.endif

.if F_GBA || F_CHANNEL || F_CXD
@ r0 = the next 16 bits of the LCG, whose state is r6. Uses r0 and r1 only.
rand16:
    ldr r0, p_lcg_mul
    muls r0, r6
    ldr r1, p_lcg_add
    adds r6, r0, r1
    lsrs r0, r6, #16
    bx lr
.endif

@ r4 = gift r0, r5 = card_data; its species in VAR_0x8006.
gift:
    adr r5, card_data
    adds r0, r5, r0
    ldrb r4, [r0, #GIFTS]
    lsls r4, r4, #1
    adds r4, r5, r4
    ldrh r0, [r4]
    ldr r1, p_var_8004
    strh r0, [r1, #VAR_0x8006]
    bx lr

.if F_RANDOM_GIFT || F_VALUE_PICK
@ r0 = a pick table. Returns r0 = the entry Random() % total weight falls
@ in, r1 = the bytes after the table.
pick:
    push {r4, lr}
    movs r4, r0
    bl random
    ldrb r1, [r4, #1]
    svc #6                              @ Div: r1 = Random() % total
    movs r0, #0
    adds r2, r4, #2                     @ the weights
1:  ldrb r3, [r2, r0]
    subs r1, r1, r3
    bcc 2f
    adds r0, #1
    b 1b
2:  ldrb r1, [r4]
    adds r1, r2, r1
    pop {r4, pc}
.endif

.if F_CHOOSE
offer:
    push {r4, r5, lr}
    ldr r1, p_var_8004
    ldrh r0, [r1]
    adds r2, r0, #1
    strh r2, [r1]                       @ the next one
    adr r1, card_data
    ldrb r1, [r1]
    movs r2, #0
    cmp r0, r1
    bcs 1f                              @ past the last
    bl gift
    movs r2, #1
1:  ldr r0, p_var_8004
    strh r2, [r0, #VAR_RESULT]
    pop {r4, r5, pc}
.endif

@ SetMonData on the Pokemon being made: field r1, the value r0, or data at
@ r2. Called from give_mon's frame.
set_value:
    str r0, [sp, #VALUE]
    add r2, sp, #VALUE
set_data:
    ldr r0, p_mon
    ldr r3, p_set_mon_data
call_r3:
    bx r3

call_r7:
    bx r7

random:
    ldr r3, p_random
    bx r3

    .align 2
p_var_8004:            .word SPECIAL_VAR_8004
p_random:              .word RANDOM
.if F_GBA || F_CHANNEL || F_CXD
.if F_GAMECUBE
p_lcg_mul:             .word 0x000343FD
p_lcg_add:             .word 0x00269EC3
.else
p_lcg_mul:             .word 0x41C64E6D
p_lcg_add:             .word 0x00006073
.endif
.endif
.if F_CHANNEL
p_third:               .word 0x547A
.endif
.if F_OT_PLAYER
p_sb2:                 .word SB2_PTR
.endif
.if F_MAIL
p_sb1:                 .word SB1_PTR
p_mail:                .word MAIL_OFFSET
.endif
p_mon:                 .word ENEMY_PARTY
p_create_mon:          .word CREATE_MON
p_set_mon_data:        .word SET_MON_DATA
.if F_MOVES
p_set_move_slot:       .word SET_MON_MOVE_SLOT
.endif
p_calculate_stats:     .word CALCULATE_STATS
p_party:               .word PARTY
p_send_to_pc:          .word SEND_MON_TO_PC
p_species_to_national: .word SPECIES_TO_NATIONAL
p_pokedex_flag:        .word GET_SET_POKEDEX_FLAG

    .align 2
card_data:
    .include "data.inc"
    .align 2
