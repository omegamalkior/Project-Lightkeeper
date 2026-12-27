//! A picture in memory to draw on: shapes and text by GDI+, which every Windows has, and single dots by ourselves.
//! Places and sizes are in units of the design; the canvas scales them to the screen.
use crate::win::{wide, Handle};
use std::collections::HashMap;
use std::ptr::{null, null_mut};

/// 0xAARRGGBB
pub type Colour = u32;

pub fn alpha(c: Colour, a: f32) -> Colour {
    (c & 0xFF_FFFF) | ((a.clamp(0.0, 1.0) * 255.0) as u32) << 24
}

/// The layout is that of RectF in GDI+
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Rect {
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
}

pub fn rect(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect { x, y, w, h }
}

impl Rect {
    pub fn has(&self, (x, y): (f32, f32)) -> bool {
        x >= self.x && x < self.x + self.w && y >= self.y && y < self.y + self.h
    }
    pub fn right(&self) -> f32 {
        self.x + self.w
    }
    pub fn bottom(&self) -> f32 {
        self.y + self.h
    }
    pub fn centre(&self) -> (f32, f32) {
        (self.x + self.w / 2.0, self.y + self.h / 2.0)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
pub enum Font {
    Body,
    Strong,
    Bold,
}

#[repr(C)]
struct Startup {
    version: u32,
    callback: Handle,
    no_thread: i32,
    no_codecs: i32,
}

#[link(name = "gdiplus")]
extern "system" {
    fn GdiplusStartup(token: *mut usize, input: *const Startup, output: Handle) -> i32;
    fn GdipCreateBitmapFromScan0(w: i32, h: i32, stride: i32, format: i32, pixels: *mut u8, bitmap: *mut Handle) -> i32;
    fn GdipCreateBitmapFromStream(stream: Handle, bitmap: *mut Handle) -> i32;
    fn GdipCreateHICONFromBitmap(bitmap: Handle, icon: *mut Handle) -> i32;
    fn GdipDisposeImage(image: Handle) -> i32;
    fn GdipGetImageGraphicsContext(image: Handle, graphics: *mut Handle) -> i32;
    fn GdipDeleteGraphics(graphics: Handle) -> i32;
    fn GdipFlush(graphics: Handle, wait: i32) -> i32;
    fn GdipSetSmoothingMode(graphics: Handle, mode: i32) -> i32;
    fn GdipSetPixelOffsetMode(graphics: Handle, mode: i32) -> i32;
    fn GdipSetInterpolationMode(graphics: Handle, mode: i32) -> i32;
    fn GdipSetTextRenderingHint(graphics: Handle, hint: i32) -> i32;
    fn GdipSetClipRect(graphics: Handle, x: f32, y: f32, w: f32, h: f32, mode: i32) -> i32;
    fn GdipResetClip(graphics: Handle) -> i32;
    fn GdipCreateSolidFill(colour: u32, brush: *mut Handle) -> i32;
    fn GdipDeleteBrush(brush: Handle) -> i32;
    fn GdipCreatePen1(colour: u32, width: f32, unit: i32, pen: *mut Handle) -> i32;
    fn GdipDeletePen(pen: Handle) -> i32;
    fn GdipCreatePath(mode: i32, path: *mut Handle) -> i32;
    fn GdipDeletePath(path: Handle) -> i32;
    fn GdipAddPathArc(path: Handle, x: f32, y: f32, w: f32, h: f32, start: f32, sweep: f32) -> i32;
    fn GdipAddPathLine2(path: Handle, points: *const [f32; 2], count: i32) -> i32;
    fn GdipClosePathFigure(path: Handle) -> i32;
    fn GdipFillPath(graphics: Handle, brush: Handle, path: Handle) -> i32;
    fn GdipDrawPath(graphics: Handle, pen: Handle, path: Handle) -> i32;
    fn GdipFillRectangle(graphics: Handle, brush: Handle, x: f32, y: f32, w: f32, h: f32) -> i32;
    fn GdipDrawImageRect(graphics: Handle, image: Handle, x: f32, y: f32, w: f32, h: f32) -> i32;
    fn GdipCreateFontFamilyFromName(name: *const u16, collection: Handle, family: *mut Handle) -> i32;
    fn GdipCreateFont(family: Handle, size: f32, style: i32, unit: i32, font: *mut Handle) -> i32;
    fn GdipStringFormatGetGenericTypographic(format: *mut Handle) -> i32;
    fn GdipCloneStringFormat(format: Handle, new: *mut Handle) -> i32;
    fn GdipSetStringFormatFlags(format: Handle, flags: i32) -> i32;
    fn GdipSetStringFormatTrimming(format: Handle, trimming: i32) -> i32;
    fn GdipDrawString(
        graphics: Handle,
        text: *const u16,
        length: i32,
        font: Handle,
        place: *const Rect,
        format: Handle,
        brush: Handle,
    ) -> i32;
    fn GdipMeasureString(
        graphics: Handle,
        text: *const u16,
        length: i32,
        font: Handle,
        place: *const Rect,
        format: Handle,
        size: *mut Rect,
        characters: *mut i32,
        lines: *mut i32,
    ) -> i32;
}
#[link(name = "shlwapi")]
extern "system" {
    fn SHCreateMemStream(data: *const u8, size: u32) -> Handle;
}

const OPAQUE: i32 = 0x0002_2009; // PixelFormat32bppRGB
const SEE_THROUGH: i32 = 0x000E_200B; // PixelFormat32bppPARGB

pub struct Canvas {
    pub scale: f32,
    pub w: i32,
    pub h: i32,
    /// GDI+ draws in it too, so it is only reached through `pixels`
    pixels: *mut [u32],
    bitmap: Handle,
    graphics: Handle,
    format: Handle,
    fonts: HashMap<(Font, u32), Handle>,
}

/// The settings that all drawing here wants
unsafe fn graphics_of(bitmap: Handle) -> Handle {
    let mut g = null_mut();
    GdipGetImageGraphicsContext(bitmap, &mut g);
    GdipSetSmoothingMode(g, 4); // smooth edges
    GdipSetPixelOffsetMode(g, 4); // a pixel is a square, not a point
    GdipSetInterpolationMode(g, 7); // the best one for pictures
    GdipSetTextRenderingHint(g, 4); // smooth letters, without coloured edges
    g
}

impl Canvas {
    /// `w` and `h` in pixels
    pub fn new(w: i32, h: i32, scale: f32) -> Canvas {
        let pixels = Box::into_raw(vec![0u32; (w * h) as usize].into_boxed_slice());
        let (mut token, mut bitmap, mut generic, mut format) = (0, null_mut(), null_mut(), null_mut());
        // SAFETY: GDI+ is started before anything else and stays until the program ends. The pixels live as long as the
        // bitmap that uses them (see drop).
        unsafe {
            GdiplusStartup(&mut token, &Startup { version: 1, callback: null_mut(), no_thread: 0, no_codecs: 0 }, null_mut());
            GdipCreateBitmapFromScan0(w, h, w * 4, OPAQUE, pixels as *mut u8, &mut bitmap);
            GdipStringFormatGetGenericTypographic(&mut generic);
            GdipCloneStringFormat(generic, &mut format);
            GdipSetStringFormatFlags(format, 0x1800); // one line; spaces at the end count
            GdipSetStringFormatTrimming(format, 3); // "..." where it does not fit
            Canvas { scale, w, h, pixels, bitmap, graphics: graphics_of(bitmap), format, fonts: HashMap::new() }
        }
    }

    pub fn pixels(&mut self) -> &mut [u32] {
        // SAFETY: GDI+ has finished, and it only draws in calls that need `self`.
        unsafe {
            GdipFlush(self.graphics, 1);
            &mut *self.pixels
        }
    }

    pub fn fill(&mut self, r: Rect, c: Colour) {
        let s = self.scale;
        self.with_brush(c, |g, b| unsafe {
            GdipFillRectangle(g, b, r.x * s, r.y * s, r.w * s, r.h * s);
        });
    }

    pub fn round(&mut self, r: Rect, radius: f32, c: Colour) {
        let path = self.round_path(r, radius);
        self.fill_path(path, c);
    }

    /// The outline, one unit wide
    pub fn frame(&mut self, r: Rect, radius: f32, c: Colour) {
        let path = self.round_path(rect(r.x + 0.5, r.y + 0.5, r.w - 1.0, r.h - 1.0), radius);
        self.draw_path(path, 1.0, c);
    }

    pub fn circle(&mut self, (x, y): (f32, f32), radius: f32, c: Colour) {
        self.round(rect(x - radius, y - radius, radius * 2.0, radius * 2.0), radius, c);
    }

    pub fn polygon(&mut self, points: &[(f32, f32)], c: Colour) {
        let path = self.lines_path(points);
        self.fill_path(path, c);
    }

    pub fn line(&mut self, points: &[(f32, f32)], width: f32, c: Colour) {
        let path = self.lines_path(points);
        self.draw_path(path, width, c);
    }

    /// Angles in degrees, clockwise from the right
    pub fn arc(&mut self, (x, y): (f32, f32), radius: f32, start: f32, sweep: f32, width: f32, c: Colour) {
        let s = self.scale;
        let mut path = null_mut();
        // SAFETY: draw_path deletes the path.
        unsafe {
            GdipCreatePath(0, &mut path);
            GdipAddPathArc(path, (x - radius) * s, (y - radius) * s, radius * 2.0 * s, radius * 2.0 * s, start, sweep);
        }
        self.draw_path(path, width, c);
    }

    pub fn text(&mut self, font: Font, size: f32, x: f32, y: f32, c: Colour, text: &str) {
        self.text_in(font, size, rect(x, y, 4000.0, size * 1.6), c, text);
    }

    /// Ends in "..." if it is wider than `r`
    pub fn text_in(&mut self, font: Font, size: f32, r: Rect, c: Colour, text: &str) {
        let (font, format, s, text) = (self.font(font, size), self.format, self.scale, wide(text));
        let place = rect(r.x * s, r.y * s, r.w * s, r.h * s);
        self.with_brush(c, |g, b| unsafe {
            GdipDrawString(g, text.as_ptr(), -1, font, &place, format, b);
        });
    }

    pub fn width(&mut self, font: Font, size: f32, text: &str) -> f32 {
        let (font, text) = (self.font(font, size), wide(text));
        let (place, mut out) = (rect(0.0, 0.0, 100_000.0, 1000.0), Rect::default());
        // SAFETY: the text ends with a zero, and the last two results may be left out.
        unsafe {
            GdipMeasureString(self.graphics, text.as_ptr(), -1, font, &place, self.format, &mut out, null_mut(), null_mut());
        }
        out.w / self.scale
    }

    /// Text with space between the letters. Gives its width; `None` only measures.
    pub fn spaced(&mut self, font: Font, size: f32, at: Option<(f32, f32)>, space: f32, c: Colour, text: &str) -> f32 {
        let mut done = 0.0;
        for letter in text.chars() {
            let letter = letter.to_string();
            if let Some((x, y)) = at {
                self.text(font, size, x + done, y, c, &letter);
            }
            done += self.width(font, size, &letter) + space;
        }
        done - space
    }

    pub fn clip(&mut self, r: Option<Rect>) {
        let s = self.scale;
        // SAFETY: our own graphics
        unsafe {
            match r {
                Some(r) => GdipSetClipRect(self.graphics, r.x * s, r.y * s, r.w * s, r.h * s, 0),
                None => GdipResetClip(self.graphics),
            };
        }
    }

    pub fn image(&mut self, image: &Image, x: f32, y: f32) {
        let s = self.scale;
        // SAFETY: both are ours. The picture has the size of the screen already.
        unsafe { GdipDrawImageRect(self.graphics, image.0, (x * s).round(), (y * s).round(), image.1 as f32, image.2 as f32) };
    }

    /// What is drawn now, as an icon for a window
    pub fn icon(&self) -> Handle {
        let mut icon = null_mut();
        // SAFETY: our own bitmap
        unsafe {
            GdipFlush(self.graphics, 1);
            GdipCreateHICONFromBitmap(self.bitmap, &mut icon);
        }
        icon
    }

    fn with_brush(&mut self, c: Colour, draw: impl FnOnce(Handle, Handle)) {
        let mut brush = null_mut();
        // SAFETY: the brush lives during the call.
        unsafe {
            GdipCreateSolidFill(c, &mut brush);
            draw(self.graphics, brush);
            GdipDeleteBrush(brush);
        }
    }

    fn fill_path(&mut self, path: Handle, c: Colour) {
        self.with_brush(c, |g, b| unsafe {
            GdipFillPath(g, b, path);
        });
        // SAFETY: made by one of the functions below, and used once
        unsafe { GdipDeletePath(path) };
    }

    fn draw_path(&mut self, path: Handle, width: f32, c: Colour) {
        let mut pen = null_mut();
        // SAFETY: as above
        unsafe {
            GdipCreatePen1(c, width * self.scale, 2, &mut pen);
            GdipDrawPath(self.graphics, pen, path);
            GdipDeletePen(pen);
            GdipDeletePath(path);
        }
    }

    fn lines_path(&self, points: &[(f32, f32)]) -> Handle {
        let points: Vec<_> = points.iter().map(|p| [p.0 * self.scale, p.1 * self.scale]).collect();
        let mut path = null_mut();
        // SAFETY: two f32 have the layout of PointF; the count is right.
        unsafe {
            GdipCreatePath(0, &mut path);
            GdipAddPathLine2(path, points.as_ptr(), points.len() as i32);
        }
        path
    }

    fn round_path(&self, r: Rect, radius: f32) -> Handle {
        let s = self.scale;
        let d = (radius * 2.0).min(r.w).min(r.h).max(0.02) * s;
        let (x, y, right, bottom) = (r.x * s, r.y * s, r.right() * s - d, r.bottom() * s - d);
        let mut path = null_mut();
        // SAFETY: only numbers
        unsafe {
            GdipCreatePath(0, &mut path);
            for (x, y, start) in [(x, y, 180.0), (right, y, 270.0), (right, bottom, 0.0), (x, bottom, 90.0)] {
                GdipAddPathArc(path, x, y, d, d, start, 90.0);
            }
            GdipClosePathFigure(path);
        }
        path
    }

    fn font(&mut self, font: Font, size: f32) -> Handle {
        let size = size * self.scale;
        *self.fonts.entry((font, size.to_bits())).or_insert_with(|| {
            let (name, style) = match font {
                Font::Body => ("Segoe UI", 0),
                Font::Strong => ("Segoe UI Semibold", 0),
                Font::Bold => ("Segoe UI", 1),
            };
            let (mut family, mut handle) = (null_mut(), null_mut());
            // SAFETY: the names end with a zero. Arial is there if Segoe is not.
            unsafe {
                if GdipCreateFontFamilyFromName(wide(name).as_ptr(), null_mut(), &mut family) != 0 {
                    GdipCreateFontFamilyFromName(wide("Arial").as_ptr(), null_mut(), &mut family);
                }
                GdipCreateFont(family, size, style, 2, &mut handle);
            }
            handle
        })
    }
}

impl Drop for Canvas {
    fn drop(&mut self) {
        // SAFETY: nothing uses them any more; the pixels go last.
        unsafe {
            GdipDeleteGraphics(self.graphics);
            GdipDisposeImage(self.bitmap);
            drop(Box::from_raw(self.pixels));
        }
    }
}

/// A picture with transparency, at the size it is drawn with: handle, width, height
pub struct Image(Handle, i32, i32);

impl Image {
    pub fn png(data: &'static [u8], w: f32, h: f32, scale: f32) -> Image {
        let (w, h) = ((w * scale) as i32, (h * scale) as i32);
        let (mut whole, mut small) = (null_mut(), null_mut());
        // SAFETY: the stream copies the data; GDI+ makes and frees its own pixels.
        unsafe {
            GdipCreateBitmapFromStream(SHCreateMemStream(data.as_ptr(), data.len() as u32), &mut whole);
            GdipCreateBitmapFromScan0(w, h, 0, SEE_THROUGH, null::<u8>() as *mut u8, &mut small);
            let g = graphics_of(small);
            GdipDrawImageRect(g, whole, 0.0, 0.0, w as f32, h as f32);
            GdipDeleteGraphics(g);
            GdipDisposeImage(whole);
        }
        Image(small, w, h)
    }
}

/// Lays `c` with the strength `a` (0 to 1) over the pixel `under`
pub fn blend(under: u32, c: Colour, a: f32) -> u32 {
    let a = (a.clamp(0.0, 1.0) * 256.0) as u32;
    let mix = |mask: u32| ((under & mask) as u64 * (256 - a) as u64 + (c & mask) as u64 * a as u64) as u32 >> 8 & mask;
    // red and blue have room between them; green is alone
    (mix(0xFF) | mix(0xFF00) | (((under >> 16 & 0xFF) * (256 - a) + (c >> 16 & 0xFF) * a) >> 8 & 0xFF) << 16) | 0xFF00_0000
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn colours_mix() {
        assert_eq!(blend(0xFF10_2030, 0xFFF0_E0D0, 0.0), 0xFF10_2030);
        assert_eq!(blend(0xFF10_2030, 0xFFF0_E0D0, 1.0), 0xFFF0_E0D0);
        assert_eq!(blend(0xFF00_0000, 0xFFFF_FFFF, 0.5), 0xFF7F_7F7F);
    }

    #[test]
    fn shapes_land_where_they_should() {
        let mut c = Canvas::new(40, 40, 2.0);
        c.fill(rect(5.0, 5.0, 10.0, 10.0), 0xFF11_2233);
        let p = c.pixels();
        assert_eq!((p[20 * 40 + 20] & 0xFF_FFFF, p[20 * 40 + 9], p[31 * 40 + 20]), (0x11_2233, 0, 0));
        assert!(c.width(Font::Body, 15.0, "mmmm") > c.width(Font::Body, 15.0, "ii"));
    }
}
