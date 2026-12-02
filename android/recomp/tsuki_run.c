/* tsuki_run.c - Runs one tool of the recompilation kit and measures it (libtsuki_run.so in the APK).
 *
 * Android only lets an app execute files of its own native library folder (the APK's lib/arm64-v8a, extracted at
 * install), so every tool of the kit (clang, lld, python, the shader harness) is installed there with a lib*.so name.
 * This small program sits between the launcher and those tools:
 *   - it can give the tool another argv[0] (--argv0): lld picks its flavor from argv[0] ("ld.lld"), and a tool installed
 *     as lib<something>.so would otherwise see that name;
 *   - it reports what the launcher cannot see from Java: how the tool ended (exit code or signal), wall and CPU time
 *     and the peak memory (wait4 + rusage), and why it could not start at all (errno of execv: "Permission denied" is
 *     the sign of a file Android does not let the app execute);
 *   - it stops the tool (and only the tool) after --timeout seconds.
 *
 *   libtsuki_run.so [--argv0 NAME] [--stats FILE] [--timeout SECONDS] [--cwd DIR] -- PROGRAM [ARGS...]
 *   libtsuki_run.so --version
 *
 * The tool inherits stdin, stdout, stderr and the environment. The stats line (one line, key=value, to FILE or to
 * stderr) is:
 *   tsuki_run: status=exited code=0 wall_ms=812 user_ms=640 sys_ms=95 maxrss_kb=48212
 *   tsuki_run: status=signal signal=9 timeout=1 ...      (stopped after --timeout)
 *   tsuki_run: status=exec_failed errno=13 error="Permission denied" program=...
 *   tsuki_run: status=chdir_failed errno=2 error="No such file or directory" dir=...
 * Exit code: the tool's; 128 + signal if it was killed; 125 if it could not be started; 126 for bad arguments.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define TSUKI_RUN_VERSION "1"

static long long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static long long tv_ms(struct timeval v) { return (long long)v.tv_sec * 1000 + v.tv_usec / 1000; }

static void usage(void) {
    fprintf(stderr, "usage: tsuki_run [--argv0 NAME] [--stats FILE] [--timeout SECONDS] [--cwd DIR] -- PROGRAM [ARGS...]\n");
}

/* The stats line goes to the file if one was given (appended, so one file can collect several runs) and always to
 * stderr when there is no file. */
static void report(const char *stats, const char *line) {
    if (stats) {
        int fd = open(stats, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (fd >= 0) {
            ssize_t ignored = write(fd, line, strlen(line));
            (void)ignored;
            close(fd);
            return;
        }
    }
    fputs(line, stderr);
}

static volatile sig_atomic_t g_alarm;
static void on_alarm(int sig) { (void)sig; g_alarm = 1; }

int main(int argc, char **argv) {
    const char *argv0 = NULL, *stats = NULL, *cwd = NULL;
    long timeout = 0;
    int i = 1;
    if (argc == 2 && strcmp(argv[1], "--version") == 0) {
        printf("tsuki_run %s\n", TSUKI_RUN_VERSION);
        return 0;
    }
    for (; i < argc; i++) {
        if (strcmp(argv[i], "--") == 0) { i++; break; }
        if (i + 1 >= argc) { usage(); return 126; }
        if (strcmp(argv[i], "--argv0") == 0) argv0 = argv[++i];
        else if (strcmp(argv[i], "--stats") == 0) stats = argv[++i];
        else if (strcmp(argv[i], "--cwd") == 0) cwd = argv[++i];
        else if (strcmp(argv[i], "--timeout") == 0) {
            char *end = NULL;
            timeout = strtol(argv[++i], &end, 10);
            if (!end || *end || timeout < 0) { usage(); return 126; }
        } else { usage(); return 126; }
    }
    if (i >= argc) { usage(); return 126; }
    const char *program = argv[i];
    char **child_argv = &argv[i];
    if (argv0) child_argv[0] = (char *)argv0;

    /* A pipe closed on exec: the child writes errno to it only if execv fails, so the parent can tell "could not
     * start" from "started and failed". */
    int fds[2];
    if (pipe2(fds, O_CLOEXEC) != 0) { perror("tsuki_run: pipe2"); return 125; }

    long long t0 = now_ms();
    pid_t pid = fork();
    if (pid < 0) { perror("tsuki_run: fork"); return 125; }
    if (pid == 0) {
        close(fds[0]);
        setpgid(0, 0);  /* its own process group: the timeout stops the tool and whatever it started */
        if (cwd && chdir(cwd) != 0) {
            int e[2] = {1, errno};  /* {what failed: 1 chdir / 2 execv, errno} */
            ssize_t ignored = write(fds[1], e, sizeof e);
            (void)ignored;
            _exit(125);
        }
        execv(program, child_argv);
        int e[2] = {2, errno};
        ssize_t ignored = write(fds[1], e, sizeof e);
        (void)ignored;
        _exit(125);
    }
    close(fds[1]);
    setpgid(pid, pid);  /* also here: whichever runs first */

    int failed[2] = {0, 0};
    ssize_t got;
    do { got = read(fds[0], failed, sizeof failed); } while (got < 0 && errno == EINTR);
    close(fds[0]);

    if (timeout > 0) {
        struct sigaction sa;
        memset(&sa, 0, sizeof sa);
        sa.sa_handler = on_alarm;  /* no SA_RESTART: wait4 returns EINTR when the alarm comes */
        sigaction(SIGALRM, &sa, NULL);
        alarm((unsigned)timeout);
    }

    int status = 0, timed_out = 0;
    struct rusage ru;
    memset(&ru, 0, sizeof ru);
    for (;;) {
        if (g_alarm && !timed_out) {  /* the alarm may come before wait4 is entered */
            timed_out = 1;
            kill(-pid, SIGKILL);
            kill(pid, SIGKILL);
        }
        pid_t w = wait4(pid, &status, 0, &ru);
        if (w == pid) break;
        if (w < 0 && errno == EINTR) continue;
        perror("tsuki_run: wait4");
        return 125;
    }
    alarm(0);
    long long wall = now_ms() - t0;

    char line[1024];
    int code;
    if (got == (ssize_t)sizeof failed) {
        snprintf(line, sizeof line, "tsuki_run: status=%s errno=%d error=\"%s\" %s=%s wall_ms=%lld\n",
                 failed[0] == 1 ? "chdir_failed" : "exec_failed", failed[1], strerror(failed[1]),
                 failed[0] == 1 ? "dir" : "program", failed[0] == 1 ? cwd : program, wall);
        code = 125;
    } else if (WIFSIGNALED(status)) {
        snprintf(line, sizeof line,
                 "tsuki_run: status=signal signal=%d timeout=%d wall_ms=%lld user_ms=%lld sys_ms=%lld maxrss_kb=%ld\n",
                 WTERMSIG(status), timed_out, wall, tv_ms(ru.ru_utime), tv_ms(ru.ru_stime), ru.ru_maxrss);
        code = 128 + WTERMSIG(status);
    } else {
        code = WEXITSTATUS(status);
        snprintf(line, sizeof line,
                 "tsuki_run: status=exited code=%d wall_ms=%lld user_ms=%lld sys_ms=%lld maxrss_kb=%ld\n",
                 code, wall, tv_ms(ru.ru_utime), tv_ms(ru.ru_stime), ru.ru_maxrss);
    }
    report(stats, line);
    return code;
}
