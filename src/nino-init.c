/* L55M5-5ARU, Linux/ARM EABI. No libc, USB access or background processes.
 * The Android 11 dynamic linker may need /dev/urandom before Android init
 * mounts its own /dev on the original PI.5925 kernel. Keep PID 1 on exec.
 */
#if !defined(__arm__) || !defined(__ARM_EABI__)
#error This bootstrap requires Linux ARM EABI
#endif
typedef unsigned long word;
enum { READ=3, OPEN=5, CLOSE=6, EXECVE=11, MKNOD=14, MOUNT=21, MKDIR=39,
       NANOSLEEP=162, GETPID=20, GETUID=199, EXIT=1 };
static long call(long nr, long a, long b, long c, long d, long e) {
    register long r0 __asm__("r0")=a, r1 __asm__("r1")=b, r2 __asm__("r2")=c;
    register long r3 __asm__("r3")=d, r4 __asm__("r4")=e, r7 __asm__("r7")=nr;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3),
                     "r"(r4), "r"(r7) : "memory", "cc");
    return r0;
}
__asm__(".text\n.arm\n.global _start\n.type _start,%function\n_start:\n"
        "mov r0, sp\nbic sp, sp, #7\nbl nino_main\n1: b 1b\n");
static long open_random(void) {
    return call(OPEN,(long)"/dev/urandom",0,0,0,0);
}
static long mount_dev(const char *type) {
    return call(MOUNT,(long)type,(long)"/dev",(long)type,2,(long)"mode=0755");
}
static void node(const char *path, long minor, long mode) {
    call(MKNOD,(long)path,0020000|mode,256|minor,0,0);
}
static void wait_briefly(void) {
    long t[2]={0,250000000};
    call(NANOSLEEP,(long)t,0,0,0,0);
}
__attribute__((noreturn,used)) void nino_main(word *stack) {
    if (call(GETPID,0,0,0,0,0)!=1 || call(GETUID,0,0,0,0,0)!=0) {
        call(EXIT,1,0,0,0,0);
        __builtin_unreachable();
    }
    char **env=(char **)(stack+stack[0]+2);
    long fd=open_random();
    if (fd>=0) call(CLOSE,fd,0,0,0,0);
    else if (mount_dev("devtmpfs")<0) mount_dev("tmpfs");
    call(MKDIR,(long)"/dev/block",0755,0,0,0);
    node("/dev/null",3,0666);
    node("/dev/random",8,0666);
    node("/dev/urandom",9,0666);
    node("/dev/kmsg",11,0600);
    for (;;) {
        volatile unsigned char buf[16];
        fd=open_random();
        long n=fd<0 ? fd : call(READ,fd,(long)buf,16,0,0);
        if (fd>=0) call(CLOSE,fd,0,0,0,0);
        for (int i=0;i<16;++i) buf[i]=0;
        if (n==16) break;
        wait_briefly();
    }
    char *argv[]={"/system/bin/init",0};
    for (;;) {
        call(EXECVE,(long)argv[0],(long)argv,(long)env,0,0);
        wait_briefly();
    }
}
