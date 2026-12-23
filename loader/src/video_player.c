// Plays the game's videos (mp4) with Media Foundation, the decoder of Windows. cclive.c is its only user.
// The bytes come from the engine, which finds them in its packages; the pictures go back to it as YUV planes
// and it draws them; the sound goes to waveOut. Details: docs/login_video.md.
#include "video_player.h"
#define COBJMACROS
#include <windows.h>
#include <mmsystem.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>

#define VIDEO MF_SOURCE_READER_FIRST_VIDEO_STREAM
#define AUDIO MF_SOURCE_READER_FIRST_AUDIO_STREAM
#define LEAD_MS 250       // between the start and the first picture: time to decode and to queue some sound
#define AUDIO_BUFFERS 32

// Looked up at run time: the N editions of Windows come without Media Foundation.
static HRESULT (WINAPI *p_MFStartup)(ULONG, DWORD);
static HRESULT (WINAPI *p_MFCreateAttributes)(IMFAttributes **, UINT32);
static HRESULT (WINAPI *p_MFCreateMediaType)(IMFMediaType **);
static HRESULT (WINAPI *p_MFCreateMFByteStreamOnStream)(IStream *, IMFByteStream **);
static HRESULT (WINAPI *p_MFCreateSourceReaderFromByteStream)(IMFByteStream *, IMFAttributes *, IMFSourceReader **);
static IStream *(WINAPI *p_SHCreateMemStream)(const BYTE *, UINT);

static BOOL CALLBACK load_mf(PINIT_ONCE once, void *arg, void **ctx) {
    HMODULE plat = LoadLibraryW(L"mfplat.dll"), rw = LoadLibraryW(L"mfreadwrite.dll"), shl = LoadLibraryW(L"shlwapi.dll");
    if (!plat || !rw || !shl) return FALSE;
    p_MFStartup = (void *)GetProcAddress(plat, "MFStartup");
    p_MFCreateAttributes = (void *)GetProcAddress(plat, "MFCreateAttributes");
    p_MFCreateMediaType = (void *)GetProcAddress(plat, "MFCreateMediaType");
    p_MFCreateMFByteStreamOnStream = (void *)GetProcAddress(plat, "MFCreateMFByteStreamOnStream");
    p_MFCreateSourceReaderFromByteStream = (void *)GetProcAddress(rw, "MFCreateSourceReaderFromByteStream");
    p_SHCreateMemStream = (void *)GetProcAddress(shl, "SHCreateMemStream");
    return p_MFStartup && p_MFCreateAttributes && p_MFCreateMediaType && p_MFCreateMFByteStreamOnStream &&
           p_MFCreateSourceReaderFromByteStream && p_SHCreateMemStream && SUCCEEDED(p_MFStartup(MF_VERSION, MFSTARTUP_FULL));
}

static IMFSourceReader *open_reader(const struct video_job *job, DWORD stream) {
    IStream *mem = p_SHCreateMemStream(job->data, (UINT)job->size);
    IMFByteStream *bytes = NULL; IMFAttributes *attr = NULL; IMFSourceReader *r = NULL;
    if (mem && SUCCEEDED(p_MFCreateMFByteStreamOnStream(mem, &bytes)) && SUCCEEDED(p_MFCreateAttributes(&attr, 1))) {
        IMFAttributes_SetUINT32(attr, &MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING, TRUE);
        if (FAILED(p_MFCreateSourceReaderFromByteStream(bytes, attr, &r))) r = NULL;
    }
    if (attr) IMFAttributes_Release(attr);
    if (bytes) IMFByteStream_Release(bytes);
    if (mem) IStream_Release(mem);
    if (!r) return NULL;
    IMFSourceReader_SetStreamSelection(r, (DWORD)MF_SOURCE_READER_ALL_STREAMS, FALSE);
    if (FAILED(IMFSourceReader_SetStreamSelection(r, stream, TRUE))) { IMFSourceReader_Release(r); return NULL; }
    return r;
}

static HRESULT ask_format(IMFSourceReader *r, DWORD stream, const GUID *major, const GUID *sub) {
    IMFMediaType *t = NULL;
    HRESULT hr = p_MFCreateMediaType(&t);
    if (FAILED(hr)) return hr;
    IMFMediaType_SetGUID(t, &MF_MT_MAJOR_TYPE, major);
    IMFMediaType_SetGUID(t, &MF_MT_SUBTYPE, sub);
    if (stream == AUDIO) IMFMediaType_SetUINT32(t, &MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
    hr = IMFSourceReader_SetCurrentMediaType(r, stream, NULL, t);
    IMFMediaType_Release(t);
    return hr;
}

static void rewind_reader(IMFSourceReader *r) {
    PROPVARIANT zero = { .vt = VT_I8 };
    IMFSourceReader_SetCurrentPosition(r, &GUID_NULL, &zero);
}

static int64_t now_ms(void) {
    static LARGE_INTEGER f;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return c.QuadPart / f.QuadPart * 1000 + c.QuadPart % f.QuadPart * 1000 / f.QuadPart;
}
// Until the given time, or false as soon as the video is stopped.
static bool wait_until(const struct video_job *job, int64_t when) {
    for (;;) {
        if (job->stopped(job)) return false;
        int64_t left = when - now_ms();
        if (left <= 0) return true;
        Sleep((DWORD)(left > 20 ? 20 : left));
    }
}

struct playback { const struct video_job *job; int64_t start, length; };  // ms

static DWORD WINAPI audio_thread(void *arg) {
    if (g_opt.silent_audio) return 0;
    struct playback *p = arg;
    const struct video_job *job = p->job;
    HRESULT com = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    IMFSourceReader *r = open_reader(job, AUDIO);
    IMFMediaType *t = NULL; HWAVEOUT wo = NULL;
    WAVEHDR hdr[AUDIO_BUFFERS] = { 0 };
    DWORD cap[AUDIO_BUFFERS] = { 0 };
    HANDLE done = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (done && r && SUCCEEDED(ask_format(r, AUDIO, &MFMediaType_Audio, &MFAudioFormat_PCM)) &&
        SUCCEEDED(IMFSourceReader_GetCurrentMediaType(r, AUDIO, &t))) {
        UINT32 rate = 0, channels = 0;
        IMFMediaType_GetUINT32(t, &MF_MT_AUDIO_SAMPLES_PER_SECOND, &rate);
        IMFMediaType_GetUINT32(t, &MF_MT_AUDIO_NUM_CHANNELS, &channels);
        if (rate && channels) {
            WAVEFORMATEX wf = { WAVE_FORMAT_PCM, (WORD)channels, rate, rate * channels * 2, (WORD)(channels * 2), 16, 0 };
            LOGI("video: sound %u Hz, %u channel(s)", rate, channels);
            if (waveOutOpen(&wo, WAVE_MAPPER, &wf, (DWORD_PTR)done, 0, CALLBACK_EVENT)) { wo = NULL; LOGW("video: no sound output"); }
        } else LOGI("video: no sound track");
    } else LOGI("video: no sound track");
    float volume = -1;
    for (long loop = 0, i = 0; wo && loop < job->loops; loop++) {
        int64_t begin = p->start + loop * p->length;
        if (loop) { rewind_reader(r); if (!wait_until(job, begin - LEAD_MS)) break; }
        else waveOutPause(wo);
        bool playing = loop > 0;
        while (!job->stopped(job)) {
            if (!playing && now_ms() >= begin) { waveOutRestart(wo); playing = true; }
            if (volume != job->volume()) {
                volume = job->volume();
                DWORD v = (DWORD)(65535 * (volume < 0 ? 0 : volume > 1 ? 1 : volume));
                waveOutSetVolume(wo, v << 16 | v);
            }
            WAVEHDR *h = &hdr[i % AUDIO_BUFFERS];
            if ((h->dwFlags & WHDR_PREPARED) && !(h->dwFlags & WHDR_DONE)) { WaitForSingleObject(done, 10); continue; }
            DWORD flags = 0; IMFSample *s = NULL; IMFMediaBuffer *b = NULL;
            if (FAILED(IMFSourceReader_ReadSample(r, AUDIO, 0, NULL, &flags, NULL, &s)) || flags & (MF_SOURCE_READERF_ENDOFSTREAM | MF_SOURCE_READERF_ERROR)) {
                if (s) IMFSample_Release(s);
                break;
            }
            if (!s) continue;
            if (SUCCEEDED(IMFSample_ConvertToContiguousBuffer(s, &b))) {
                BYTE *d; DWORD n;
                if (SUCCEEDED(IMFMediaBuffer_Lock(b, &d, NULL, &n))) {
                    size_t slot = (size_t)(i % AUDIO_BUFFERS);
                    if (h->dwFlags & WHDR_PREPARED) {
                        waveOutUnprepareHeader(wo, h, sizeof *h);
                        h->dwFlags &= ~WHDR_PREPARED;
                    }
                    bool ready = false;
                    if (n) {
                        if (cap[slot] < n) {
                            char *buf = realloc(h->lpData, n);
                            if (buf) { h->lpData = buf; cap[slot] = n; }
                        }
                        if (cap[slot] >= n && h->lpData) {
                            memcpy(h->lpData, d, n);
                            ready = true;
                        }
                    }
                    IMFMediaBuffer_Unlock(b);
                    if (ready) {
                        h->dwBufferLength = n;
                        h->dwFlags = 0;
                        if (waveOutPrepareHeader(wo, h, sizeof *h) == MMSYSERR_NOERROR) {
                            if (waveOutWrite(wo, h, sizeof *h)) h->dwFlags |= WHDR_DONE;
                            i++;
                        } else {
                            h->dwFlags = 0;
                        }
                    }
                }
                IMFMediaBuffer_Release(b);
            }
            IMFSample_Release(s);
        }
        if (!playing) { if (!wait_until(job, begin)) break; waveOutRestart(wo); }
    }
    if (wo) {
        for (int i = 0; i < AUDIO_BUFFERS; i++) while ((hdr[i].dwFlags & WHDR_PREPARED) && !(hdr[i].dwFlags & WHDR_DONE) && !job->stopped(job)) WaitForSingleObject(done, 10);
        waveOutReset(wo);
        for (int i = 0; i < AUDIO_BUFFERS; i++) if (hdr[i].lpData) {
            if (hdr[i].dwFlags & WHDR_PREPARED) waveOutUnprepareHeader(wo, &hdr[i], sizeof hdr[i]);
            free(hdr[i].lpData);
        }
        waveOutClose(wo);
    }
    if (t) IMFMediaType_Release(t);
    if (r) IMFSourceReader_Release(r);
    if (done) CloseHandle(done);
    if (SUCCEEDED(com)) CoUninitialize();
    return 0;
}

struct format { UINT32 w, h, matrix, range; LONG stride; };
static bool get_format(IMFSourceReader *r, struct format *f) {
    IMFMediaType *t = NULL; UINT64 size = 0; MFVideoArea area; UINT32 stride = 0;
    if (FAILED(IMFSourceReader_GetCurrentMediaType(r, VIDEO, &t))) return false;
    IMFMediaType_GetUINT64(t, &MF_MT_FRAME_SIZE, &size);
    *f = (struct format){ .w = (UINT32)(size >> 32), .h = (UINT32)size };
    IMFMediaType_GetUINT32(t, &MF_MT_DEFAULT_STRIDE, &stride);
    f->stride = stride ? (LONG)stride : (LONG)f->w;
    if (FAILED(IMFMediaType_GetUINT32(t, &MF_MT_YUV_MATRIX, &f->matrix))) f->matrix = f->h >= 720 ? MFVideoTransferMatrix_BT709 : MFVideoTransferMatrix_BT601;
    IMFMediaType_GetUINT32(t, &MF_MT_VIDEO_NOMINAL_RANGE, &f->range);
    f->matrix |= f->h << 16;  // the height of the planes in memory; the visible one may be smaller (1088 and 1080)
    if (SUCCEEDED(IMFMediaType_GetBlob(t, &MF_MT_MINIMUM_DISPLAY_APERTURE, (UINT8 *)&area, sizeof area, NULL)) &&
        !area.OffsetX.value && !area.OffsetY.value &&
        area.Area.cx > 0 && area.Area.cy > 0 &&
        (UINT32)area.Area.cx <= f->w && (UINT32)area.Area.cy <= f->h) {
        f->w = (UINT32)area.Area.cx; f->h = (UINT32)area.Area.cy;
    }
    f->w &= ~1u; f->h &= ~1u;
    IMFMediaType_Release(t);
    return f->w && f->h;
}

static inline uint8_t clamp8(int v) { return (uint8_t)(v < 0 ? 0 : v > 255 ? 255 : v); }
// NV12 to three planes. The engine turns them into RGB with the BT.601 full range formula
// (NativeOnFrameRawData), so the usual BT.709 or BT.601 studio range is converted to that. Factors x 1024.
static void convert(const struct format *f, const uint8_t *src, LONG pitch, uint8_t *y, uint8_t *u, uint8_t *v) {
    bool full = f->range == MFNominalRange_0_255, bt709 = (f->matrix & 0xffff) == MFVideoTransferMatrix_BT709;
    const uint8_t *uv = src + (size_t)pitch * (f->matrix >> 16);
    int ky = full ? 1024 : 1192, y0 = full ? 0 : 16, kc = full ? 1024 : 1166;
    int yu = 0, yv = 0, uu = kc, uv_ = 0, vv = kc, vu = 0;
    if (bt709) {
        yu = 104; yv = 201; uu = 1014; uv_ = -113; vv = 1007; vu = -74;  // full range
        if (!full) { yu = 118; yv = 229; uu = 1154; uv_ = -129; vv = 1146; vu = -84; }
    }
    UINT32 cw = f->w / 2;
    int y_off = 512 - y0 * ky;
    for (UINT32 j = 0; j < f->h; j += 2) {
        const uint8_t *s0 = src + (size_t)pitch * j, *s1 = s0 + (size_t)pitch;
        const uint8_t *c = uv + (size_t)pitch * (j >> 1);
        uint8_t *d0 = y + (size_t)f->w * j, *d1 = d0 + (size_t)f->w;
        uint8_t *du = u + (size_t)cw * (j >> 1), *dv = v + (size_t)cw * (j >> 1);
        for (UINT32 i = 0; i < cw; i++) {
            int a = c[2 * i] - 128, b = c[2 * i + 1] - 128, add = yu * a + yv * b + y_off;
            d0[2 * i] = clamp8((s0[2 * i] * ky + add) >> 10);
            d0[2 * i + 1] = clamp8((s0[2 * i + 1] * ky + add) >> 10);
            d1[2 * i] = clamp8((s1[2 * i] * ky + add) >> 10);
            d1[2 * i + 1] = clamp8((s1[2 * i + 1] * ky + add) >> 10);
            du[i] = clamp8(((uu * a + uv_ * b + 512) >> 10) + 128);
            dv[i] = clamp8(((vv * b + vu * a + 512) >> 10) + 128);
        }
    }
}

bool video_play(const struct video_job *job) {
    static INIT_ONCE once = INIT_ONCE_STATIC_INIT;
    if (!InitOnceExecuteOnce(&once, load_mf, NULL, NULL)) { LOGW("video: Media Foundation is not available"); return false; }
    HRESULT com = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    bool ok = false; struct format f; HANDLE sound = NULL; uint8_t *planes = NULL;
    IMFSourceReader *r = open_reader(job, VIDEO);
    HRESULT hr = r ? ask_format(r, VIDEO, &MFMediaType_Video, &MFVideoFormat_NV12) : E_FAIL;
    if (FAILED(hr) || !get_format(r, &f)) { LOGW("video: cannot be decoded (0x%lx)", hr); goto end; }
    PROPVARIANT d = { 0 };
    struct playback p = { job, now_ms() + LEAD_MS, 0 };
    if (SUCCEEDED(IMFSourceReader_GetPresentationAttribute(r, (DWORD)MF_SOURCE_READER_MEDIASOURCE, &MF_PD_DURATION, &d))) p.length = (int64_t)(d.uhVal.QuadPart / 10000);
    LOGI("video: %ux%u, %.2f s", f.w, f.h, p.length / 1000.0);
    planes = malloc((size_t)f.w * f.h * 3 / 2);
    if (!planes) goto end;
    // The movie has its own output device, independent of the OpenSL mixer.
    if (!g_opt.silent_audio) sound = CreateThread(NULL, 0, audio_thread, &p, 0, NULL);
    long shown = 0, late = 0;
    ok = true;
    for (long loop = 0; ok && loop < job->loops && !job->stopped(job); loop++) {
        if (loop) rewind_reader(r);
        int64_t begin = p.start + loop * p.length;
        while (!job->stopped(job)) {
            DWORD flags = 0; LONGLONG ts = 0; IMFSample *s = NULL; IMFMediaBuffer *b = NULL;
            hr = IMFSourceReader_ReadSample(r, VIDEO, 0, NULL, &flags, &ts, &s);
            if (FAILED(hr) || flags & MF_SOURCE_READERF_ERROR) { LOGW("video: decoding stopped (0x%lx)", hr); ok = false; if (s) IMFSample_Release(s); break; }
            if (flags & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) {
                if (!get_format(r, &f)) { ok = false; if (s) IMFSample_Release(s); break; }
                uint8_t *next = malloc((size_t)f.w * f.h * 3 / 2);
                if (!next) { ok = false; if (s) IMFSample_Release(s); break; }
                free(planes); planes = next;
            }
            if (s) {
                int64_t due = begin + ts / 10000;
                if (now_ms() > due + 100 && shown) late++;  // too late: skip it and catch up
                else if (SUCCEEDED(IMFSample_ConvertToContiguousBuffer(s, &b))) {
                    BYTE *data; DWORD n;
                    if (SUCCEEDED(IMFMediaBuffer_Lock(b, &data, NULL, &n))) {
                        uint8_t *u = planes + (size_t)f.w * f.h, *v = u + (size_t)f.w * f.h / 4;
                        bool whole = f.stride >= (LONG)f.w && (f.matrix >> 16) >= f.h && n >= (size_t)f.stride * (f.matrix >> 16) * 3 / 2;
                        if (whole) convert(&f, data, f.stride, planes, u, v);
                        IMFMediaBuffer_Unlock(b);
                        if (whole && wait_until(job, due)) { job->frame(job, planes, u, v, (int)f.w, (int)f.h); shown++; }
                    }
                    IMFMediaBuffer_Release(b);
                }
                IMFSample_Release(s);
            }
            if (flags & MF_SOURCE_READERF_ENDOFSTREAM) break;
        }
        if (ok) wait_until(job, begin + p.length);
    }
    LOGI("video: %ld pictures shown, %ld skipped%s", shown, late, job->stopped(job) ? ", stopped by the game" : "");
end:
    if (sound) { WaitForSingleObject(sound, INFINITE); CloseHandle(sound); }  // it uses p and job
    free(planes);
    if (r) IMFSourceReader_Release(r);
    if (SUCCEEDED(com)) CoUninitialize();
    return ok;
}
