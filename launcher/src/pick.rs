//! The window of Windows to choose a file or a folder (IFileOpenDialog), called through its table of functions.
use crate::win::{wide, Handle};
use std::ffi::c_void;
use std::path::PathBuf;
use std::ptr::{null, null_mut};

#[repr(C)]
struct Guid(u32, u16, u16, [u8; 8]);
const DIALOG: Guid = Guid(0xDC1C_5A9C, 0xE88A, 0x4DDE, [0xA5, 0xA1, 0x60, 0xF8, 0x2A, 0x20, 0xAE, 0xF7]);
const OPEN_DIALOG: Guid = Guid(0xD57C_7288, 0xD4AD, 0x4768, [0xBE, 0x02, 0x9D, 0x96, 0x95, 0x32, 0xD9, 0x60]);

#[link(name = "ole32")]
extern "system" {
    fn CoInitializeEx(reserved: *const c_void, how: u32) -> i32;
    fn CoCreateInstance(class: *const Guid, outer: *const c_void, context: u32, kind: *const Guid, made: *mut Handle) -> i32;
    fn CoTaskMemFree(memory: *const c_void);
}

/// Calls function number `$n` of an object
macro_rules! call {
    ($object:expr, $n:literal $(, $value:expr => $type:ty)*) => {{
        let table = *($object as *const *const *const c_void);
        let function: extern "system" fn(Handle $(, $type)*) -> i32 = std::mem::transmute(*table.add($n));
        function($object $(, $value)*)
    }};
}

/// None if the player closes it. `kinds`: a name and a pattern for files; without them it is for folders.
pub fn pick(owner: Handle, title: &str, kinds: Option<(&str, &str)>) -> Option<PathBuf> {
    // SAFETY: the numbers are those of shobjidl_core.h; strings end with a zero and outlive the calls.
    unsafe {
        CoInitializeEx(null(), 2); // fine if it was done before
        let mut dialog = null_mut();
        if CoCreateInstance(&DIALOG, null(), 1, &OPEN_DIALOG, &mut dialog) < 0 {
            return None;
        }
        let title = wide(title);
        call!(dialog, 17, title.as_ptr() => *const u16); // SetTitle
        let mut options = 0u32;
        call!(dialog, 10, &mut options => *mut u32); // GetOptions
        options |= 0x40 | 0x8; // only the file system; leave the current folder as it is
        if let Some((name, pattern)) = kinds {
            let (name, pattern) = (wide(name), wide(pattern));
            let list = [name.as_ptr(), pattern.as_ptr()];
            call!(dialog, 4, 1 => u32, list.as_ptr() => *const *const u16); // SetFileTypes
        } else {
            options |= 0x20; // folders
        }
        call!(dialog, 9, options => u32); // SetOptions
        let mut path = None;
        if call!(dialog, 3, owner => Handle) == 0 {
            let (mut item, mut text) = (null_mut(), null_mut::<u16>());
            if call!(dialog, 20, &mut item => *mut Handle) == 0 {
                // GetDisplayName: the path
                if call!(item, 5, 0x8005_8000 => u32, &mut text => *mut *mut u16) == 0 {
                    let length = (0..).take_while(|n| *text.add(*n) != 0).count();
                    path = Some(PathBuf::from(String::from_utf16_lossy(std::slice::from_raw_parts(text, length))));
                    CoTaskMemFree(text as *const c_void);
                }
                call!(item, 2); // Release
            }
        }
        call!(dialog, 2);
        path
    }
}
