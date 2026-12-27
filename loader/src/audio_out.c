// WASAPI output in shared mode, event-driven: Windows signals an event each time it has taken a period (10 ms) of
// sound, and converts our format to the one of its mixer. Details: docs/audio.md.
#define COBJMACROS
#include "audio_out.h"
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <avrt.h>
#include <stdlib.h>

// Defined here: the import libraries do not have them.
static const GUID clsid_enumerator = { 0xbcde0395, 0xe52f, 0x467c, { 0x8e, 0x3d, 0xc4, 0x57, 0x92, 0x91, 0x69, 0x2e } };
static const GUID iid_enumerator = { 0xa95664d2, 0x9614, 0x4f35, { 0xa7, 0x46, 0xde, 0x8d, 0xb6, 0x36, 0x17, 0xe6 } };
static const GUID iid_client = { 0x1cb9ad4c, 0xdbfa, 0x4c32, { 0xb1, 0x78, 0xc2, 0xf5, 0x68, 0xa7, 0x03, 0xb2 } };
static const GUID iid_render = { 0xf294acfc, 0x3146, 0x4483, { 0xa7, 0xbf, 0xad, 0xdc, 0xa7, 0xc2, 0x60, 0xe2 } };
static const GUID iid_notify = { 0x7991eec9, 0x7e89, 0x4d85, { 0x83, 0x90, 0x6c, 0x70, 0x3c, 0xec, 0x60, 0xc0 } };
static const GUID iid_unknown = { 0, 0, 0, { 0xc0, 0, 0, 0, 0, 0, 0, 0x46 } };

struct audio_out {
    IMMNotificationClient notify;  // first: Windows hands this pointer back
    IMMDeviceEnumerator *devices;
    IAudioClient *client;
    IAudioRenderClient *render;
    HANDLE ready;
    UINT32 size, block;  // frames in the device buffer, bytes in a frame
    volatile LONG changed;
    HANDLE priority;
    bool com, notified;
};

// ---- another default device (called on a thread of Windows) ----
static HRESULT STDMETHODCALLTYPE n_query(IMMNotificationClient *self, REFIID iid, void **out) {
    bool known = IsEqualIID(iid, &iid_unknown) || IsEqualIID(iid, &iid_notify);
    *out = known ? self : NULL;
    return known ? S_OK : E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE n_ref(IMMNotificationClient *self) { return 1; }  // lives as long as the audio_out
static HRESULT STDMETHODCALLTYPE n_state(IMMNotificationClient *self, LPCWSTR id, DWORD state) { return S_OK; }
static HRESULT STDMETHODCALLTYPE n_device(IMMNotificationClient *self, LPCWSTR id) { return S_OK; }
static HRESULT STDMETHODCALLTYPE n_default(IMMNotificationClient *self, EDataFlow flow, ERole role, LPCWSTR id) {
    audio_out *a = (audio_out *)self;
    if (flow == eRender && role == eConsole) {
        InterlockedExchange(&a->changed, 1);
        SetEvent(a->ready);
    }
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE n_property(IMMNotificationClient *self, LPCWSTR id, const PROPERTYKEY key) { return S_OK; }
static IMMNotificationClientVtbl notify_vt = { n_query, n_ref, n_ref, n_state, n_device, n_device, n_default, n_property };

audio_out *audio_out_open(const WAVEFORMATEX *format, HANDLE ready) {
    audio_out *a = calloc(1, sizeof *a);
    if (!a) return NULL;
    a->notify.lpVtbl = &notify_vt;
    a->ready = ready;
    a->block = format->nBlockAlign;
    a->com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    IMMDevice *device = NULL;
    HRESULT hr = CoCreateInstance(&clsid_enumerator, NULL, CLSCTX_ALL, &iid_enumerator, (void **)&a->devices);
    // Before asking for the default device, so that no change goes unnoticed.
    if (SUCCEEDED(hr)) a->notified = SUCCEEDED(IMMDeviceEnumerator_RegisterEndpointNotificationCallback(a->devices, &a->notify));
    if (SUCCEEDED(hr)) hr = IMMDeviceEnumerator_GetDefaultAudioEndpoint(a->devices, eRender, eConsole, &device);
    if (SUCCEEDED(hr)) hr = IMMDevice_Activate(device, &iid_client, CLSCTX_ALL, NULL, (void **)&a->client);
    if (SUCCEEDED(hr)) hr = IAudioClient_Initialize(a->client, AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_EVENTCALLBACK |
                                                    AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
                                                    0, 0, format, NULL);
    if (SUCCEEDED(hr)) hr = IAudioClient_SetEventHandle(a->client, ready);
    if (SUCCEEDED(hr)) hr = IAudioClient_GetBufferSize(a->client, &a->size);
    if (SUCCEEDED(hr)) hr = IAudioClient_GetService(a->client, &iid_render, (void **)&a->render);
    if (device) IMMDevice_Release(device);
    if (FAILED(hr)) {
        LOGD("audio: no WASAPI output (0x%lx)", (unsigned long)hr);
        audio_out_close(a);
        return NULL;
    }
    DWORD task = 0;  // the scheduler favours this thread over the busy ones of the game
    a->priority = AvSetMmThreadCharacteristicsW(L"Audio", &task);
    LOGI("audio: WASAPI output, %u Hz, device buffer of %.1f ms", (unsigned)format->nSamplesPerSec,
         a->size * 1000.0 / format->nSamplesPerSec);
    return a;
}

void audio_out_close(audio_out *a) {
    if (!a) return;
    if (a->priority) AvRevertMmThreadCharacteristics(a->priority);
    if (a->client) IAudioClient_Stop(a->client);
    // Waits for a notification that is running, so nothing uses the memory afterwards.
    if (a->notified) IMMDeviceEnumerator_UnregisterEndpointNotificationCallback(a->devices, &a->notify);
    if (a->render) IAudioRenderClient_Release(a->render);
    if (a->client) IAudioClient_Release(a->client);
    if (a->devices) IMMDeviceEnumerator_Release(a->devices);
    if (a->com) CoUninitialize();
    free(a);
}

int audio_out_room(audio_out *a, uint32_t *queued) {
    UINT32 padding;
    if (a->changed || FAILED(IAudioClient_GetCurrentPadding(a->client, &padding))) return -1;
    if (queued) *queued = padding;
    return (int)(a->size - padding);
}

bool audio_out_write(audio_out *a, const void *data, uint32_t frames) {
    BYTE *to;
    if (FAILED(IAudioRenderClient_GetBuffer(a->render, frames, &to))) return false;
    memcpy(to, data, (size_t)frames * a->block);
    return SUCCEEDED(IAudioRenderClient_ReleaseBuffer(a->render, frames, 0));
}

bool audio_out_start(audio_out *a) { return SUCCEEDED(IAudioClient_Start(a->client)); }
bool audio_out_pause(audio_out *a) { return SUCCEEDED(IAudioClient_Stop(a->client)); }
bool audio_out_flush(audio_out *a) { return SUCCEEDED(IAudioClient_Stop(a->client)) && SUCCEEDED(IAudioClient_Reset(a->client)); }
