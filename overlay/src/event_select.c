#include "global.h"
#include "event_select.h"

// Initialised, so they land in .data: .bss has no room left (docs/development.md).
u16 gSelectedEvent = 0;
u8 gSenderLanguage = SENDER_ENGLISH;

#define RFU_SERIAL_INTERNATIONAL 0x7F7D
#define RFU_SERIAL_JAPANESE      0x7F7F

u16 SenderSerialNo(void)
{
    return gSenderLanguage == SENDER_JAPANESE ? RFU_SERIAL_JAPANESE : RFU_SERIAL_INTERNATIONAL;
}

// The event's variant for the game build with this game code and revision,
// or NULL if the event has no card for it.
const struct WonderCardVariant *FindWonderCard(u16 event, const u8 *gameCode, u8 revision)
{
    const struct WonderCardEvent *entry = &gWonderCardIndex.events[event];
    u16 i;

    for (i = entry->firstVariant; i < entry->firstVariant + entry->variantCount; i++)
    {
        const struct WonderCardVariant *variant = &gWonderCardIndex.variants[i];

        if (variant->revision == revision && variant->gameCode[0] == gameCode[0]
         && variant->gameCode[1] == gameCode[1] && variant->gameCode[2] == gameCode[2]
         && variant->gameCode[3] == gameCode[3])
            return variant;
    }
    return NULL;
}
