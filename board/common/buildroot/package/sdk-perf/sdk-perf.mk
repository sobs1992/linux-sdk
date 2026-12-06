################################################################################
#
# sdk-perf
#
################################################################################

# Built from the SDK's kernel tree, out of it (O=): the package's own
# directory is only its "source"
SDK_PERF_VERSION = sdk-kernel
SDK_PERF_SITE = $(SDK_PERF_PKGDIR)
SDK_PERF_SITE_METHOD = local
SDK_PERF_LICENSE = GPL-2.0
SDK_PERF_KSRC = $(BR2_EXTERNAL_SDK_PATH)/../../../src/linux

SDK_PERF_DEPENDENCIES = host-flex host-bison elfutils zlib
ifeq ($(BR2_PACKAGE_XZ),y)
SDK_PERF_DEPENDENCIES += xz
endif
ifeq ($(BR2_PACKAGE_ZSTD),y)
SDK_PERF_DEPENDENCIES += zstd
endif

SDK_PERF_MAKE_FLAGS = \
	ARCH=arm64 \
	CROSS_COMPILE="$(TARGET_CROSS)" \
	EXTRA_CFLAGS="$(TARGET_CFLAGS)" \
	O=$(@D)/build \
	JOBS=$(PARALLEL_JOBS) \
	PKG_CONFIG_LIBDIR="$(STAGING_DIR)/usr/lib/pkgconfig" \
	prefix=/usr \
	WERROR=0 \
	NO_GTK2=1 NO_LIBPERL=1 NO_LIBPYTHON=1 NO_LIBBIONIC=1 NO_SHELLCHECK=1 \
	NO_NEWT=1 NO_SLANG=1 NO_LIBAUDIT=1 NO_LIBUNWIND=1 NO_LIBNUMA=1 \
	NO_DEMANGLE=1 NO_LIBCRYPTO=1 NO_LIBTRACEEVENT=1 NO_JEVENTS=1 \
	NO_LIBBPF=1 BUILD_BPF_SKEL=0 NO_LIBCAP=1 NO_JVMTI=1 \
	NO_LIBBABELTRACE=1 NO_SDT=1 NO_LIBDEBUGINFOD=1 NO_CAPSTONE=1 \
	NO_LIBLLVM=1 NO_LIBPFM4=1

define SDK_PERF_BUILD_CMDS
	mkdir -p $(@D)/build
	$(TARGET_MAKE_ENV) $(MAKE) -C $(SDK_PERF_KSRC)/tools/perf $(SDK_PERF_MAKE_FLAGS)
endef

define SDK_PERF_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/build/perf $(TARGET_DIR)/usr/bin/perf
endef

$(eval $(generic-package))
