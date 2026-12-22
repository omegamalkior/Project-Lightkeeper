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
