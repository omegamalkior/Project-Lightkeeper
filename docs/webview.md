# Announcements WebView

The Windows loader has no embedded browser. It returns a unique integer for each
`MessiahWebView.createWebView` call and acknowledges configuration without displaying a
window. On `loadUrl` it passes the handle and original Java string directly back to
`didFailLoading`. The handler does not resolve the host, launch a browser or fetch the page.

## Evidence from client 1.0.55905540

A loopback run with `--log-level 3` showed five static Java methods at the title screen.
The client created a view, set the background color, showed it, configured the JavaScript
interface scheme, hid the view and requested a URL. The loader previously returned the JNI
defaults without notifying the listener.

In this build the exported `MessiahWebView_didFailLoading` callback at `libGame.so+0x51aa470`
looks up the view by integer ID, reads its URL with GetStringUTFChars and dispatches event 2
to the listener. The loader resolves the export by name. No client address is hardcoded.

## Validation

On client 1.0.55905540 the 30-second offline run presented a frame. A 90-second loopback
run with `--log-level 3 --tap "40,640,400" --capture-frame 1951` reported one load failure.
The exit report showed handlers for all five WebView methods. The title screen remained
interactive and the tap reached the gate handshake. Login then stopped at the known
session key mismatch (issue #1). Both runs exited with code zero, no aborts and no SDK
game reports. The announcement content is unavailable in this mode.

## What showing the announcements would take

Nothing in this section is implemented. It describes the official page, from a copy of its files made
in December 2026 by LilBigJP. The copy is game data and is not in the repository.

### The page

The view opens a small web application on `g108na-announcement.h5.easebar.com`:

| Path | Content |
|---|---|
| `/announcement/` | HTML shell |
| `/announcement/static/js/main.<hash>.js` | The application |
| `/announcement/static/css/main.<hash>.css` | Its styles |

The application reads these query parameters, among others:

| Parameter | Effect |
|---|---|
| `lang` | Language of the content |
| `activityType` | `and` or `ios` selects the channel `GameOfficial`; any other value selects `GameChannel` |
| `isPreview` | `1` asks an internal NetEase host for unpublished content; any other value loads the published content |
| `p` | Project name. Used for the preview and for the name of the callback below |

The published content is one JSON file, with the whole name in lower case:

    https://g108na.update.easebar.com/announcement-g108na-<lang>-<channel>-0

Its main fields are `displayTree` (the menu, with the entries in `children`), `announcements` (the
texts, as HTML) and `tplStyle` (colours, font and background images).

When it has loaded, the page reports the unread count by opening
`<p in lower case>callback://unreadAnnouncementsInfo?info=<JSON>`, where the JSON has `unreadCount`
and `modalId`. The client configures a JavaScript interface scheme when it creates the view (see
above). That it is this scheme is not verified.

### Checked in a desktop browser

The saved files were loaded in Chrome at 1280x720, with every other request blocked:

- With `isPreview=0`, the menu and the texts appear.
- The images, the backgrounds and the font are missing. They are on two other hosts,
  `g108nanotice.fp.ps.easebar.com` and `g108notice.fp.ps.netease.com`, and are not in the copy. The
  two English files refer to 22 of them.
- With `isPreview=1`, the page stays blank, because the preview host does not answer.

It has been reported that the client opens the page with `isPreview=1`. This is not verified: the
loader does not log the URL. If it is so, a local version has to serve the published content for that
case too.

### Missing pieces

1. **A renderer in the loader.** This is the main one. `loadUrl` always reports a failure, so
   the files alone change nothing on screen.
2. **Routes in `server/drserver.py`.** A file placed in
   `runtime/server_content/g108na.update.easebar.com/` under the exact name in the URL is already
   served. The page itself is not: `/announcement/` is a folder, and `cdn_file()` only returns files.
   Files are also sent as `application/octet-stream`, while a browser needs `text/html` and
   `text/css`. The JSON is on a different host from the page, so its reply needs an
   `Access-Control-Allow-Origin` header.
3. **Content.** The official announcements are dated and mostly about maintenance and the closure. A
   page of our own, served locally, would avoid the game's files altogether.
