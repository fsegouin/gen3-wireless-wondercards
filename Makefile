# Builds the sender ROM: the base exported to build/, our patches and overlay
# applied to it, the cards packed into it, then the base's own build. The
# cards are the card maker's (cardmaker/, built into build/cards/ whenever
# its sources change) and the GB-Link repository's item cards and utilities.
#
#   gmake            build build/sender.gba
#   gmake baseline   run the pipeline without patches or overlay and check the
#                    ROM is byte-identical to the original
#   gmake cards      build the card maker's cards and combine them with the
#                    GB-Link repository's into build/cards/wc3
#   gmake test       run the card packer's, the card combiner's and the BPS
#                    tool's tests
#   gmake link-test  run the sender against receiving games in linkrig/
#   gmake link-test-full
#                    every pick-up chain: each card on each receiving game
#   gmake screens    write a PNG of each of the sender's screens to build/screens
#   gmake patch AURORA_ROM=<dump>
#                    build build/sender.gba, then the release's BPS patch from
#                    <dump>, your dump of the original cartridge, to it:
#                    build/gen3-wireless-wondercards.bps
#   gmake patch-tree export the base with our patches applied to
#                    build/patch-tree, to edit them (docs/development.md)
#   gmake agbcc      build agbcc into build/tools/agbcc
#   gmake clean      remove what the builds and tests made, but not agbcc or
#                    build/patch-tree
#
# AGBCC is the agbcc install directory (bin/, include/, lib/), by default
# build/tools/agbcc. See README.md and docs/development.md.

ifneq ($(filter 3.81 3.80,$(MAKE_VERSION)),)
$(error GNU Make 3.82 or later is needed: run gmake)
endif

BASE     := external/pokeaurora
GBLINK   := external/gblink-wondercards
WC3      := $(GBLINK)/wc3
MANIFEST := cards/events.tsv
BUILD    := build
AGBCC    ?= $(BUILD)/tools/agbcc
PYTHON   ?= python3

# The base needs GNU cpp, and C17: GCC 15 and later default to C23, under
# which a base header picks a prototype agbcc rejects.
BASE_CPP := arm-none-eabi-cpp -std=gnu17

AGBCC_REPO   := https://github.com/pret/agbcc.git
AGBCC_COMMIT := da598c1d918402c42c0c0d7128ba14567f3175e9

# The cartridge's size, which the base pads its ROM to: one that outgrows it
# is not padded, and would not fit.
ROM_SIZE := 4194304

# The original ROM's SHA-1, which the base builds to without our changes,
# and the command that prints a file's.
BASELINE_SHA1 := 94a21d133e3f1b1a2129f450a9bc753d12c13b09
SHA1          := $(PYTHON) -c 'import hashlib, sys; print(hashlib.sha1(open(sys.argv[1], "rb").read()).hexdigest())'

# The release's patch, made from AURORA_ROM, a dump of the original cartridge.
RELEASE_PATCH := $(BUILD)/gen3-wireless-wondercards.bps

PATCHES := $(sort $(wildcard patches/*.patch))
OVERLAY := $(wildcard overlay)

# The card maker's cards, built from everything it reads: its code, data and
# descriptions, and the GB-Link repository's table of the games' addresses.
# The packer reads the combined tree (tools/combine_cards.py).
CARDMAKER_WC3   := $(BUILD)/cards/cardmaker
CARDMAKER_STAMP := $(BUILD)/cards/cardmaker.stamp
CARDMAKER_SRC   := $(shell find cardmaker \( -name build -o -name tests -o -name __pycache__ \) -prune \
                     -o -type f \( -name '*.py' -o -name '*.s' -o -name '*.tsv' -o -name '*.toml' -o -name '*.pk3' \) -print) \
                   $(GBLINK)/tools/native-cards/roms.mjs
CARDS           := $(BUILD)/cards/wc3

.PHONY: all cards baseline test link-test link-test-full screens patch patch-tree agbcc clean
.DEFAULT_GOAL := all

# $(call pipeline,<tree>,<patches>,<overlay>): export the base's checked-out
# commit to <tree>, apply the patches in name order, copy the overlay over it
# with the headers of its fonts, pack the cards into it, check agbcc and the
# assembler take the card data, and build the ROM.
define pipeline
	@test -e $(BASE)/.git || { echo 'The submodules are missing: run git submodule update --init' >&2; exit 1; }
	@test -x $(AGBCC)/bin/agbcc || { echo 'No agbcc in $(AGBCC): run gmake agbcc, or set AGBCC' >&2; exit 1; }
	rm -rf $(1)
	mkdir -p $(1)
	git -C $(BASE) archive HEAD | tar -x -C $(1)
	ln -s $(abspath $(AGBCC)) $(1)/tools/agbcc
	for patch in $(2); do git apply --directory=$(1) "$$patch" || exit 1; done
	$(if $(3),cp -R $(3)/. $(1)/ && $(PYTHON) tools/kiosk_font.py $(1))
	$(PYTHON) tools/pack_cards.py $(CARDS) $(MANIFEST) $(1)
	$(MAKE) -C $(1) CPP="$(BASE_CPP)" PYTHON=$(PYTHON) build/data/wondercards.o
	cd $(1) && $(BASE_CPP) -nostdinc -undef -I include -I tools/agbcc/include -iquote include \
		-include include/wondercards.h /dev/null -o build/wondercards_h.i \
		&& tools/agbcc/bin/agbcc build/wondercards_h.i -o build/wondercards_h.s
	$(MAKE) -C $(1) CPP="$(BASE_CPP)" PYTHON=$(PYTHON)
endef

$(CARDMAKER_STAMP): $(CARDMAKER_SRC)
	@test -e $(GBLINK)/.git || { echo 'The submodules are missing: run git submodule update --init' >&2; exit 1; }
	rm -rf $(CARDMAKER_WC3) $@
	$(PYTHON) -m cardmaker build --out $(CARDMAKER_WC3)
	$(PYTHON) -m cardmaker build cardmaker/extras --out $(CARDMAKER_WC3)
	touch $@

cards: $(CARDMAKER_STAMP)
	$(PYTHON) tools/combine_cards.py $(CARDS) $(CARDMAKER_WC3) $(WC3)

all: cards
	$(call pipeline,$(BUILD)/sender,$(PATCHES),$(OVERLAY))
	@size=$$(wc -c < $(BUILD)/sender/aurora_ticket.gba); [ $$size -eq $(ROM_SIZE) ] || \
		{ echo "The ROM has $$size bytes: it must fill the cartridge's $(ROM_SIZE) exactly" >&2; exit 1; }
	cp $(BUILD)/sender/aurora_ticket.gba $(BUILD)/sender.gba
	@echo 'Built $(BUILD)/sender.gba'

baseline: cards
	$(call pipeline,$(BUILD)/baseline,,)
	@sha1=$$($(SHA1) $(BUILD)/baseline/aurora_ticket.gba); \
	if [ "$$sha1" = $(BASELINE_SHA1) ]; then \
		echo "Baseline OK: the pipeline builds the original ROM, SHA-1 $$sha1"; \
	else \
		echo "Baseline FAILED: SHA-1 $$sha1, expected $(BASELINE_SHA1)" >&2; exit 1; \
	fi

test: cards
	$(PYTHON) -m unittest discover -s tests

# Needs build/sender.gba (gmake) and a set-up linkrig/ (linkrig/README.md).
link-test:
	$(PYTHON) -m unittest discover -s tests/link

link-test-full:
	$(PYTHON) -m unittest discover -s tests/link -p 'full_*.py'

screens:
	$(PYTHON) tests/link/screens.py

# The dump is checked before the build, so that a wrong one fails at once. Its
# path is read from the environment, where make puts command-line variables,
# so that spaces and quotes in it need no care (make still reads a `$` in it:
# write it `$$`).
patch:
	@test -n "$$AURORA_ROM" || { echo 'No dump given: run gmake patch AURORA_ROM=<file>, the file being your dump of the Aurora Ticket distribution cartridge (USA, game code JPAJ, 4 MiB), often named "JPAJ - Aurora Ticket (USA).gba"' >&2; exit 1; }
	@test -f "$$AURORA_ROM" || { echo "AURORA_ROM is not a file: $$AURORA_ROM" >&2; exit 1; }
	@sha1=$$($(SHA1) "$$AURORA_ROM") || exit 1; [ "$$sha1" = $(BASELINE_SHA1) ] || \
		{ echo "$$AURORA_ROM has SHA-1 $$sha1: it must be a dump of the Aurora Ticket distribution cartridge (USA, game code JPAJ), SHA-1 $(BASELINE_SHA1), often named \"JPAJ - Aurora Ticket (USA).gba\"" >&2; exit 1; }
	$(MAKE) all
	$(PYTHON) tools/make_bps.py create "$$AURORA_ROM" $(BUILD)/sender.gba $(RELEASE_PATCH)

# The base as a git repository whose index holds the original files and whose
# working tree has our patches applied: `git diff` there is the patch set.
patch-tree:
	@test -e $(BASE)/.git || { echo 'The submodules are missing: run git submodule update --init' >&2; exit 1; }
	rm -rf $(BUILD)/patch-tree
	mkdir -p $(BUILD)/patch-tree
	git -C $(BASE) archive HEAD | tar -x -C $(BUILD)/patch-tree
	git -C $(BUILD)/patch-tree init -q
	git -C $(BUILD)/patch-tree add -A
	for patch in $(abspath $(PATCHES)); do git -C $(BUILD)/patch-tree apply "$$patch" || exit 1; done

agbcc:
	rm -rf $(BUILD)/tools/agbcc-src $(BUILD)/tools/agbcc
	git clone $(AGBCC_REPO) $(BUILD)/tools/agbcc-src
	git -C $(BUILD)/tools/agbcc-src checkout --detach $(AGBCC_COMMIT)
	cd $(BUILD)/tools/agbcc-src && ./build.sh && ./install.sh $(abspath $(BUILD))

clean:
	rm -rf $(BUILD)/sender $(BUILD)/baseline $(BUILD)/sender.gba $(RELEASE_PATCH) $(BUILD)/cards \
	       $(BUILD)/link-test $(BUILD)/link-test-japanese $(BUILD)/screens $(BUILD)/demo
