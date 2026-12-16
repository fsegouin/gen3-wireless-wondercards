#ifndef GUARD_EVENT_SELECT_H
#define GUARD_EVENT_SELECT_H

#include "wondercards.h"

// The event being distributed: an index into gWonderCardIndex.events.
extern u16 gSelectedEvent;

// The games that find the sender. A Wireless Adapter broadcasts one beacon:
// the international games look for a distributor with one serial number, the
// Japanese games for one with another, so the sender serves one or the other.
// The value is the language the sender tells the games it has, in its beacon
// and its link player block. English is found by every international game.
#define SENDER_ENGLISH  2
#define SENDER_JAPANESE 1
extern u8 gSenderLanguage;

// The serial number of the beacon the games of gSenderLanguage look for
u16 SenderSerialNo(void);

const struct WonderCardVariant *FindWonderCard(u16 event, const u8 *gameCode, u8 revision);

#endif // GUARD_EVENT_SELECT_H
