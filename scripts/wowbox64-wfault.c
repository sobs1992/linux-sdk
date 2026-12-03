/*
 * wowbox64-wfault: write faults of 32-bit guest code under wowbox64 (patch 0005).
 *
 * Build:  i686-w64-mingw32-clang -O1 -o wfault.exe scripts/wowbox64-wfault.c
 * Run:    wine wfault.exe SCENARIO   (one scenario per process; the runner,
 *         scripts/test-wowbox64-faults.py, kills a run that takes too long)
 *
 * Box64 write-protects guest pages that hold translated code; a write there
 * faults, box64 lifts its protection and the write is retried. Every other
 * write fault is the guest's own access violation and must reach the guest's
 * handlers (before 0005 it was retried forever: Corsairs hung). Each
 * scenario prints "PASS ..." or "FAIL ..." and exits 0 / 1.
 */
#include <windows.h>
#include <stdio.h>
#include <string.h>

static volatile LONG faults;            /* access violations seen by the VEH */
static volatile ULONG_PTR fault_addr;   /* the last one's data address */
static volatile ULONG_PTR fault_kind;   /* 0 read, 1 write, 8 execute */

/* The guest's handler as games and runtimes write it: note the fault, make
   the page writable, retry */
static LONG CALLBACK veh(EXCEPTION_POINTERS *ep)
{
    EXCEPTION_RECORD *rec = ep->ExceptionRecord;
    DWORD old;

    if (rec->ExceptionCode != EXCEPTION_ACCESS_VIOLATION) return EXCEPTION_CONTINUE_SEARCH;
    InterlockedIncrement(&faults);
    fault_kind = rec->ExceptionInformation[0];
    fault_addr = rec->ExceptionInformation[1];
    VirtualProtect((void *)(fault_addr & ~0xfffUL), 0x1000, PAGE_EXECUTE_READWRITE, &old);
    return EXCEPTION_CONTINUE_EXECUTION;
}

static int result(int ok, const char *name, const char *fmt, ...)
{
    va_list ap;
    printf("%s %s: ", ok ? "PASS" : "FAIL", name);
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    printf("\n");
    fflush(stdout);
    return ok ? 0 : 1;
}

/* A write to memory the guest made read-only: one fault, at that address,
   then the write lands */
static int ro_write(void)
{
    DWORD old;
    volatile LONG *p = VirtualAlloc(NULL, 0x2000, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    p[0] = 1;
    VirtualProtect((void *)p, 0x1000, PAGE_READONLY, &old);
    AddVectoredExceptionHandler(1, veh);
    p[1] = 0x1234;
    return result(faults == 1 && fault_kind == 1 && fault_addr == (ULONG_PTR)&p[1] && p[1] == 0x1234,
                  "ro_write", "faults %ld kind %lu addr %#lx (want %p) value %#lx",
                  faults, (unsigned long)fault_kind, (unsigned long)fault_addr, (void *)&p[1], p[1]);
}

/* A write into the program's own translated code (PAGE_EXECUTE_READ, a
   mapped image). wowbox64 does not track the guest's protection (memprot
   is empty there): a page with translated code counts as read-write-
   execute, and lifting box64's protection makes it PAGE_EXECUTE_READWRITE,
   so the write goes through without a fault, unlike Windows. The same for
   any page with translated code the guest made read-only; 0005 leaves that
   as it is. What must hold: no hang, and a fault, if any,
   reaches the guest once at that address */
static int text_write(void)
{
    volatile BYTE *code = (volatile BYTE *)(void *)text_write;
    BYTE b = code[0];
    AddVectoredExceptionHandler(1, veh);
    code[0] = b;   /* same byte: the program keeps working */
    return result(faults == 0 || (faults == 1 && fault_kind == 1 && fault_addr == (ULONG_PTR)code),
                  "text_write", "faults %ld kind %lu addr %#lx (want none, or %p)",
                  faults, (unsigned long)fault_kind, (unsigned long)fault_addr, (void *)code);
}

/* rep movsd from a writable page into a read-only one (Corsairs' clip
   copy): the fault reaches the guest once, at the page boundary, after the
   dwords before it. KNOWN, not 0005's: the copy resumed after the handler
   is one source dword ahead (box64's JIT loop has advanced ESI, a
   post-indexed load, before the store that faulted, and the guest's
   context takes ESI from there); printed, not checked */
static int rep_movsd(void)
{
    DWORD old;
    BYTE *buf = VirtualAlloc(NULL, 0x3000, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    DWORD *src = (DWORD *)(buf + 0x2000), *dst = (DWORD *)(buf + 0x1000 - 64);
    int i, bad = 0;
    for (i = 0; i < 256; i++) src[i] = 0xa0000000 + i;
    VirtualProtect(buf + 0x1000, 0x1000, PAGE_READONLY, &old);
    AddVectoredExceptionHandler(1, veh);
    __asm__ volatile ("cld; rep movsl" : "+S"(src), "+D"(dst) : "c"(256) : "memory");
    dst = (DWORD *)(buf + 0x1000 - 64);
    for (i = 0; i < 256; i++) if (dst[i] != 0xa0000000 + i) bad++;
    {
        /* after the fault: dwords one source dword ahead (the KNOWN above) */
        int before = 0, ahead = 0;
        for (i = 0; i < 16; i++) if (dst[i] != 0xa0000000 + i) before++;
        for (i = 16; i < 255; i++) if (dst[i] == 0xa0000000 + i + 1) ahead++;
        printf("rep_movsd: resumed copy: wrong dwords %d, of them one source dword ahead %d (KNOWN)\n",
               bad - before, ahead);
        return result(faults == 1 && fault_addr == (ULONG_PTR)(buf + 0x1000) && !before,
                      "rep_movsd", "faults %ld addr %#lx (want %p) wrong before the fault %d",
                      faults, (unsigned long)fault_addr, (void *)(buf + 0x1000), before);
    }
}

/* Self-modifying code: box64's own protection; no fault may reach the guest */
typedef int (*fn_t)(void);
static void put_ret(BYTE *p, int v)   /* mov eax, v; ret */
{
    p[0] = 0xb8;
    memcpy(p + 1, &v, 4);
    p[5] = 0xc3;
}

static int smc(void)
{
    BYTE *code = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    int i, bad = 0;
    AddVectoredExceptionHandler(1, veh);
    for (i = 0; i < 2000; i++) {
        put_ret(code, i);
        FlushInstructionCache(GetCurrentProcess(), code, 6);
        if (((fn_t)code)() != i) bad++;
    }
    return result(faults == 0 && bad == 0, "smc", "faults %ld wrong results %d", faults, bad);
}

/* Data next to running code on one writable page: written all the time */
static int mixed_page(void)
{
    BYTE *page = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    volatile LONG *data = (volatile LONG *)(page + 0x800);
    int i, bad = 0;
    put_ret(page, 7);
    AddVectoredExceptionHandler(1, veh);
    for (i = 0; i < 200000; i++) {
        *data = i;
        if (((fn_t)page)() != 7 || *data != i) bad++;
    }
    return result(faults == 0 && bad == 0, "mixed_page", "faults %ld wrong %d", faults, bad);
}

/* Threads: one runs code on a page, one writes data on it, one rewrites
   the code, so box64 protects and lifts the page over and over (a
   regression guard: it does not show that a race window was hit). No write may be
   lost and no fault may reach the guest */
static BYTE *race_page;
static volatile LONG race_stop;

static DWORD WINAPI race_runner(void *arg)
{
    while (!race_stop) ((fn_t)race_page)();
    return 0;
}

static DWORD WINAPI race_writer(void *arg)
{
    volatile LONG *data = (volatile LONG *)(race_page + 0x800);
    LONG i, bad = 0;
    for (i = 0; i < 2000000; i++) {
        *data = i;
        if (*data != i) bad++;
    }
    return bad;
}

static DWORD WINAPI race_coder(void *arg)
{
    int i;
    for (i = 0; !race_stop; i++) {
        put_ret(race_page + 0x100, i);
        FlushInstructionCache(GetCurrentProcess(), race_page + 0x100, 6);
        ((fn_t)(race_page + 0x100))();
    }
    return 0;
}

static int race(void)
{
    HANDLE t[3];
    DWORD bad = 0;
    race_page = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE);
    put_ret(race_page, 1);
    put_ret(race_page + 0x100, 0);
    AddVectoredExceptionHandler(1, veh);
    t[0] = CreateThread(NULL, 0, race_runner, NULL, 0, NULL);
    t[1] = CreateThread(NULL, 0, race_coder, NULL, 0, NULL);
    t[2] = CreateThread(NULL, 0, race_writer, NULL, 0, NULL);
    WaitForSingleObject(t[2], INFINITE);
    GetExitCodeThread(t[2], &bad);
    race_stop = 1;
    WaitForMultipleObjects(2, t, TRUE, INFINITE);
    return result(faults == 0 && bad == 0, "race", "faults %ld lost writes %lu", faults, bad);
}

/* No handler: the process must end with the access violation, not hang */
static LONG WINAPI last_filter(EXCEPTION_POINTERS *ep)
{
    result(ep->ExceptionRecord->ExceptionCode == EXCEPTION_ACCESS_VIOLATION, "unhandled",
           "code %#lx", ep->ExceptionRecord->ExceptionCode);
    ExitProcess(ep->ExceptionRecord->ExceptionCode == EXCEPTION_ACCESS_VIOLATION ? 0 : 1);
    return EXCEPTION_EXECUTE_HANDLER;
}

static int unhandled(void)
{
    DWORD old;
    volatile LONG *p = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    VirtualProtect((void *)p, 0x1000, PAGE_READONLY, &old);
    SetUnhandledExceptionFilter(last_filter);
    p[0] = 1;
    return result(0, "unhandled", "the write went through");
}

/* No filter and no SetErrorMode, as a game: Wine's own unhandled
   exception filter must end the process (Wine 0039: no winedbg, which
   never attaches under wowbox64), not wait for a debugger */
static int no_handler(void)
{
    DWORD old;
    volatile LONG *p = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    VirtualProtect((void *)p, 0x1000, PAGE_READONLY, &old);
    printf("no_handler: writing\n");
    fflush(stdout);
    p[0] = 1;
    return result(0, "no_handler", "the write went through");
}

/* A call through a broken pointer to x86 address 0x200 (Корсары while
   saving). On Windows the guest's handler gets the access violation; under
   wowbox64 Box64's translator faults reading the code there, in its own
   code, and the guest's handlers are not reached (KNOWN). What must hold:
   the process ends (Wine 0038), it does not hang. Its handler, if it runs,
   says so and ends the process with 0x77 */
static LONG CALLBACK bad_jump_veh(EXCEPTION_POINTERS *ep)
{
    printf("bad_jump: the guest's handler got %#lx at %p\n", ep->ExceptionRecord->ExceptionCode,
           ep->ExceptionRecord->ExceptionAddress);
    fflush(stdout);
    ExitProcess(0x77);
    return EXCEPTION_CONTINUE_SEARCH;
}

static int bad_jump(void)
{
    void (*volatile target)(void) = (void (*)(void))0x200;
    AddVectoredExceptionHandler(1, bad_jump_veh);
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    printf("bad_jump: calling 0x200\n");
    fflush(stdout);
    target();
    return result(0, "bad_jump", "the call returned");
}

int main(int argc, char **argv)
{
    static const struct { const char *name; int (*fn)(void); } tests[] = {
        { "ro_write", ro_write }, { "text_write", text_write }, { "rep_movsd", rep_movsd },
        { "smc", smc }, { "mixed_page", mixed_page }, { "race", race }, { "unhandled", unhandled },
        { "no_handler", no_handler },
        { "bad_jump", bad_jump },
    };
    int i;
    if (argc > 1)
        for (i = 0; i < sizeof(tests) / sizeof(tests[0]); i++)
            if (!strcmp(argv[1], tests[i].name)) return tests[i].fn();
    printf("wfault SCENARIO:");
    for (i = 0; i < sizeof(tests) / sizeof(tests[0]); i++) printf(" %s", tests[i].name);
    printf("\n");
    return 2;
}
