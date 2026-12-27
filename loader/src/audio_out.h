// A sound output of Windows (WASAPI, shared mode) for one stream. All functions belong to the thread that opened it.
#pragma once
#include "common.h"
#include <windows.h>
#include <mmreg.h>

typedef struct audio_out audio_out;

// Opens the default output device. ready (an auto-reset event) is signalled whenever the device wants more
// sound, and when another device becomes the default. NULL if there is no device or it refuses the format.
audio_out *audio_out_open(const WAVEFORMATEX *format, HANDLE ready);
void audio_out_close(audio_out *a);
// The frames that fit now, or -1 when this output is of no more use (unplugged, or no longer the default):
// close it and open another. *queued, if wanted, gets the frames that the device has not played yet.
int audio_out_room(audio_out *a, uint32_t *queued);
bool audio_out_write(audio_out *a, const void *data, uint32_t frames);
bool audio_out_start(audio_out *a);
bool audio_out_pause(audio_out *a);
bool audio_out_flush(audio_out *a);  // pauses and drops what is queued
