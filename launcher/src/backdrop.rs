//! Behind everything: a field of dots with slow lights in it. The mouse brushes the dots aside, and a click makes a ring
//! that runs through them. The look is that of the launcher of Project Solstice, in the colours of our banner.
use crate::canvas::{blend, Canvas};

const STEP: f32 = 5.0;
const RING_TIME: f32 = 0.8;
/// The order in which the dots of each 4 x 4 square go out where the light ends
const ORDER: [[f32; 4]; 4] = [[0.0, 8.0, 2.0, 10.0], [12.0, 4.0, 14.0, 6.0], [3.0, 11.0, 1.0, 9.0], [15.0, 7.0, 13.0, 5.0]];

#[derive(Default)]
pub struct Backdrop {
    moved: Vec<(f32, f32)>,
    mouse: Option<(f32, f32)>,
    rings: Vec<((f32, f32), f32)>,
}

impl Backdrop {
    /// `time` since the start and `step` since the last picture, in seconds
    pub fn draw(&mut self, canvas: &mut Canvas, time: f32, step: f32, mouse: Option<(f32, f32)>, click: bool) {
        let s = canvas.scale;
        let (width, height) = (canvas.w as f32 / s, canvas.h as f32 / s);
        let (columns, rows) = ((width / STEP).ceil() as usize, (height / STEP).ceil() as usize);
        self.moved.resize(columns * rows, (0.0, 0.0));
        self.rings.iter_mut().for_each(|r| r.1 += step / RING_TIME);
        self.rings.retain(|r| r.1 < 1.0);
        if let (true, Some(m)) = (click, mouse) {
            self.rings.push((m, 0.0));
        }
        // The way of the mouse since the last picture
        let way = match (self.mouse, mouse) {
            (Some(a), Some(b)) if a != b && step < 0.15 => Some((a, (b.0 - a.0, b.1 - a.1))),
            _ => None,
        };
        self.mouse = mouse;
        let calm = (-6.0 * step).exp();

        let (w, h) = (canvas.w, canvas.h);
        let pixels = canvas.pixels();
        pixels.fill(0xFF05_0810);
        let t = time * 0.42;
        let drift = 65.0 * t.sin();
        let sway: Vec<f32> = (0..columns).map(|n| 50.0 * (n as f32 * STEP * 0.011 - t).sin()).collect();
        for row in 0..rows {
            let y = row as f32 * STEP;
            let shift = 78.0 * (y * 0.012 + t).sin();
            for column in 0..columns {
                let x = column as f32 * STEP;
                let (u, v) = (x + shift, y + sway[column]);
                let light = |cx: f32, cy: f32, rx: f32, ry: f32| {
                    let (a, b) = ((u - cx) / rx, (v - cy) / ry);
                    (1.0 - a * a - b * b).max(0.0).powi(2)
                };
                let white = light(95.0 + drift, -20.0, 590.0, 320.0) + light(width - 40.0, 455.0 + drift, 510.0, 380.0);
                let blue = light(width - 205.0, 75.0 + drift, 615.0, 450.0) + light(150.0, height - 110.0, 550.0, 310.0);
                let power = (white + blue).min(1.0);
                let size = power - ORDER[row % 4][column % 4] * 0.031;
                let moved = &mut self.moved[row * columns + column];
                if size <= 0.025 {
                    *moved = (0.0, 0.0);
                    continue;
                }
                *moved = (moved.0 * calm, moved.1 * calm);
                if let Some((from, d)) = way {
                    let length = d.0.hypot(d.1);
                    let at = (((x - from.0) * d.0 + (y - from.1) * d.1) / (length * length)).clamp(0.0, 1.0);
                    let away = (x - from.0 - at * d.0).hypot(y - from.1 - at * d.1);
                    let near = (1.0 - (away / 42.0).powi(2)).max(0.0).powi(2) * (1.0 - (-length / 18.0).exp());
                    let grain = 0.65 + ((row * 131 + column * 313) % 97) as f32 / 230.0;
                    moved.0 += (3.6 * grain * d.0 / length - moved.0) * near;
                    moved.1 += (3.6 * grain * d.1 / length - moved.1) * near;
                }
                let (mut px, mut py, mut flash) = (x + moved.0, y + moved.1, 0.0f32);
                for (centre, age) in &self.rings {
                    let (dx, dy) = (x - centre.0, y - centre.1);
                    let far = dx.hypot(dy);
                    let wave = (1.0 - ((far - 255.0 * age) / 43.0).powi(2)).max(0.0).powi(2) * (1.0 - age);
                    px += 5.0 * wave * dx / far.max(5.0);
                    py += 5.0 * wave * dy / far.max(5.0);
                    flash = flash.max(wave);
                }
                let part = |base: f32, w: f32, b: f32| ((base + w * white + b * blue + 40.0 * flash).min(255.0)) as u32;
                let ink = part(16.0, 96.0, 24.0) << 16 | part(26.0, 118.0, 56.0) << 8 | part(50.0, 150.0, 118.0);
                let half = (0.65 + 1.55 * size + 0.7 * flash) * s;
                dot(pixels, w, h, (px * s, py * s), half, ink, 0.19 + 0.57 * power + 0.24 * flash);
            }
        }
        // Calm behind the bars at the top
        for (n, line) in pixels.chunks_exact_mut(w as usize).take((125.0 * s) as usize).enumerate() {
            let a = 0.76 * (1.0 - n as f32 / (125.0 * s));
            line.iter_mut().for_each(|p| *p = blend(*p, 0xFF05_0810, a));
        }
    }
}

/// A square with smooth edges
fn dot(pixels: &mut [u32], w: i32, h: i32, (x, y): (f32, f32), half: f32, ink: u32, strength: f32) {
    let cover = |from: f32, to: f32, n: i32| (to.min(n as f32 + 1.0) - from.max(n as f32)).clamp(0.0, 1.0);
    for py in ((y - half).floor() as i32).max(0)..((y + half).ceil() as i32).min(h) {
        let cy = cover(y - half, y + half, py) * strength;
        for px in ((x - half).floor() as i32).max(0)..((x + half).ceil() as i32).min(w) {
            let p = &mut pixels[(py * w + px) as usize];
            *p = blend(*p, ink, cy * cover(x - half, x + half, px));
        }
    }
}

/// How long the opening covers the window, in seconds
pub const OPENING: f32 = 1.5;

/// The window opens as a blue disc with the mark, which closes on the middle
pub fn opening(canvas: &mut Canvas, age: f32, logo: impl FnOnce(&mut Canvas, f32)) {
    let part = ((OPENING - age) / 0.45).clamp(0.0, 1.0);
    if part <= 0.0 {
        return;
    }
    let s = canvas.scale;
    let (w, h) = (canvas.w as f32, canvas.h as f32);
    let radius = w.hypot(h) * 0.51 * part * part * (3.0 - 2.0 * part);
    let across = canvas.w as usize;
    let dots = (STEP * s).max(2.0);
    for (y, line) in canvas.pixels().chunks_exact_mut(across).enumerate() {
        let dy = y as f32 - h / 2.0;
        let half = (radius * radius - dy * dy).max(0.0).sqrt();
        let row = y as f32 % dots < dots * 0.45;
        for (x, p) in line.iter_mut().enumerate() {
            let inside = half - (x as f32 - w / 2.0).abs();
            if inside > 0.0 {
                let c = if row && x as f32 % dots < dots * 0.45 { 0xFF25_3E70 } else { 0xFF1A_2D55 };
                *p = blend(*p, c, inside);
            }
        }
    }
    let size = (radius / s * 0.46).min(h / s * 0.17 * (age * 1.2).min(1.0));
    logo(canvas, size);
}
