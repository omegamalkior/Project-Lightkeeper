// drloader: runs the x86_64 Android build of the game on Windows.
// Shared definitions for the loader and the bionic/Android shim layer.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <emmintrin.h>

// Calling convention of the Android .so files (System V AMD64). Every function the game calls
// into, and every game function pointer we call, must use it.
#define SYSV __attribute__((sysv_abi))

// ---- Logging (Microsoft ABI, used only by our own code) ----
enum { LOG_ERR = 0, LOG_WARN, LOG_INFO, LOG_DEBUG, LOG_TRACE };
extern int g_log_level;
void log_init(const char *path);
void log_msg(int level, const char *tag, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
void log_raw(const char *s, size_t n);
#define LOGE(...) log_msg(LOG_ERR, "loader", __VA_ARGS__)
#define LOGW(...) log_msg(LOG_WARN, "loader", __VA_ARGS__)
#define LOGI(...) log_msg(LOG_INFO, "loader", __VA_ARGS__)
#define LOGD(...) do { if (g_log_level >= LOG_DEBUG) log_msg(LOG_DEBUG, "loader", __VA_ARGS__); } while (0)
#define LOGT(...) do { if (g_log_level >= LOG_TRACE) log_msg(LOG_TRACE, "loader", __VA_ARGS__); } while (0)

// ---- Global options ----
typedef struct {
    char lib_dir[1024];     // folder with the x86_64 .so files
    char data_root[1024];   // runtime root (internal/external data, rootfs): writable upper layer
    char dump_root[1024];   // preserved copy (dump\internal, dump\data): read-only lower layer
    char apk_path[1024];    // the game's base.apk (assets)
    bool strict;            // abort on the first call to an unimplemented import
    bool trace_fs;          // log every path the game touches
    bool silent_audio;      // skip waveOutOpen and pace OpenSL callbacks silently
} options_t;
extern options_t g_opt;

// ---- Linux errno values (the game expects these, not MSVC's) ----
enum {
    L_EPERM = 1, L_ENOENT = 2, L_EINTR = 4, L_EIO = 5, L_EBADF = 9, L_EAGAIN = 11, L_ENOMEM = 12,
    L_EACCES = 13, L_EFAULT = 14, L_EBUSY = 16, L_EEXIST = 17, L_ENOTDIR = 20, L_EISDIR = 21,
    L_EINVAL = 22, L_EMFILE = 24, L_ENOSPC = 28, L_ESPIPE = 29, L_ERANGE = 34, L_ENOSYS = 38,
    L_ENOTEMPTY = 39, L_ENOTSUP = 95, L_ETIMEDOUT = 110,
};
int *shim_errno_ptr(void);
#define SET_ERRNO(e) (*shim_errno_ptr() = (e))
int errno_from_win32(unsigned long winerr);

// ---- Shim registry ----
typedef struct { const char *name; void *addr; } shim_entry;
#define SHIM(n) { #n, (void *)sh_##n }
#define SHIM_AS(n, fn) { #n, (void *)(fn) }
void *shim_lookup(const char *name);

// ---- Allocator shared by all shims (the game frees what we allocate) ----
void *shim_malloc(size_t n);
void *shim_calloc(size_t a, size_t b);
void *shim_realloc(void *p, size_t n);
void shim_free(void *p);
char *shim_strdup(const char *s);

// ---- Numbers from text with bionic's rules and errno (shim_stdlib.c) ----
uint64_t shim_parse_int(const char *s, char **end, int base, bool is_signed);
double shim_parse_double(const char *s, char **end);
float shim_parse_float(const char *s, char **end);

// ---- long double ----
// IEEE binary128 on Android x86_64, passed and returned in an SSE register like __m128i. The shims work with double.
__m128i shim_double_to_ld(double v);
double shim_ld_to_double(__m128i v);

// ---- SysV va_list (as passed by the game to vsnprintf & co.) ----
typedef struct {
    uint32_t gp_offset;
    uint32_t fp_offset;
    uint8_t *overflow_arg_area;
    uint8_t *reg_save_area;
} sysv_va;
uint64_t sysv_va_gp(sysv_va *va);
double sysv_va_fp(sysv_va *va);
double sysv_va_ld(sysv_va *va);  // long double converted to double

// printf engine. out() receives chunks; returns total length that would have been produced.
typedef void (*fmt_sink)(void *ctx, const char *s, size_t n);
int fmt_format(fmt_sink out, void *ctx, const char *fmt, sysv_va *va);
int fmt_vsnprintf(char *buf, size_t size, const char *fmt, sysv_va *va);

// ---- Paths (Android → Windows) ----
// Translates an Android path to a UTF-16 Windows path. Returns false if the path is not mappable.
bool vfs_translate(const char *android_path, wchar_t *out, size_t out_chars);  // for reading
bool vfs_translate_write(const char *android_path, wchar_t *out, size_t out_chars, bool copy_up);
bool vfs_upper_path(const char *android_path, wchar_t *out, size_t out_chars);
bool vfs_lower_dir(const char *android_path, wchar_t *out, size_t out_chars);
const char *vfs_cwd(void);
int vfs_chdir(const char *path);
void vfs_init(void);
// Synthetic files (/proc/cpuinfo…). Returns malloc'd content or NULL.
char *vfs_synthetic(const char *android_path, size_t *len);

// UTF-8 <-> UTF-16 helpers
int utf8_to_w(const char *s, wchar_t *out, int out_chars);
int w_to_utf8(const wchar_t *s, char *out, int out_bytes);
// One character, UTF-8 <-> UTF-32, with the results of mbrtowc and wcrtomb (shim_ctype_wchar.c)
size_t utf8_decode(uint32_t *out, const char *s, size_t n);
size_t utf8_encode(char *s, uint32_t c);

// ---- Loaded ELF libraries (used by dl*, crash handler) ----
struct elf_lib;
struct elf_lib *elf_find_by_addr(uintptr_t addr);
struct elf_lib *elf_find_by_name(const char *name);
int elf_count(void);
struct elf_lib *elf_get(int i);
const char *elf_name(struct elf_lib *l);
uintptr_t elf_base(struct elf_lib *l);
void *elf_sym(struct elf_lib *l, const char *name);
const char *elf_nearest_symbol(struct elf_lib *l, uintptr_t addr, uintptr_t *sym_addr);

// ---- Crash handling ----
void crash_install(void);
void crash_backtrace_here(const char *why);
__attribute__((noreturn)) void shim_abort(const char *why);
