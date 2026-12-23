// Standalone Windows regression test for video_player.c stability, bounds, COM balance, and convert() parity. -G
// Build from repository root:
// clang -std=c17 -D_CRT_SECURE_NO_WARNINGS loader/tests/video_player_stability_test.c -luser32 -lgdi32 -lwinmm -lsynchronization -o build/video_player_stability_test.exe
#define COBJMACROS
#include <windows.h>
#include <mmsystem.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int g_com_init_calls, g_com_uninit_calls;
static HRESULT g_com_init_hr = S_OK;
static HRESULT mock_co_init(LPVOID r, DWORD f) { (void)r; (void)f; g_com_init_calls++; return g_com_init_hr; }
static void mock_co_uninit(void) { g_com_uninit_calls++; }

static int g_opens, g_prepares, g_writes, g_unprepares, g_resets, g_closes;
static bool g_fail_prepare;
static MMRESULT mock_open(LPHWAVEOUT out, UINT dev, LPCWAVEFORMATEX wf, DWORD_PTR cb, DWORD_PTR inst, DWORD flags) {
    (void)dev; (void)wf; (void)cb; (void)inst; (void)flags;
    g_opens++;
    *out = (HWAVEOUT)(intptr_t)1;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_pause(HWAVEOUT wo) { (void)wo; return MMSYSERR_NOERROR; }
static MMRESULT mock_restart(HWAVEOUT wo) { (void)wo; return MMSYSERR_NOERROR; }
static MMRESULT mock_volume(HWAVEOUT wo, DWORD v) { (void)wo; (void)v; return MMSYSERR_NOERROR; }
static MMRESULT mock_prepare(HWAVEOUT wo, LPWAVEHDR h, UINT sz) {
    (void)wo; (void)sz;
    g_prepares++;
    if (g_fail_prepare) return MMSYSERR_ERROR;
    h->dwFlags |= WHDR_PREPARED;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_write(HWAVEOUT wo, LPWAVEHDR h, UINT sz) {
    (void)wo; (void)sz;
    g_writes++;
    h->dwFlags |= WHDR_DONE;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_reset(HWAVEOUT wo) { (void)wo; g_resets++; return MMSYSERR_NOERROR; }
static MMRESULT mock_unprepare(HWAVEOUT wo, LPWAVEHDR h, UINT sz) {
    (void)wo; (void)sz;
    g_unprepares++;
    h->dwFlags = 0;
    return MMSYSERR_NOERROR;
}
static MMRESULT mock_close(HWAVEOUT wo) { (void)wo; g_closes++; return MMSYSERR_NOERROR; }

#define CoInitializeEx mock_co_init
#define CoUninitialize mock_co_uninit
#define waveOutOpen mock_open
#define waveOutPause mock_pause
#define waveOutRestart mock_restart
#define waveOutSetVolume mock_volume
#define waveOutPrepareHeader mock_prepare
#define waveOutWrite mock_write
#define waveOutReset mock_reset
#define waveOutUnprepareHeader mock_unprepare
#define waveOutClose mock_close

#include "../src/video_player.c"

int g_log_level = LOG_INFO;
options_t g_opt;
void log_msg(int level, const char *tag, const char *fmt, ...) { (void)level; (void)tag; (void)fmt; }

// Fake COM objects for get_format & audio_thread tests
static UINT32 g_mt_w = 64, g_mt_h = 64, g_mt_stride = 64;
static bool g_has_aperture;
static MFVideoArea g_aperture;
static int g_audio_samples_left;

static ULONG STDMETHODCALLTYPE f_rel_stream(IStream *s) { (void)s; return 0; }
static IStreamVtbl g_sv = { .Release = f_rel_stream };
static IStream g_s = { .lpVtbl = &g_sv };

static ULONG STDMETHODCALLTYPE f_rel_bs(IMFByteStream *s) { (void)s; return 0; }
static IMFByteStreamVtbl g_bsv = { .Release = f_rel_bs };
static IMFByteStream g_bs = { .lpVtbl = &g_bsv };

static ULONG STDMETHODCALLTYPE f_rel_attr(IMFAttributes *s) { (void)s; return 0; }
static HRESULT STDMETHODCALLTYPE f_set_u32_attr(IMFAttributes *s, REFGUID k, UINT32 v) { (void)s; (void)k; (void)v; return S_OK; }
static IMFAttributesVtbl g_av = { .Release = f_rel_attr, .SetUINT32 = f_set_u32_attr };
static IMFAttributes g_a = { .lpVtbl = &g_av };

static ULONG STDMETHODCALLTYPE f_rel_mt(IMFMediaType *s) { (void)s; return 0; }
static HRESULT STDMETHODCALLTYPE f_set_guid_mt(IMFMediaType *s, REFGUID k, REFGUID v) { (void)s; (void)k; (void)v; return S_OK; }
static HRESULT STDMETHODCALLTYPE f_set_u32_mt(IMFMediaType *s, REFGUID k, UINT32 v) { (void)s; (void)k; (void)v; return S_OK; }
static HRESULT STDMETHODCALLTYPE f_get_u64_mt(IMFMediaType *s, REFGUID k, UINT64 *v) {
    (void)s;
    if (IsEqualGUID(k, &MF_MT_FRAME_SIZE)) { *v = ((UINT64)g_mt_w << 32) | g_mt_h; return S_OK; }
    return E_FAIL;
}
static HRESULT STDMETHODCALLTYPE f_get_u32_mt(IMFMediaType *s, REFGUID k, UINT32 *v) {
    (void)s;
    if (IsEqualGUID(k, &MF_MT_DEFAULT_STRIDE)) { *v = g_mt_stride; return S_OK; }
    if (IsEqualGUID(k, &MF_MT_AUDIO_SAMPLES_PER_SECOND)) { *v = 48000; return S_OK; }
    if (IsEqualGUID(k, &MF_MT_AUDIO_NUM_CHANNELS)) { *v = 2; return S_OK; }
    return E_FAIL;
}
static HRESULT STDMETHODCALLTYPE f_get_blob_mt(IMFMediaType *s, REFGUID k, UINT8 *buf, UINT32 sz, UINT32 *out) {
    (void)s;
    if (g_has_aperture && IsEqualGUID(k, &MF_MT_MINIMUM_DISPLAY_APERTURE) && sz >= sizeof g_aperture) {
        memcpy(buf, &g_aperture, sizeof g_aperture);
        if (out) *out = sizeof g_aperture;
        return S_OK;
    }
    return E_FAIL;
}
static IMFMediaTypeVtbl g_mtv = {
    .Release = f_rel_mt, .SetGUID = f_set_guid_mt, .SetUINT32 = f_set_u32_mt,
    .GetUINT64 = f_get_u64_mt, .GetUINT32 = f_get_u32_mt, .GetBlob = f_get_blob_mt,
};
static IMFMediaType g_mt = { .lpVtbl = &g_mtv };

static BYTE g_pcm_bytes[64];
static ULONG STDMETHODCALLTYPE f_rel_buf(IMFMediaBuffer *s) { (void)s; return 0; }
static HRESULT STDMETHODCALLTYPE f_lock_buf(IMFMediaBuffer *s, BYTE **d, DWORD *maxl, DWORD *curl) {
    (void)s; *d = g_pcm_bytes; if (maxl) *maxl = sizeof g_pcm_bytes; if (curl) *curl = sizeof g_pcm_bytes; return S_OK;
}
static HRESULT STDMETHODCALLTYPE f_unlock_buf(IMFMediaBuffer *s) { (void)s; return S_OK; }
static IMFMediaBufferVtbl g_bv = { .Release = f_rel_buf, .Lock = f_lock_buf, .Unlock = f_unlock_buf };
static IMFMediaBuffer g_buf = { .lpVtbl = &g_bv };

static ULONG STDMETHODCALLTYPE f_rel_samp(IMFSample *s) { (void)s; return 0; }
static HRESULT STDMETHODCALLTYPE f_contig(IMFSample *s, IMFMediaBuffer **out) { (void)s; *out = &g_buf; return S_OK; }
static IMFSampleVtbl g_smpv = { .Release = f_rel_samp, .ConvertToContiguousBuffer = f_contig };
static IMFSample g_smp = { .lpVtbl = &g_smpv };

static ULONG STDMETHODCALLTYPE f_rel_r(IMFSourceReader *s) { (void)s; return 0; }
static HRESULT STDMETHODCALLTYPE f_sel_r(IMFSourceReader *s, DWORD idx, BOOL sel) { (void)s; (void)idx; (void)sel; return S_OK; }
static HRESULT STDMETHODCALLTYPE f_set_r(IMFSourceReader *s, DWORD idx, DWORD *res, IMFMediaType *mt) { (void)s; (void)idx; (void)res; (void)mt; return S_OK; }
static HRESULT STDMETHODCALLTYPE f_get_r(IMFSourceReader *s, DWORD idx, IMFMediaType **out) { (void)s; (void)idx; *out = &g_mt; return S_OK; }
static HRESULT STDMETHODCALLTYPE f_read_r(IMFSourceReader *s, DWORD idx, DWORD c, DWORD *a, DWORD *flags, LONGLONG *ts, IMFSample **out) {
    (void)s; (void)idx; (void)c;
    if (a) *a = 0;
    if (ts) *ts = 0;
    if (g_audio_samples_left > 0) {
        g_audio_samples_left--;
        if (flags) *flags = 0;
        if (out) *out = &g_smp;
        return S_OK;
    }
    if (flags) *flags = MF_SOURCE_READERF_ENDOFSTREAM;
    if (out) *out = NULL;
    return S_OK;
}
static IMFSourceReaderVtbl g_rv = {
    .Release = f_rel_r, .SetStreamSelection = f_sel_r,
    .GetCurrentMediaType = f_get_r, .SetCurrentMediaType = f_set_r, .ReadSample = f_read_r,
};
static IMFSourceReader g_r = { .lpVtbl = &g_rv };

static IStream *WINAPI mk_s(const BYTE *d, UINT n) { (void)d; (void)n; return &g_s; }
static HRESULT WINAPI mk_bs(IStream *s, IMFByteStream **o) { (void)s; *o = &g_bs; return S_OK; }
static HRESULT WINAPI mk_a(IMFAttributes **o, UINT32 n) { (void)n; *o = &g_a; return S_OK; }
static HRESULT WINAPI mk_mt(IMFMediaType **o) { *o = &g_mt; return S_OK; }
static HRESULT WINAPI mk_r(IMFByteStream *b, IMFAttributes *a, IMFSourceReader **o) { (void)b; (void)a; *o = &g_r; return S_OK; }

static void ref_convert(const struct format *f, const uint8_t *src, LONG pitch, uint8_t *y, uint8_t *u, uint8_t *v) {
    bool full = f->range == MFNominalRange_0_255, bt709 = (f->matrix & 0xffff) == MFVideoTransferMatrix_BT709;
    const uint8_t *uv = src + (size_t)pitch * (f->matrix >> 16);
    int ky = full ? 1024 : 1192, y0 = full ? 0 : 16, kc = full ? 1024 : 1166;
    int yu = 0, yv = 0, uu = kc, uv_ = 0, vv = kc, vu = 0;
    if (bt709) {
        yu = 104; yv = 201; uu = 1014; uv_ = -113; vv = 1007; vu = -74;
        if (!full) { yu = 118; yv = 229; uu = 1154; uv_ = -129; vv = 1146; vu = -84; }
    }
    UINT32 cw = f->w / 2;
    for (UINT32 j = 0; j < f->h; j++) {
        const uint8_t *s = src + (size_t)pitch * j, *c = uv + (size_t)pitch * (j / 2);
        uint8_t *d = y + (size_t)f->w * j;
        for (UINT32 i = 0; i < cw; i++) {
            int a = c[2 * i] - 128, b = c[2 * i + 1] - 128, add = yu * a + yv * b + 512 - y0 * ky;
            d[2 * i] = clamp8((s[2 * i] * ky + add) >> 10);
            d[2 * i + 1] = clamp8((s[2 * i + 1] * ky + add) >> 10);
            if (!(j & 1)) {
                u[(size_t)cw * (j / 2) + i] = clamp8(((uu * a + uv_ * b + 512) >> 10) + 128);
                v[(size_t)cw * (j / 2) + i] = clamp8(((vv * b + vu * a + 512) >> 10) + 128);
            }
        }
    }
}

static bool never_stopped(const struct video_job *j) { (void)j; return false; }
static float vol_one(void) { return 1.0f; }

int main(void) {
    p_SHCreateMemStream = mk_s;
    p_MFCreateMFByteStreamOnStream = mk_bs;
    p_MFCreateAttributes = mk_a;
    p_MFCreateMediaType = mk_mt;
    p_MFCreateSourceReaderFromByteStream = mk_r;

    int failures = 0;

    // 1. Malformed negative and oversized MF_MT_MINIMUM_DISPLAY_APERTURE must not corrupt dimensions.
    struct format f;
    g_mt_w = 64; g_mt_h = 64; g_mt_stride = 64; g_has_aperture = true;
    memset(&g_aperture, 0, sizeof g_aperture);
    g_aperture.Area.cx = -16; g_aperture.Area.cy = 32;
    if (!get_format(&g_r, &f) || f.w != 64 || f.h != 64) {
        fprintf(stderr, "FAIL aperture_neg: got %ux%u (expected 64x64)\n", f.w, f.h);
        failures++;
    } else {
        printf("PASS aperture_neg: %ux%u\n", f.w, f.h);
    }
    g_aperture.Area.cx = 4096; g_aperture.Area.cy = 4096;
    if (!get_format(&g_r, &f) || f.w != 64 || f.h != 64) {
        fprintf(stderr, "FAIL aperture_oversize: got %ux%u (expected 64x64)\n", f.w, f.h);
        failures++;
    } else {
        printf("PASS aperture_oversize: %ux%u\n", f.w, f.h);
    }
    g_aperture.Area.cx = 48; g_aperture.Area.cy = 40;
    if (!get_format(&g_r, &f) || f.w != 48 || f.h != 40 || (f.matrix >> 16) != 64) {
        fprintf(stderr, "FAIL aperture_valid: got %ux%u plane_h=%u\n", f.w, f.h, f.matrix >> 16);
        failures++;
    } else {
        printf("PASS aperture_valid: %ux%u plane_h=%u\n", f.w, f.h, f.matrix >> 16);
    }
    g_has_aperture = false;

    // 2. COM apartment balance: RPC_E_CHANGED_MODE must NOT call CoUninitialize.
    static const uint8_t dummy[16] = { 0 };
    struct video_job job = { .data = dummy, .size = sizeof dummy, .loops = 1, .volume = vol_one, .stopped = never_stopped };
    struct playback p = { .job = &job, .start = now_ms(), .length = 10 };
    g_opt.silent_audio = false;
    g_com_init_calls = g_com_uninit_calls = 0;
    g_com_init_hr = RPC_E_CHANGED_MODE;
    g_opens = g_prepares = g_writes = g_unprepares = g_resets = g_closes = 0;
    g_fail_prepare = false;
    g_audio_samples_left = 0;
    audio_thread(&p);
    if (g_com_init_calls != 1 || g_com_uninit_calls != 0) {
        fprintf(stderr, "FAIL com_balance: init=%d uninit=%d (expected 1, 0)\n", g_com_init_calls, g_com_uninit_calls);
        failures++;
    } else {
        printf("PASS com_balance: RPC_E_CHANGED_MODE skipped CoUninitialize\n");
    }

    // 3. waveOutPrepareHeader failure must NOT call waveOutWrite or waveOutUnprepareHeader on unprepared header.
    g_com_init_hr = S_OK;
    g_com_init_calls = g_com_uninit_calls = 0;
    g_opens = g_prepares = g_writes = g_unprepares = g_resets = g_closes = 0;
    g_fail_prepare = true;
    g_audio_samples_left = 2;
    audio_thread(&p);
    if (g_prepares != 2 || g_writes != 0 || g_unprepares != 0 || g_closes != 1 || g_com_uninit_calls != 1) {
        fprintf(stderr, "FAIL prepare_fail: prep=%d writes=%d unprep=%d closes=%d uninit=%d\n",
                g_prepares, g_writes, g_unprepares, g_closes, g_com_uninit_calls);
        failures++;
    } else {
        printf("PASS prepare_fail: prep=%d writes=%d unprep=%d closes=%d\n", g_prepares, g_writes, g_unprepares, g_closes);
    }

    // 4. silent_audio defense-in-depth inside audio_thread: 0 waveOutOpen, 0 COM init.
    g_opt.silent_audio = true;
    g_com_init_calls = g_com_uninit_calls = g_opens = 0;
    audio_thread(&p);
    if (g_opens != 0 || g_com_init_calls != 0) {
        fprintf(stderr, "FAIL silent_guard: opens=%d com=%d\n", g_opens, g_com_init_calls);
        failures++;
    } else {
        printf("PASS silent_guard: opens=0 com=0\n");
    }

    // 5. Bit-exact convert() parity across all 4 color matrices on padded 128x96 (pitch 160, plane_h 112).
    const UINT32 W = 128, H = 96, PITCH = 160, PH = 112;
    uint8_t *src = malloc((size_t)PITCH * PH * 3 / 2);
    uint8_t *got = malloc((size_t)W * H * 3 / 2);
    uint8_t *exp = malloc((size_t)W * H * 3 / 2);
    uint32_t rng = 0x12345678u;
    for (size_t i = 0; i < (size_t)PITCH * PH * 3 / 2; i++) {
        rng = rng * 1664525u + 1013904223u;
        src[i] = (uint8_t)(rng >> 24);
    }
    const UINT32 mats[2] = { MFVideoTransferMatrix_BT601, MFVideoTransferMatrix_BT709 };
    const UINT32 rngs[2] = { MFNominalRange_16_235, MFNominalRange_0_255 };
    bool parity_ok = true;
    for (int m = 0; m < 2; m++) {
        for (int r = 0; r < 2; r++) {
            struct format cf = { .w = W, .h = H, .matrix = mats[m] | (PH << 16), .range = rngs[r], .stride = (LONG)PITCH };
            memset(got, 0xCC, (size_t)W * H * 3 / 2);
            memset(exp, 0xCC, (size_t)W * H * 3 / 2);
            convert(&cf, src, (LONG)PITCH, got, got + (size_t)W * H, got + (size_t)W * H * 5 / 4);
            ref_convert(&cf, src, (LONG)PITCH, exp, exp + (size_t)W * H, exp + (size_t)W * H * 5 / 4);
            if (memcmp(got, exp, (size_t)W * H * 3 / 2) != 0) parity_ok = false;
        }
    }
    free(src); free(got); free(exp);
    if (!parity_ok) {
        fprintf(stderr, "FAIL convert_parity\n");
        failures++;
    } else {
        printf("PASS convert_parity: 4/4 color matrices bit-exact\n");
    }

    if (failures) return 1;
    printf("PASS video_player_stability: all cases\n");
    return 0;
}
