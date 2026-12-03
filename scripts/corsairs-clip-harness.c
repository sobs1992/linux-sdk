/*
 * The clip of a polygon by a plane of Корсары' GEOMETRY.dll (function
 * 0x100016f0), run on the PC: built by scripts/test-corsairs-clip.py as a
 * static i386 Linux program without a C library (gcc -m32 -nostdlib), so
 * that no 32-bit libc is needed.
 *
 * stdin: the DLL's image from 0x10000000 to its .reloc (0x99000 bytes:
 * .text, .rdata, .data and the zeroed rest, each at its address: no
 * relocation needed), then u32 x87 control word, u32 vertex count,
 * float plane[4], float vertices[3 * count].
 * stdout: i32 the function's result, then the 16 first vertices of its
 * buffer (0x10090dd0, 3 floats each).
 * The .reloc page (0x10099000) is not mapped: the runaway of the
 * unchanged function writes there and dies of SIGSEGV, as the game under
 * Wine faults on it; a loop that does not end is killed by SIGALRM.
 */
#define IMAGE_BASE	0x10000000u
#define IMAGE_SIZE	0x99000u
#define CLIP		0x100016f0u
#define VERTS		0x10090dd0u
#define MAX_IN		64

typedef unsigned int u32;

static long sys3(long n, long a, long b, long c)
{
	long r;

	__asm__ volatile("int $0x80" : "=a"(r) : "a"(n), "b"(a), "c"(b), "d"(c) : "memory");
	return r;
}

static long sys6(long n, long a, long b, long c, long d, long e, long f)
{
	long r;

	/* ebp is the frame pointer: saved by hand */
	__asm__ volatile("push %%ebp\n\tmov %7, %%ebp\n\tint $0x80\n\tpop %%ebp"
			 : "=a"(r) : "a"(n), "b"(a), "c"(b), "d"(c), "S"(d), "D"(e), "m"(f) : "memory");
	return r;
}

static void die(int code)
{
	sys3(1, code, 0, 0);
	for (;;)
		;
}

static void read_all(void *p, u32 n)
{
	char *c = p;

	while (n) {
		long r = sys3(3, 0, (long)c, n);

		if (r <= 0)
			die(2);
		c += r;
		n -= r;
	}
}

static void write_all(const void *p, u32 n)
{
	const char *c = p;

	while (n) {
		long r = sys3(4, 1, (long)c, n);

		if (r <= 0)
			die(3);
		c += r;
		n -= r;
	}
}

static float in[4 + 3 * MAX_IN];

void __attribute__((used)) harness_main(void)
{
	u32 hdr[2];
	unsigned short cw;
	int result, (*clip)(float *, int) = (int (*)(float *, int))CLIP;
	char *verts = (char *)VERTS;
	u32 i;

	/* mmap2(IMAGE_BASE, IMAGE_SIZE, RWX, MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED) */
	if (sys6(192, IMAGE_BASE, IMAGE_SIZE, 7, 0x32, -1, 0) != (long)IMAGE_BASE)
		die(4);
	read_all((void *)IMAGE_BASE, IMAGE_SIZE);
	read_all(hdr, sizeof(hdr));
	if (hdr[1] > MAX_IN)
		die(5);
	read_all(in, (4 + 3 * hdr[1]) * sizeof(float));
	for (i = 0; i < 3 * hdr[1] * sizeof(float); i++)
		verts[i] = ((char *)(in + 4))[i];
	sys3(27, 20, 0, 0);	/* alarm(20) */
	cw = (unsigned short)hdr[0];
	__asm__ volatile("fldcw %0" : : "m"(cw));
	result = clip(in, (int)hdr[1]);
	write_all(&result, sizeof(result));
	write_all(verts, 16 * 3 * sizeof(float));
	die(0);
}

/* the stack aligned and the call made from assembly: no libc start code */
__asm__(".globl _start\n_start:\n\tand $-16, %esp\n\tcall harness_main\n\thlt\n");
