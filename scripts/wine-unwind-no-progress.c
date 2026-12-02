/*
 * wine-unwind-no-progress: an exception whose stack cannot be unwound must
 * end the program, not hang it (Wine patch 0038).
 *
 * Code without unwind information is unwound as a leaf function: pc = link
 * register, sp unchanged. The child sets its link register to its own last
 * instruction and faults: every further unwind gives the same frame, and
 * Wine's arm64 dispatcher looped on it forever before 0038. Prints
 * "PASS unwind_no_progress" and exits 0 when the child ends within 20 s
 * after faulting, "FAIL ..." and 1 otherwise. After Hadron's test
 * (github.com/Broyojo/hadron, pull 203).
 *
 * Build: aarch64-w64-mingw32-clang -O2 -o unwind.exe scripts/wine-unwind-no-progress.c
 * Run:   wine unwind.exe   (scripts/test-wowbox64-faults.py runs it)
 */
#include <windows.h>
#include <stdio.h>
#include <string.h>

static int child(void)
{
    static const DWORD code[] =
    {
        0x1000007e, /* adr x30, #12   link register = the ret below */
        0xd2800000, /* mov x0, #0 */
        0xf9400000, /* ldr x0, [x0]   access violation */
        0xd65f03c0, /* ret */
    };
    void *mem = VirtualAlloc(NULL, 0x1000, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);

    if (!mem) { printf("child: no executable memory (%lu)\n", GetLastError()); return 2; }
    memcpy(mem, code, sizeof(code));
    FlushInstructionCache(GetCurrentProcess(), mem, sizeof(code));
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    printf("child: faulting at %p with lr %p\n", (char *)mem + 8, (char *)mem + 12);
    fflush(stdout);
    ((void (*)(void))mem)();
    printf("child: returned\n");
    return 3;
}

int main(int argc, char **argv)
{
    STARTUPINFOA si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    char cmdline[MAX_PATH + 16];
    DWORD code = 0;

    if (argc > 1 && !strcmp(argv[1], "child")) return child();

    snprintf(cmdline, sizeof(cmdline), "\"%s\" child", argv[0]);
    if (!CreateProcessA(NULL, cmdline, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi))
    {
        printf("FAIL unwind_no_progress: CreateProcess %lu\n", GetLastError());
        return 1;
    }
    if (WaitForSingleObject(pi.hProcess, 20000) == WAIT_TIMEOUT)
    {
        printf("FAIL unwind_no_progress: the child still runs after 20 s, the dispatcher loops on the frame\n");
        TerminateProcess(pi.hProcess, 1);
        return 1;
    }
    if (!GetExitCodeProcess(pi.hProcess, &code))
    {
        printf("FAIL unwind_no_progress: GetExitCodeProcess %lu\n", GetLastError());
        return 1;
    }
    /* the access violation, unhandled; anything else (2: no executable
       memory, 3: the code returned) and the unwinder never ran */
    if (code != EXCEPTION_ACCESS_VIOLATION)
    {
        printf("FAIL unwind_no_progress: the child did not end with the access violation (exit %#lx)\n", code);
        return 1;
    }
    printf("PASS unwind_no_progress: the child ended with %#lx\n", code);
    return 0;
}
