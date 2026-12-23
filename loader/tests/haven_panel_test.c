// Exercise the subtitle reader on a private page with inert UI sinks.
// No windows, timers, input or file mappings. -AA -A
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <wchar.h>
#include <stddef.h>

static WCHAR shown[4090];
static int visible, pending;
static LONG *stamp, *attach;
static void *copy_then_change(void *dst, const void *src, size_t size) {
    void *r = memcpy(dst, src, size);
    if (pending==1) *stamp += 2;
    if (pending==2) *attach = 1;
    pending = 0;
    return r;
}
static int compare_then_change(const void *left, const void *right, size_t size) {
    int result = memcmp(left, right, size);
    if (pending==3) *stamp += 2;
    if (pending==4) *attach = 1;
    pending = 0;
    return result;
}
static BOOL set_text(const WCHAR *s) {
    size_t n = wcslen(s);
    if (n>=4090) abort();
    wcscpy(shown, s);
    return TRUE;
}
#define LOGI(...)
#define LOGW(...)
#define memcpy copy_then_change
#define memcmp compare_then_change
#define SetWindowTextW(h,text) set_text(text)
#define IsIconic(h) FALSE
#define IsWindowVisible(h) ((h)==(HWND)1 ? TRUE : visible)
#define ShowWindow(h,cmd) ((void)(visible = (cmd)!=SW_HIDE))
#define GetClientRect(h,r) ((r)->right=1280,(r)->bottom=720)
#define SetRect(r,x,y,w,h) ((void)0)
#define GetDC(h) ((HDC)0)
#define SelectObject(dc,font) ((HGDIOBJ)0)
#define DrawTextW(dc,text,n,r,flags) ((r)->bottom=50)
#define ReleaseDC(h,dc) ((void)0)
#define ClientToScreen(h,pt) ((void)0)
#define SetWindowPos(...) ((void)(visible=1))
#include "../src/haven_panel.h"
_Static_assert(offsetof(HavenPage,text)==12,"text offset");
static HavenPage private_page;
static int bad;
static void check(int ok, const char *name) {
    if (!ok) { printf("FAIL %s\n",name); bad++; }
}
static void render(void) { haven_refresh((HWND)1); }
static void seed(void) {
    haven_page=&private_page;
    haven_label=(HWND)2;
    stamp=&private_page.version;
    attach=&private_page.attaching;
    *attach=0;
    *stamp+=4;
    *stamp &= ~1;
    if (!*stamp) *stamp=4;
    memset(private_page.text,0,sizeof private_page.text);
    private_page.text[0]='A';
    render();
    check(visible && !wcscmp(shown,L"A") && haven_version==*stamp, "valid");
    *stamp+=2;
}
static void hidden(const char *name) {
    render();
    check(!visible && !haven_caption[0] && !shown[0],name);
}
int main(void) {
    seed(); *stamp=0; hidden("missing_version");
    seed(); *stamp |= 1; hidden("writer_in_progress");
    seed(); *attach=1; hidden("reattaching");
    seed(); pending=1; hidden("changed_during_copy");
    seed(); pending=2; hidden("attach_during_copy");
    seed(); *stamp=haven_version; pending=3; hidden("changed_during_compare");
    seed(); *stamp=haven_version; pending=4; hidden("attach_during_compare");
    seed(); private_page.text[0]=0; hidden("empty");
    seed(); *stamp=haven_version; private_page.text[0]=0; hidden("cleared_without_update");
    seed(); *stamp=haven_version; private_page.text[0]='Z'; hidden("replaced_without_update");
    hidden("unpublished_text_stays_hidden");
    seed(); private_page.text[0]=0xd800; hidden("unpaired_high");
    seed(); private_page.text[0]=0xdc00; hidden("unpaired_low");
    seed(); private_page.text[2]='B'; hidden("embedded_nul");
    seed(); wmemset(private_page.text,L'Z',4090); hidden("no_terminator");
    seed(); wmemset(private_page.text,L'X',4089); private_page.text[4089]=0; render();
    check(visible && wcslen(shown)==4089,"max_length");
    seed(); private_page.text[0]=0xd83d; private_page.text[1]=0xde04; render();
    check(visible && wcslen(shown)==2 && !wcscmp(shown,private_page.text),"surrogate_pair");
    seed(); private_page.text[0]=0xd800; render(); *stamp+=2;
    private_page.text[0]=L'B'; render();
    check(visible && !wcscmp(shown,L"B") && haven_version==*stamp,"valid_after_invalid");
    printf("reader failures=%d\n",bad);
    return bad?1:0;
}
