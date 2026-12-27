//! The window of Windows around `ui`: it passes on the mouse and the keys, and shows the pictures.
use crate::canvas::Canvas;
use crate::game::Game;
use crate::pick::pick;
use crate::saves::Saves;
use crate::settings::Settings;
use crate::ui::{mark, Actions, Checks, Event, Part, Ui, HEIGHT, WIDTH};
use crate::win::{system_is_spanish, wide, Handle};
use std::cell::RefCell;
use std::ffi::c_void;
use std::io;
use std::ptr::{null, null_mut};
use std::time::Instant;

#[repr(C)]
struct Class {
    style: u32,
    procedure: extern "system" fn(Handle, u32, usize, isize) -> isize,
    class_extra: i32,
    window_extra: i32,
    instance: Handle,
    icon: Handle,
    cursor: Handle,
    background: Handle,
    menu: *const u16,
    name: *const u16,
}

#[repr(C)]
struct Message {
    window: Handle,
    message: u32,
    w: usize,
    l: isize,
    time: u32,
    point: [i32; 2],
    private: u32,
}

/// TRACKMOUSEEVENT
#[repr(C)]
struct Track {
    size: u32,
    flags: u32,
    window: Handle,
    hover: u32,
}

/// BITMAPINFOHEADER
#[repr(C)]
struct PictureInfo {
    size: u32,
    w: i32,
    h: i32,
    planes: u16,
    bits: u16,
    rest: [u32; 6],
}

#[link(name = "user32")]
extern "system" {
    fn RegisterClassW(class: *const Class) -> u16;
    fn CreateWindowExW(
        extended: u32,
        class: *const u16,
        text: *const u16,
        style: u32,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        parent: Handle,
        menu: Handle,
        instance: Handle,
        param: *const c_void,
    ) -> Handle;
    fn ShowWindow(window: Handle, how: i32) -> i32;
    fn DestroyWindow(window: Handle) -> i32;
    fn DestroyIcon(icon: Handle) -> i32;
    fn DefWindowProcW(window: Handle, message: u32, w: usize, l: isize) -> isize;
    fn PeekMessageW(message: *mut Message, window: Handle, first: u32, last: u32, remove: u32) -> i32;
    fn MsgWaitForMultipleObjects(count: u32, handles: *const Handle, all: i32, wait: u32, kinds: u32) -> u32;
    fn TranslateMessage(message: *const Message) -> i32;
    fn DispatchMessageW(message: *const Message) -> isize;
    fn SendMessageW(window: Handle, message: u32, w: usize, l: isize) -> isize;
    fn SetForegroundWindow(window: Handle) -> i32;
    fn GetForegroundWindow() -> Handle;
    fn IsIconic(window: Handle) -> i32;
    fn SetCapture(window: Handle) -> Handle;
    fn ReleaseCapture() -> i32;
    fn TrackMouseEvent(track: *mut Track) -> i32;
    fn GetKeyState(key: i32) -> i16;
    fn GetSystemMetrics(index: i32) -> i32;
    fn SystemParametersInfoW(action: u32, w: u32, data: *mut c_void, how: u32) -> i32;
    fn GetDpiForSystem() -> u32;
    fn LoadCursorW(instance: Handle, name: *const u16) -> Handle;
    fn FindWindowW(class: *const u16, title: *const u16) -> Handle;
    fn GetDC(window: Handle) -> Handle;
    fn ReleaseDC(window: Handle, dc: Handle) -> i32;
}
#[link(name = "gdi32")]
extern "system" {
    fn GetDeviceCaps(dc: Handle, index: i32) -> i32;
    fn SetDIBitsToDevice(
        dc: Handle,
        x: i32,
        y: i32,
        w: u32,
        h: u32,
        from_x: i32,
        from_y: i32,
        first: u32,
        lines: u32,
        pixels: *const u32,
        info: *const PictureInfo,
        colours: u32,
    ) -> i32;
}
#[link(name = "dwmapi")]
extern "system" {
    fn DwmSetWindowAttribute(window: Handle, attribute: u32, value: *const u32, size: u32) -> i32;
}
#[link(name = "kernel32")]
extern "system" {
    fn GetModuleHandleW(name: *const u16) -> Handle;
}

/// The size of the main monitor, in its own pixels (see app.manifest)
pub fn monitor() -> (u32, u32) {
    unsafe { (GetSystemMetrics(0) as u32, GetSystemMetrics(1) as u32) }
}

/// How often the main monitor shows a picture in a second; 0 if Windows does not say
pub fn refresh() -> u32 {
    unsafe {
        let dc = GetDC(null_mut());
        let rate = GetDeviceCaps(dc, 116); // VREFRESH, where 0 and 1 are "that of the hardware"
        ReleaseDC(null_mut(), dc);
        u32::try_from(rate).ok().filter(|rate| *rate > 1).unwrap_or(0)
    }
}

/// The loader's window: a game that somebody started, with or without this program
pub fn game_is_open() -> bool {
    // SAFETY: the name ends with a zero.
    unsafe { !FindWindowW(wide("DrLoaderWindow").as_ptr(), null()).is_null() }
}

enum Raw {
    /// In pixels of the window
    Move(Option<(i32, i32)>),
    Event(Event),
    Close,
}

thread_local! {
    /// What happened since the last picture. The procedure only writes it down.
    static QUEUE: RefCell<Vec<Raw>> = const { RefCell::new(Vec::new()) };
}

extern "system" fn procedure(window: Handle, message: u32, w: usize, l: isize) -> isize {
    let place = Raw::Move(Some((l as i16 as i32, (l >> 16) as i16 as i32)));
    let shift = || unsafe { GetKeyState(0x10) < 0 };
    let raw = match message {
        0x200 => {
            let mut track = Track { size: size_of::<Track>() as u32, flags: 2, window, hover: 0 };
            // SAFETY: the structure is right; it asks for the message when the mouse leaves.
            unsafe { TrackMouseEvent(&mut track) };
            place
        }
        0x2A3 => Raw::Move(None), // WM_MOUSELEAVE
        0x201 | 0x203 => {
            QUEUE.with_borrow_mut(|q| q.push(place));
            // SAFETY: our window. So that it hears of the button also when the mouse is outside.
            unsafe { SetCapture(window) };
            Raw::Event(Event::Down)
        }
        0x202 => {
            QUEUE.with_borrow_mut(|q| q.push(place));
            // SAFETY: no pointers
            unsafe { ReleaseCapture() };
            Raw::Event(Event::Up)
        }
        0x20A => Raw::Event(Event::Wheel((w >> 16) as i16 as f32 / 120.0)),
        0x100 => Raw::Event(Event::Key(w as u32, shift())),
        0x102 => match char::from_u32(w as u32) {
            Some(letter) => Raw::Event(Event::Char(letter)),
            None => return 0, // half of a character outside the first plane: not for names
        },
        0x10 => Raw::Close, // WM_CLOSE
        0x14 => return 1,   // WM_ERASEBKGND: the pictures cover everything
        // SAFETY: called by Windows with its own values.
        _ => return unsafe { DefWindowProcW(window, message, w, l) },
    };
    QUEUE.with_borrow_mut(|q| q.push(raw));
    0
}

/// Shows the window until the player starts the game (true) or closes it (false). `settings` gets what was chosen.
/// `in_use` tells whether a game or a server is running, which may have the saves open.
pub fn show(
    settings: &mut Settings,
    saves: &Saves,
    game: &Game,
    checks: Checks,
    in_use: &dyn Fn() -> bool,
) -> Result<bool, String> {
    // SAFETY: the strings and structures outlive the calls that read them, and end with a zero where they have to.
    unsafe {
        let mut work = [0i32; 4]; // the screen without the task bar
        SystemParametersInfoW(0x30, 0, work.as_mut_ptr() as *mut c_void, 0);
        let room = ((work[2] - work[0]) as f32, (work[3] - work[1]) as f32);
        let scale = (GetDpiForSystem() as f32 / 96.0).min(room.0 / WIDTH).min(room.1 / HEIGHT).max(0.5);
        let mut canvas = Canvas::new((WIDTH * scale) as i32, (HEIGHT * scale) as i32, scale);
        let (w, h) = (canvas.w, canvas.h);

        let (class, title) = (wide("LightkeeperWindow"), wide("Project Lightkeeper"));
        let instance = GetModuleHandleW(null());
        RegisterClassW(&Class {
            style: 0,
            procedure,
            class_extra: 0,
            window_extra: 0,
            instance,
            icon: null_mut(),
            cursor: LoadCursorW(null_mut(), 32512 as *const u16),
            background: null_mut(),
            menu: null(),
            name: class.as_ptr(),
        });
        let (x, y) = (work[0] + (room.0 as i32 - w) / 2, work[1] + (room.1 as i32 - h) / 2);
        let style = 0x800A_0000; // no edge of its own, but the menu of the system and minimising from the task bar
        let window =
            CreateWindowExW(0, class.as_ptr(), title.as_ptr(), style, x, y, w, h, null_mut(), null_mut(), instance, null());
        if window.is_null() {
            return Err(format!("The window could not be opened: {}", io::Error::last_os_error()));
        }
        DwmSetWindowAttribute(window, 33, &2, 4); // round corners, where Windows has them
        let icon = icon();
        SendMessageW(window, 0x80, 0, icon as isize); // WM_SETICON: small and big
        SendMessageW(window, 0x80, 1, icon as isize);

        let mut ui = Ui::new(settings.clone(), saves, game, checks, monitor(), system_is_spanish(), in_use);
        let info = PictureInfo { size: 40, w, h: -h, planes: 1, bits: 32, rest: [0; 6] };
        let start = Instant::now();
        let mut last = 0.0;
        let mut shown = false;
        let mut smooth_until = 2.0; // the opening
        let play = loop {
            let mut m = Message { window: null_mut(), message: 0, w: 0, l: 0, time: 0, point: [0; 2], private: 0 };
            while PeekMessageW(&mut m, null_mut(), 0, 0, 1) != 0 {
                TranslateMessage(&m);
                DispatchMessageW(&m);
            }
            let raw = QUEUE.take();
            if raw.iter().any(|r| matches!(r, Raw::Close)) {
                break false;
            }
            let events: Vec<Event> = raw
                .into_iter()
                .filter_map(|r| match r {
                    Raw::Move(at) => Some(Event::Move(at.map(|(x, y)| (x as f32 / scale, y as f32 / scale)))),
                    Raw::Event(e) => Some(e),
                    Raw::Close => None,
                })
                .collect();
            let hidden = shown && IsIconic(window) != 0;
            let time = start.elapsed().as_secs_f32();
            if !events.is_empty() {
                smooth_until = time + 1.0;
            }
            if !hidden || !events.is_empty() {
                let Actions { play, close, minimise, drag, choose } = ui.draw(&mut canvas, &events, time, time - last);
                last = time;
                let dc = GetDC(window);
                SetDIBitsToDevice(dc, 0, 0, w as u32, h as u32, 0, 0, 0, h as u32, canvas.pixels().as_ptr(), &info, 0);
                ReleaseDC(window, dc);
                if !shown {
                    ShowWindow(window, 5);
                    SetForegroundWindow(window);
                    shown = true;
                }
                if play || close {
                    break play;
                }
                if minimise {
                    ShowWindow(window, 6);
                }
                if let Some(part) = choose {
                    let title = ui.title(part);
                    // It waits here until the player has chosen
                    let path = match part {
                        Part::Apk => pick(window, title, Some(("APK", "*.apk"))),
                        Part::Data => pick(window, title, None),
                    };
                    QUEUE.take(); // what happened under it
                    if let Some(path) = path {
                        ui.chosen(part, path);
                    }
                }
                if drag {
                    // Windows moves the window from here on, until the button goes up
                    ReleaseCapture();
                    SendMessageW(window, 0xA1, 2, 0);
                    QUEUE.with_borrow_mut(|q| q.push(Raw::Event(Event::Up)));
                }
            }
            // Smooth while something happens, calmer after that, slow behind other windows, asleep when minimised
            let wait = match () {
                _ if hidden => 500,
                _ if GetForegroundWindow() != window => 100,
                _ if time < smooth_until => 10,
                _ => 28,
            };
            MsgWaitForMultipleObjects(0, null(), 0, wait, 0x4FF);
        };
        *settings = ui.settings.clone();
        DestroyWindow(window);
        DestroyIcon(icon);
        Ok(play)
    }
}

/// The mark on a dark tile, for the task bar
fn icon() -> Handle {
    let mut c = Canvas::new(64, 64, 1.0);
    c.pixels().fill(0xFF0C_172C);
    mark(&mut c, (32.0, 32.0), 29.0, 0xFFF0_F3F8);
    c.icon()
}
