# OdroidLinux SDK: top-level build orchestrator.
#
# Every component (TF-A, U-Boot, Linux, Buildroot) lives in its own git
# repository under src/ and is built out-of-tree into output/<fw>/.
# A firmware config (configs/<fw>_defconfig) selects component configs and
# the SD card layout; "make image" glues the built components into an .img.
#
#   make oga_defconfig      select firmware config
#   make                    build everything and assemble the image
#   make help               list all targets

SDK_DIR    := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
OUTPUT_DIR ?= $(SDK_DIR)/output
DL_DIR     ?= $(SDK_DIR)/dl
CROSS_COMPILE ?= aarch64-linux-gnu-
JOBS       ?= $(shell nproc)

# Command-line variables of this Makefile must not leak into component builds
MAKEOVERRIDES :=

# The components run one after another, each with its own -j$(JOBS): a
# top-level -j would start U-Boot, the kernel and Buildroot at once, three
# times the memory
.NOTPARALLEL:

.DEFAULT_GOAL := all

# ----------------------------------------------------------------------------
# Firmware config selection

FW ?= $(shell cat $(OUTPUT_DIR)/.fw 2>/dev/null)

# Output locations, usable in firmware configs
OUT           := $(OUTPUT_DIR)/$(FW)
IMAGES_DIR    := $(OUT)/images
LINUX_INSTALL := $(OUT)/linux-install
# The board's files, unless the config names another directory
BOARD_DIR     ?= board/$(FW)

FW_DEFCONFIGS := $(notdir $(wildcard $(SDK_DIR)/configs/*_defconfig))

# "make <fw>_defconfig" only selects: no config is loaded then (FW_CONFIG
# stays empty), so it cannot share a command line with other targets
ifneq ($(filter $(FW_DEFCONFIGS),$(MAKECMDGOALS)),)
ifneq ($(words $(MAKECMDGOALS)),1)
$(error Run 'make <fw>_defconfig' on its own, then the other targets)
endif
else ifneq ($(FW),)
FW_CONFIG := $(SDK_DIR)/configs/$(FW)_defconfig
ifeq ($(wildcard $(FW_CONFIG)),)
$(error Firmware config $(FW_CONFIG) not found)
endif
include $(FW_CONFIG)
endif
.PHONY: $(FW_DEFCONFIGS)
$(FW_DEFCONFIGS): %_defconfig:
	@mkdir -p $(OUTPUT_DIR)
	@echo $* > $(OUTPUT_DIR)/.fw
	@echo "Firmware config: $* (output: $(OUTPUT_DIR)/$*)"

# Absolute path for a path relative to the SDK root
sdkpath = $(if $(filter /%,$(1)),$(1),$(SDK_DIR)/$(1))
# In-tree defconfig names stay as they are, paths become absolute
cfgpath = $(if $(findstring /,$(1)),$(call sdkpath,$(1)),$(1))
# "path<sep>suffix" -> "/abs/path<sep>suffix" ($(1)=list $(2)=separator)
sdkpath-pairs = $(foreach e,$(1),$(call sdkpath,$(firstword $(subst $(2), ,$(e))))$(if $(findstring $(2),$(e)),$(2)$(lastword $(subst $(2), ,$(e)))))

# Defaults a firmware config may leave out (BOARD_DIR above: the configs
# expand it at once)
TFA_SRC            ?= src/tf-a
UBOOT_SRC          ?= src/u-boot
LINUX_SRC          ?= src/linux
BUILDROOT_SRC      ?= src/buildroot
BUILDROOT_EXTERNAL ?= board/common/buildroot
BUILDROOT_DEFCONFIG ?= $(BOARD_DIR)/buildroot/defconfig
LINUX_ARCH  ?= arm64
LINUX_IMAGE ?= Image
IMAGE_NAME  ?= $(FW)
IMAGE_ROOTFS_FREE_MB ?= 256

TFA_SRC   := $(call sdkpath,$(TFA_SRC))
UBOOT_SRC := $(call sdkpath,$(UBOOT_SRC))
LINUX_SRC := $(call sdkpath,$(LINUX_SRC))
BUILDROOT_SRC      := $(call sdkpath,$(BUILDROOT_SRC))
BUILDROOT_EXTERNAL := $(call sdkpath,$(BUILDROOT_EXTERNAL))

UBOOT_DEFCONFIG     := $(call cfgpath,$(UBOOT_DEFCONFIG))
LINUX_DEFCONFIG     := $(call cfgpath,$(LINUX_DEFCONFIG))
BUILDROOT_DEFCONFIG := $(call cfgpath,$(BUILDROOT_DEFCONFIG))
UBOOT_FRAGMENTS     := $(foreach f,$(UBOOT_FRAGMENTS),$(call sdkpath,$(f)))
LINUX_FRAGMENTS     := $(foreach f,$(LINUX_FRAGMENTS),$(call sdkpath,$(f)))
LINUX_EXT_MODULES   := $(foreach m,$(LINUX_EXT_MODULES),$(call sdkpath,$(m)))
LINUX_PATCHES       := $(if $(strip $(LINUX_PATCHES)),$(call sdkpath,$(strip $(LINUX_PATCHES))))
UBOOT_PATCHES       := $(if $(strip $(UBOOT_PATCHES)),$(call sdkpath,$(strip $(UBOOT_PATCHES))))

# ----------------------------------------------------------------------------
# Kconfig helpers (U-Boot and Linux)
#
# $(OBJ)/.config is regenerated when its inputs change: the defconfig file,
# a fragment, or the list of inputs itself (stored in .sdk-inputs). Changes
# made with *-menuconfig are kept until then; use *-savedefconfig to keep
# them for good.

# $(1)=objdir $(2)=inputs: rewrite the stamp only when the inputs differ
define inputs-stamp
$(shell mkdir -p $(1) && { test "$$(cat $(1)/.sdk-inputs 2>/dev/null)" = "$(strip $(2))" || echo "$(strip $(2))" > $(1)/.sdk-inputs; })
endef

# $(1)=make command $(2)=objdir $(3)=defconfig $(4)=fragments $(5)=src
define kconfig-configure
	@echo ">>> Configuring $(2)"
	$(if $(findstring /,$(3)),cp $(3) $(2)/.config && $(1) olddefconfig,$(1) $(3))
	$(if $(strip $(4)),$(5)/scripts/kconfig/merge_config.sh -m -O $(2) $(2)/.config $(4) && $(1) olddefconfig && $(SDK_DIR)/scripts/kconfig-check.sh $(2)/.config $(4))
endef

# $(1)=make command $(2)=objdir $(3)=defconfig
define kconfig-savedefconfig
	$(1) savedefconfig
	@if [ -n "$(findstring /,$(3))" ]; then cp $(2)/defconfig $(3) && echo "Saved to $(3)"; else \
		echo "Saved to $(2)/defconfig. The firmware config uses the in-tree '$(3)':"; \
		echo "move the changes to a fragment, or point the *_DEFCONFIG at a file."; fi
endef

.PHONY: check-fw check-cc
check-fw:
	@test -n "$(FW)" || { echo "No firmware config selected: run 'make <name>_defconfig'."; \
		echo "Available:"; ls $(SDK_DIR)/configs | sed -n 's/_defconfig$$//p' | sed 's/^/  /'; exit 1; }

# Cross compiler for TF-A, U-Boot and Linux (Buildroot builds its own)
check-cc: check-fw
	@command -v $(CROSS_COMPILE)gcc >/dev/null || { echo "$(CROSS_COMPILE)gcc not found."; \
		echo "Install it (e.g. 'sudo apt install gcc-$(patsubst %-,%,$(CROSS_COMPILE))') or pass CROSS_COMPILE=..."; exit 1; }

# ----------------------------------------------------------------------------
# Trusted Firmware-A (only for boards with TFA_PLAT)

TFA_OUT  := $(OUT)/tf-a
TFA_BL31 := $(TFA_OUT)/$(TFA_PLAT)/release/bl31/bl31.elf
TFA_MAKE  = $(MAKE) -C $(TFA_SRC) BUILD_BASE=$(TFA_OUT) PLAT=$(TFA_PLAT) \
            CROSS_COMPILE=$(CROSS_COMPILE) $(TFA_MAKE_ARGS)

.PHONY: tfa tfa-clean
tfa: check-cc
	@test -n "$(TFA_PLAT)" || { echo "$(FW) does not use TF-A (TFA_PLAT is not set)"; exit 1; }
	$(TFA_MAKE) -j$(JOBS) bl31

tfa-clean: check-fw
	rm -rf $(TFA_OUT)

# ----------------------------------------------------------------------------
# Patched source trees
#
# With <COMP>_PATCHES (a directory of *.patch, applied in name order) a
# component is built from $(OUT)/<comp>-src: the committed state of its
# source (git archive) with the patches applied, made again when the commit
# or a patch changes. The source stays as checked out; edits not committed
# there are not built then: make them patches. git archive gives every file
# the commit's time, so the files the old and the new patches touch get a
# new one: their objects are rebuilt when a patch changes or goes away.
#
# $(call patched-tree,<label>,<source>,<tree>,<patch files>)
define patched-tree
	@id="$$(git -C $(2) rev-parse HEAD) $$(cat $(4) /dev/null | sha1sum | cut -d' ' -f1)"; \
	if [ "$$(cat $(3)/.sdk-tree 2>/dev/null)" != "$$id" ]; then \
		echo ">>> $(1) tree $(3): $(2) $$(git -C $(2) describe --always) + $(words $(4)) patch(es)"; \
		old="$$(cat $(3)/.sdk-files 2>/dev/null)"; \
		rm -rf $(3) && mkdir -p $(3) && \
		git -C $(2) archive HEAD | tar -x -C $(3) && \
		for p in $(4); do \
			echo "Applying $$(basename $$p)"; \
			patch -d $(3) -p1 -s --no-backup-if-mismatch -i $$p || exit 1; \
		done && \
		new="$$(cat $(4) /dev/null | sed -n 's|^+++ b/||p' | sort -u)" && \
		for f in $$old $$new; do [ ! -e $(3)/$$f ] || touch $(3)/$$f; done && \
		echo "$$new" > $(3)/.sdk-files && \
		echo "$$id" > $(3)/.sdk-tree; \
	fi
endef

# ----------------------------------------------------------------------------
# U-Boot

UBOOT_OUT := $(OUT)/u-boot

# U-Boot patches: see "Patched source trees" above
ifneq ($(UBOOT_PATCHES),)
UBOOT_TREE := $(OUT)/u-boot-src
UBOOT_PATCH_FILES := $(sort $(wildcard $(UBOOT_PATCHES)/*.patch))
else
UBOOT_TREE := $(UBOOT_SRC)
endif

UBOOT_MAKE = $(MAKE) -C $(UBOOT_TREE) O=$(UBOOT_OUT) CROSS_COMPILE=$(CROSS_COMPILE) $(UBOOT_MAKE_ARGS)

ifeq ($(UBOOT_BL31),tf-a)
UBOOT_BL31_FILE := $(TFA_BL31)
UBOOT_DEPS := tfa
else ifneq ($(UBOOT_BL31),)
UBOOT_BL31_FILE := $(call sdkpath,$(UBOOT_BL31))
endif

# Rockchip legacy uboot.img/trust.img for the SPI miniloader
ifeq ($(RK_LEGACY),y)
RKBIN_DIR     := $(call sdkpath,$(RKBIN_DIR))
RK_TRUST_BL31 := $(call sdkpath,$(RK_TRUST_BL31))
RK_LEGACY_IMAGES := $(IMAGES_DIR)/uboot.img $(IMAGES_DIR)/trust.img
endif

# Amlogic FIP: U-Boot as BL33 packed with Amlogic's BL2/BL30/BL31 blobs,
# fetched from AML_FIP_URL/<file> and checked against AML_FIP_HASH
ifneq ($(strip $(AML_FIP_FILES)),)
AML_FIP_BLOBS  := $(OUT)/fip-blobs
AML_FIP_IMAGES := $(IMAGES_DIR)/u-boot-fip.bin $(IMAGES_DIR)/u-boot-fip-mbr.bin
endif

ifneq ($(FW_CONFIG),)
$(call inputs-stamp,$(UBOOT_OUT),$(UBOOT_DEFCONFIG) $(UBOOT_FRAGMENTS))
endif

$(UBOOT_OUT)/.config: $(UBOOT_OUT)/.sdk-inputs $(filter /%,$(UBOOT_DEFCONFIG)) $(UBOOT_FRAGMENTS) | uboot-tree
	$(call kconfig-configure,$(UBOOT_MAKE),$(UBOOT_OUT),$(UBOOT_DEFCONFIG),$(UBOOT_FRAGMENTS),$(UBOOT_TREE))

.PHONY: uboot-tree
uboot-tree: check-fw
ifneq ($(UBOOT_PATCHES),)
	$(call patched-tree,U-Boot,$(UBOOT_SRC),$(UBOOT_TREE),$(UBOOT_PATCH_FILES))
endif

.PHONY: uboot uboot-configure uboot-menuconfig uboot-savedefconfig uboot-clean
uboot: check-cc uboot-tree $(UBOOT_DEPS) $(UBOOT_OUT)/.config
	$(UBOOT_MAKE) -j$(JOBS) $(if $(UBOOT_BL31_FILE),BL31=$(UBOOT_BL31_FILE))
	@mkdir -p $(IMAGES_DIR)
	cp $(addprefix $(UBOOT_OUT)/,$(UBOOT_IMAGES)) $(IMAGES_DIR)/
ifeq ($(RK_LEGACY),y)
	$(SDK_DIR)/scripts/rk-legacy-pack.sh $(RKBIN_DIR) $(UBOOT_OUT) $(RK_TRUST_BL31) $(IMAGES_DIR)
endif
ifneq ($(strip $(AML_FIP_FILES)),)
	$(SDK_DIR)/scripts/fetch-files.sh $(AML_FIP_URL) $(DL_DIR)/$(AML_FIP_NAME) \
		$(call sdkpath,$(AML_FIP_HASH)) $(AML_FIP_BLOBS) $(AML_FIP_FILES)
	AML_DDR_FREQ=$(AML_DDR_FREQ) $(SDK_DIR)/scripts/amlogic-fip.sh $(AML_FIP_BLOBS) $(UBOOT_OUT)/u-boot.bin $(IMAGES_DIR)
endif

uboot-configure: check-cc $(UBOOT_OUT)/.config

uboot-menuconfig: check-cc $(UBOOT_OUT)/.config
	$(UBOOT_MAKE) menuconfig

uboot-savedefconfig: check-cc $(UBOOT_OUT)/.config
	$(call kconfig-savedefconfig,$(UBOOT_MAKE),$(UBOOT_OUT),$(UBOOT_DEFCONFIG))

uboot-clean: check-fw
	rm -rf $(UBOOT_OUT) $(addprefix $(IMAGES_DIR)/,$(notdir $(UBOOT_IMAGES))) $(RK_LEGACY_IMAGES) \
		$(AML_FIP_IMAGES) $(AML_FIP_BLOBS) $(if $(UBOOT_PATCHES),$(UBOOT_TREE))

# ----------------------------------------------------------------------------
# Boot firmware blobs (e.g. Raspberry Pi GPU firmware), fetched by URL and
# checked against BOOTFW_HASH, then copied to images/

ifneq ($(strip $(BOOTFW_FILES)),)
BOOTFW_DEPS := bootfw
endif

.PHONY: bootfw bootfw-clean
bootfw: check-fw
	@test -n "$(strip $(BOOTFW_FILES))" || { echo "$(FW) has no boot firmware (BOOTFW_FILES is not set)"; exit 1; }
	$(SDK_DIR)/scripts/fetch-files.sh $(BOOTFW_URL) $(DL_DIR)/$(BOOTFW_NAME) \
		$(call sdkpath,$(BOOTFW_HASH)) $(IMAGES_DIR) $(BOOTFW_FILES)

bootfw-clean: check-fw
	rm -f $(addprefix $(IMAGES_DIR)/,$(BOOTFW_FILES))

# ----------------------------------------------------------------------------
# Linux

LINUX_OUT := $(OUT)/linux

# Kernel patches: see "Patched source trees" above
ifneq ($(LINUX_PATCHES),)
LINUX_TREE := $(OUT)/linux-src
LINUX_PATCH_FILES := $(sort $(wildcard $(LINUX_PATCHES)/*.patch))
else
LINUX_TREE := $(LINUX_SRC)
endif

LINUX_MAKE = $(MAKE) -C $(LINUX_TREE) O=$(LINUX_OUT) ARCH=$(LINUX_ARCH) CROSS_COMPILE=$(CROSS_COMPILE) $(LINUX_MAKE_ARGS)

ifneq ($(FW_CONFIG),)
$(call inputs-stamp,$(LINUX_OUT),$(LINUX_DEFCONFIG) $(LINUX_FRAGMENTS))
endif

$(LINUX_OUT)/.config: $(LINUX_OUT)/.sdk-inputs $(filter /%,$(LINUX_DEFCONFIG)) $(LINUX_FRAGMENTS) | linux-tree
	$(call kconfig-configure,$(LINUX_MAKE),$(LINUX_OUT),$(LINUX_DEFCONFIG),$(LINUX_FRAGMENTS),$(LINUX_TREE))

.PHONY: linux-tree
linux-tree: check-fw
ifneq ($(LINUX_PATCHES),)
	$(call patched-tree,Kernel,$(LINUX_SRC),$(LINUX_TREE),$(LINUX_PATCH_FILES))
endif

.PHONY: linux linux-configure linux-menuconfig linux-savedefconfig linux-clean
linux: check-cc linux-tree $(LINUX_OUT)/.config
	$(LINUX_MAKE) -j$(JOBS) $(LINUX_IMAGE) modules $(LINUX_DTBS)
	rm -rf $(LINUX_INSTALL)
	mkdir -p $(LINUX_INSTALL)/modules
	cp $(LINUX_OUT)/arch/$(LINUX_ARCH)/boot/$(LINUX_IMAGE) $(LINUX_OUT)/System.map $(LINUX_OUT)/.config $(LINUX_INSTALL)/
	$(foreach d,$(LINUX_DTBS),install -D -m 644 $(LINUX_OUT)/arch/$(LINUX_ARCH)/boot/dts/$(d) $(LINUX_INSTALL)/dtbs/$(d) &&) true
	$(LINUX_MAKE) INSTALL_MOD_PATH=$(LINUX_INSTALL)/modules INSTALL_MOD_STRIP=1 modules_install
	$(foreach m,$(LINUX_EXT_MODULES),\
		$(LINUX_MAKE) M=$(m) MO=$(LINUX_OUT)/extmod/$(notdir $(m)) -j$(JOBS) modules && \
		$(LINUX_MAKE) M=$(m) MO=$(LINUX_OUT)/extmod/$(notdir $(m)) \
			INSTALL_MOD_PATH=$(LINUX_INSTALL)/modules INSTALL_MOD_STRIP=1 modules_install &&) true

linux-configure: check-cc $(LINUX_OUT)/.config

linux-menuconfig: check-cc $(LINUX_OUT)/.config
	$(LINUX_MAKE) menuconfig

linux-savedefconfig: check-cc $(LINUX_OUT)/.config
	$(call kconfig-savedefconfig,$(LINUX_MAKE),$(LINUX_OUT),$(LINUX_DEFCONFIG))

linux-clean: check-fw
	rm -rf $(LINUX_OUT) $(LINUX_INSTALL) $(if $(LINUX_PATCHES),$(LINUX_TREE))

# ----------------------------------------------------------------------------
# Root filesystem (Buildroot)

ROOTFS_OUT := $(OUT)/buildroot
ROOTFS_MAKE = BR2_DL_DIR=$(DL_DIR) $(MAKE) -C $(BUILDROOT_SRC) O=$(ROOTFS_OUT) \
              BR2_EXTERNAL=$(BUILDROOT_EXTERNAL) $(BUILDROOT_MAKE_ARGS)

# Applications (packages of BUILDROOT_EXTERNAL built from apps/) come from the
# firmware config, not from the board's Buildroot defconfig:
#   APPS            packages to build into the rootfs
#   APPS_AUTOSTART  of those, started at boot
#   APPS_CONFIG     package options: package.OPTION=value
# Buildroot is configured from defconfig.sdk = board defconfig + apps.config.
APPS_TOOL      := $(SDK_DIR)/scripts/apps-config.sh
ROOTFS_APPS    := $(ROOTFS_OUT)/apps.config
ROOTFS_DEFCONF := $(ROOTFS_OUT)/defconfig.sdk
ROOTFS_BOARD_DEFCONFIG := $(if $(findstring /,$(BUILDROOT_DEFCONFIG)),$(BUILDROOT_DEFCONFIG),$(BUILDROOT_SRC)/configs/$(BUILDROOT_DEFCONFIG))

ifneq ($(FW_CONFIG),)
$(call inputs-stamp,$(ROOTFS_OUT),$(BUILDROOT_DEFCONFIG) $(BUILDROOT_EXTERNAL) apps: $(APPS) autostart: $(APPS_AUTOSTART) config: $(APPS_CONFIG))
endif

$(ROOTFS_OUT)/.config: $(ROOTFS_OUT)/.sdk-inputs $(filter /%,$(BUILDROOT_DEFCONFIG))
	@echo ">>> Configuring $(ROOTFS_OUT)"
	$(APPS_TOOL) fragment $(BUILDROOT_EXTERNAL) "$(APPS)" "$(APPS_AUTOSTART)" "$(APPS_CONFIG)" > $(ROOTFS_APPS).new
	{ cat $(ROOTFS_BOARD_DEFCONFIG); echo; \
	  echo "# Applications: APPS, APPS_AUTOSTART, APPS_CONFIG of $(notdir $(FW_CONFIG))"; \
	  cat $(ROOTFS_APPS).new; } > $(ROOTFS_DEFCONF)
	@if [ -f $@ ]; then cp $@ $@.before; else rm -f $@.before; fi
	$(ROOTFS_MAKE) defconfig BR2_DEFCONFIG=$(ROOTFS_DEFCONF)
	$(SDK_DIR)/scripts/kconfig-check.sh $@ $(ROOTFS_APPS).new
	@# Buildroot neither rebuilds a package whose options changed nor removes
	@# what it installed: do both for every application that changed
	@for p in $$($(APPS_TOOL) changed $(BUILDROOT_EXTERNAL) $(ROOTFS_APPS) $(ROOTFS_APPS).new); do \
		echo ">>> $$p: application settings changed, removing it from target/ for a fresh install"; \
		$(APPS_TOOL) purge $(ROOTFS_OUT) $$p && $(ROOTFS_MAKE) $$p-dirclean || exit 1; \
	done
	@# and for every package that left the configuration (an application
	@# option switched off its engine): its files would stay in the image
	@for p in $$($(APPS_TOOL) dropped $(ROOTFS_OUT) $@.before $@); do \
		echo ">>> $$p: no longer in the configuration, removing it from target/"; \
		$(APPS_TOOL) purge $(ROOTFS_OUT) $$p && $(ROOTFS_MAKE) $$p-dirclean || exit 1; \
	done
	@rm -f $@.before
	mv $(ROOTFS_APPS).new $(ROOTFS_APPS)

.PHONY: rootfs rootfs-configure rootfs-menuconfig rootfs-savedefconfig rootfs-sdk rootfs-make rootfs-clean apps-list
rootfs: check-fw $(ROOTFS_OUT)/.config
	$(ROOTFS_MAKE)
	@mkdir -p $(IMAGES_DIR)
	cp $(ROOTFS_OUT)/images/rootfs.tar $(IMAGES_DIR)/

rootfs-configure: check-fw $(ROOTFS_OUT)/.config

rootfs-menuconfig: check-fw $(ROOTFS_OUT)/.config
	$(ROOTFS_MAKE) menuconfig

# Applications are dropped from the saved file: they live in the firmware config
rootfs-savedefconfig: check-fw $(ROOTFS_OUT)/.config
	$(ROOTFS_MAKE) savedefconfig BR2_DEFCONFIG=$(ROOTFS_OUT)/defconfig
	$(APPS_TOOL) strip $(BUILDROOT_EXTERNAL) $(ROOTFS_OUT)/defconfig
	@if [ -n "$(findstring /,$(BUILDROOT_DEFCONFIG))" ]; then cp $(ROOTFS_OUT)/defconfig $(BUILDROOT_DEFCONFIG) && echo "Saved to $(BUILDROOT_DEFCONFIG)"; else \
		echo "Saved to $(ROOTFS_OUT)/defconfig. The firmware config uses the in-tree '$(BUILDROOT_DEFCONFIG)':"; \
		echo "copy it into board/<board>/ and point BUILDROOT_DEFCONFIG there to keep it."; fi

# Application packages that APPS can name
apps-list: check-fw
	@$(APPS_TOOL) list $(BUILDROOT_EXTERNAL)

# Relocatable cross toolchain + sysroot for application development
rootfs-sdk: check-fw $(ROOTFS_OUT)/.config
	$(ROOTFS_MAKE) sdk
	@mkdir -p $(IMAGES_DIR)
	cp $(ROOTFS_OUT)/images/*_sdk-buildroot.tar.gz $(IMAGES_DIR)/

# Run any Buildroot target: make rootfs-make BR=busybox-menuconfig
rootfs-make: check-fw $(ROOTFS_OUT)/.config
	$(ROOTFS_MAKE) $(BR)

rootfs-clean: check-fw
	rm -rf $(ROOTFS_OUT) $(IMAGES_DIR)/rootfs.tar

# ----------------------------------------------------------------------------
# SD card image

IMAGE_FILE := $(IMAGES_DIR)/$(IMAGE_NAME).img
IMAGE_DTB_LAYOUT ?= tree
# Boards with an eMMC: IMAGE_EMMC_DISK_ID makes a second image of the same
# layout for it, images/<name>-emmc.img, with its own disk identifier, so
# that root=PARTUUID and /boot never point at both disks when an SD card
# made by this SDK is in the slot.
IMAGE_EMMC_FILE := $(if $(IMAGE_EMMC_DISK_ID),$(IMAGES_DIR)/$(IMAGE_NAME)-emmc.img)

# $(call mkimage,<image file>,<disk id>,<boot area name>[,<update dir>]):
# <image file> "-" makes only the system update (IMAGE_AB_SLOT_MB boards)
define mkimage
	KERNEL=$(LINUX_INSTALL)/$(LINUX_IMAGE) \
	LINUX_DIR=$(LINUX_INSTALL) \
	DTB_LAYOUT=$(IMAGE_DTB_LAYOUT) \
	RAW="$(call sdkpath-pairs,$(IMAGE_RAW),@)" \
	MBR_CODE=$(if $(IMAGE_MBR_CODE),$(call sdkpath,$(IMAGE_MBR_CODE))) \
	BOOT_FILES="$(call sdkpath-pairs,$(IMAGE_BOOT_FILES),:)" \
	ROOTFS_TAR=$(IMAGES_DIR)/rootfs.tar \
	CMDLINE="$(LINUX_CMDLINE)" \
	BOOT_SIZE_MB=$(IMAGE_BOOT_SIZE_MB) \
	ROOTFS_FREE_MB=$(IMAGE_ROOTFS_FREE_MB) \
	DISK_ID=$(2) \
	DATA_START_MB=$(IMAGE_DATA_START_MB) \
	DATA_SIZE_MB=$(IMAGE_DATA_SIZE_MB) \
	AB_SLOT_MB=$(IMAGE_AB_SLOT_MB) \
	BOOT_SCRIPT=$(if $(IMAGE_BOOT_SCRIPT),$(call sdkpath,$(IMAGE_BOOT_SCRIPT))) \
	MKIMAGE=$(UBOOT_OUT)/tools/mkimage \
	UPDATE_DIR=$(4) \
	BOOT_AREA=$(IMAGES_DIR)/$(3) \
	WORK_DIR=$(OUT)/image-work \
	HOST_TOOLS=$(ROOTFS_OUT)/host/bin \
	$(SDK_DIR)/scripts/mkimage.sh $(1)
endef

# $(call flash-boot-area,<boot area name>,<device>[,<env>]): the bootloader blobs
# and the BOOT partition, plus the MBR boot code if the board has one (its
# 440 bytes only: the partition table stays)
define flash-boot-area
	@test -f $(IMAGES_DIR)/$(1).sector || { echo "Run 'make image' first"; exit 1; }
	$(3) KEEP='$(IMAGE_KEEP_SECTORS)' $(SDK_DIR)/scripts/flash.sh $(IMAGES_DIR)/$(1).bin $(2) $$(cat $(IMAGES_DIR)/$(1).sector) \
		$(if $(IMAGE_MBR_CODE),$(IMAGES_DIR)/$(1).mbr)
endef

.PHONY: image all flash flash-boot flash-emmc flash-emmc-boot update clean info help
image: check-fw
	$(call mkimage,$(IMAGE_FILE),$(IMAGE_DISK_ID),boot-area)
ifneq ($(IMAGE_EMMC_FILE),)
	$(call mkimage,$(IMAGE_EMMC_FILE),$(IMAGE_EMMC_DISK_ID),emmc-boot-area)
endif

all: uboot linux rootfs $(BOOTFW_DEPS)
	$(MAKE) FW=$(FW) image

# A system update for boards with A/B slots (IMAGE_AB_SLOT_MB): the files of
# a slot as the image's, images/updates/<fw>-<build>-<built>-<SDK commit>.upd
# (<build>: the build number, the count of the SDK's commits), for
# /usr/sbin/system-update on the board (bare_app: Settings > System); the
# rootfs is taken as "make rootfs" left it (docs/boards/ogu.md, "Сборка и
# установка обновления")
update: check-fw
	@test -n "$(IMAGE_AB_SLOT_MB)" || { echo "$(FW) has no A/B slots (IMAGE_AB_SLOT_MB)"; exit 1; }
	$(call mkimage,-,$(or $(IMAGE_EMMC_DISK_ID),$(IMAGE_DISK_ID)),update-boot-area,$(IMAGES_DIR)/updates)

# make flash DEV=/dev/sdX
flash: check-fw
	KEEP='$(IMAGE_KEEP_SECTORS)' $(SDK_DIR)/scripts/flash.sh $(IMAGE_FILE) $(DEV) 0

# Rewrite the bootloader and the BOOT partition (kernel, dtbs, extlinux),
# keeping the partition table and the rootfs: make flash-boot DEV=/dev/sdX.
# The card must hold an image of the same firmware config.
flash-boot: check-fw
	$(call flash-boot-area,boot-area,$(DEV))

# The same two for the eMMC, which U-Boot shows to the computer as a USB
# disk (on the ODROID-GO Ultra: VOLUME-UP held at power-on). Without DEV
# the disk is found by its USB id, EMMC_UMS_USB_ID (vendor:product).
EMMC_DEV = $(or $(DEV),$(shell $(SDK_DIR)/scripts/usb-disk.sh $(EMMC_UMS_USB_ID)))
flash-emmc: check-fw
	@test -n "$(IMAGE_EMMC_FILE)" || { echo "$(FW) has no eMMC image (IMAGE_EMMC_DISK_ID)"; exit 1; }
	EJECT=1 KEEP='$(IMAGE_KEEP_SECTORS)' $(SDK_DIR)/scripts/flash.sh $(IMAGE_EMMC_FILE) $(EMMC_DEV) 0

flash-emmc-boot: check-fw
	@test -n "$(IMAGE_EMMC_FILE)" || { echo "$(FW) has no eMMC image (IMAGE_EMMC_DISK_ID)"; exit 1; }
	$(call flash-boot-area,emmc-boot-area,$(EMMC_DEV),EJECT=1)

clean: check-fw
	rm -rf $(OUT)

gitdesc = [$$(git -C $(1) describe --always --dirty 2>/dev/null)]

info: check-fw
	@echo "Firmware:  $(FW) ($(FW_CONFIG))"
	@echo "Output:    $(OUT)"
	@echo "Compiler:  $(CROSS_COMPILE)gcc"
	@$(if $(TFA_PLAT),echo "TF-A:      $(TFA_SRC) $(call gitdesc,$(TFA_SRC)) PLAT=$(TFA_PLAT)",true)
	@echo "U-Boot:    $(UBOOT_SRC) $(call gitdesc,$(UBOOT_SRC)) $(UBOOT_DEFCONFIG) $(notdir $(UBOOT_FRAGMENTS))"
	@$(if $(UBOOT_PATCHES),echo "           + $(words $(UBOOT_PATCH_FILES)) patch(es) from $(UBOOT_PATCHES) -> $(UBOOT_TREE)",true)
	@$(if $(UBOOT_BL31_FILE),echo "BL31:      $(UBOOT_BL31_FILE)",true)
	@$(if $(strip $(AML_FIP_FILES)),echo "FIP:       $(AML_FIP_NAME) -> u-boot-fip.bin",true)
	@$(if $(strip $(BOOTFW_FILES)),echo "Boot FW:   $(BOOTFW_NAME): $(BOOTFW_FILES)",true)
	@echo "Linux:     $(LINUX_SRC) $(call gitdesc,$(LINUX_SRC)) ARCH=$(LINUX_ARCH) $(LINUX_DEFCONFIG) $(notdir $(LINUX_FRAGMENTS))"
	@$(if $(LINUX_PATCHES),echo "           + $(words $(LINUX_PATCH_FILES)) patch(es) from $(LINUX_PATCHES) -> $(LINUX_TREE)",true)
	@echo "Buildroot: $(BUILDROOT_SRC) $(call gitdesc,$(BUILDROOT_SRC)) $(BUILDROOT_DEFCONFIG)"
	@echo "Apps:      $(or $(APPS),none)$(if $(APPS_AUTOSTART), (autostart: $(APPS_AUTOSTART)))$(if $(APPS_CONFIG), options: $(APPS_CONFIG))"
	@echo "Image:     $(IMAGE_FILE)"
	@$(if $(IMAGE_EMMC_FILE),echo "eMMC:      $(IMAGE_EMMC_FILE)",true)

help:
	@echo "Firmware config:"
	@echo "  <name>_defconfig       select configs/<name>_defconfig (or pass FW=<name>)"
	@echo "  info                   show selected config and component versions"
	@echo
	@echo "Components (each is built separately, out-of-tree):"
	@echo "  tfa                    BL31 from src/tf-a (boards with TFA_PLAT)"
	@echo "  uboot                  U-Boot (+ tfa if UBOOT_BL31=tf-a)"
	@echo "  bootfw                 fetch boot firmware blobs (boards with BOOTFW_FILES)"
	@echo "  linux                  kernel image, dtbs, modules"
	@echo "  rootfs                 Buildroot rootfs.tar"
	@echo "  rootfs-sdk             Buildroot cross toolchain + sysroot tarball"
	@echo "  rootfs-make BR=<tgt>   run a Buildroot target (e.g. BR=busybox-menuconfig)"
	@echo "  apps-list              applications for APPS / APPS_AUTOSTART / APPS_CONFIG"
	@echo "  <comp>-configure / -menuconfig / -savedefconfig / -clean"
	@echo
	@echo "Image:"
	@echo "  image                  glue built components into images/<name>.img"
	@echo "  all (default)          all components + image"
	@echo "  flash DEV=/dev/sdX     write the image to an SD card"
	@echo "  flash-boot DEV=...     rewrite bootloader + BOOT partition, keep rootfs"
	@echo "  flash-emmc             write images/<name>-emmc.img to the eMMC shown as a USB disk"
	@echo "  flash-emmc-boot        the same, bootloader + BOOT partition only"
	@echo "  clean                  remove output/<fw>"
