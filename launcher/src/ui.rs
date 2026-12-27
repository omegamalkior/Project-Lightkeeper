//! What the window shows and what its buttons do. The design (the bar with the pages, the panels, the corners of the
//! buttons, the field of dots) is that of the launcher of Project Solstice, in the colours of our banner: black, blue and
//! white. It knows nothing of Windows: it gets events and draws on a canvas, so the tests can use it without a window.
use crate::backdrop::{opening, Backdrop, OPENING};
use crate::canvas::{alpha, rect, Canvas, Colour, Font, Image, Rect};
use crate::game::{Game, Problem, Task};
use crate::saves::{valid_name, Backup, Save, Saves, State};
use crate::settings::{has_quality, Settings, FSR3_LIMIT, LANGUAGES, QUALITIES, UPSCALERS};
use std::io;
use std::path::PathBuf;

pub const WIDTH: f32 = 1120.0;
pub const HEIGHT: f32 = 680.0;

const TEXT: Colour = 0xFFF0_F3F8;
const MUTED: Colour = 0xFFA3_B0C6;
const WINDOW: Colour = 0xFF05_0810;
const CONTROL: Colour = 0xFF15_223D;
const HOVER: Colour = 0xFF25_3758;
const BORDER: Colour = 0xFF1E_2D4B;
const BLUE: Colour = 0xFF6F_9BEA;
const WHITE: Colour = 0xFFFF_FFFF;
const INK: Colour = 0xFF0A_1327;

const TITLE_BAR: f32 = 44.0;
const PANEL: Rect = Rect { x: 10.0, y: 98.0, w: WIDTH - 20.0, h: HEIGHT - 105.0 };
const LIST: Rect = Rect { x: 38.0, y: 164.0, w: 1044.0, h: 500.0 };
const ROW: f32 = 58.0;

pub const SIZES: [(u32, u32); 8] =
    [(1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1080), (2560, 1440), (3440, 1440), (3840, 2160)];

/// The sizes to choose from: those that fit on the monitor as a window, or with `any` also the larger ones, but none that
/// is wider in shape than the monitor. And the chosen one, whatever it is.
fn sizes(monitor: (u32, u32), chosen: (u32, u32), any: bool) -> Vec<(u32, u32)> {
    let shape = |s: (u32, u32)| s.0 as f32 / s.1 as f32;
    let fits = |s: &(u32, u32)| s.0 < monitor.0 && s.1 < monitor.1 || any && shape(*s) < shape(monitor) * 1.01;
    let mut list: Vec<_> = SIZES.into_iter().filter(fits).chain([chosen]).collect();
    list.sort();
    list.dedup();
    list
}

fn size_name(size: (u32, u32)) -> String {
    let name = match size {
        (2560, 1440) => "  ·  2K",
        (3840, 2160) => "  ·  4K",
        _ => "",
    };
    format!("{} x {}{name}", size.0, size.1)
}

#[derive(Clone, Copy, Debug)]
pub enum Event {
    /// The mouse, in units of the design, or None when it leaves
    Move(Option<(f32, f32)>),
    Down,
    Up,
    /// In notches, upwards positive
    Wheel(f32),
    Char(char),
    /// A virtual key of Windows, and whether Shift is down
    Key(u32, bool),
}

/// What the window has to do after a picture
#[derive(Default, Debug, PartialEq)]
pub struct Actions {
    /// Ask for this part of the game, and give it to `chosen`
    pub choose: Option<Part>,
    pub play: bool,
    pub close: bool,
    pub minimise: bool,
    pub drag: bool,
}

/// The parts of the player's copy of the game
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Part {
    Apk,
    Data,
}

/// What else is needed to play, and whether it is there
pub struct Checks {
    pub loader: bool,
    pub python: bool,
    /// The values of `--upscale` that the loader knows
    pub upscalers: Vec<String>,
    /// The loader has `--draw-size`: the game can draw at another size than that of the window
    pub draw_size: bool,
    /// The loader has `--frame-generation`
    pub frame_generation: bool,
    /// Of the monitor, in Hz; 0 if not known
    pub refresh: u32,
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Page {
    Play,
    Saves,
    Graphics,
    Settings,
}

enum Dialog {
    Delete(String),
    Restore(usize),
    Note(String),
}

#[derive(Clone, Copy)]
enum Icon {
    Play,
    Saves,
    Graphics,
    Settings,
    Chevron,
}

pub struct Ui<'a> {
    pub settings: Settings,
    pub page: Page,
    /// Windows is in Spanish
    system_spanish: bool,
    monitor: (u32, u32),
    checks: Checks,
    game: &'a Game,
    /// Is there an APK, and a data folder?
    parts: (bool, bool),
    /// The APK is being copied
    task: Option<Task>,
    saves: &'a Saves,
    in_use: &'a dyn Fn() -> bool,
    list: Vec<Save>,
    backups: Vec<Backup>,
    dialog: Option<Dialog>,
    /// The list of upscalers is open, under this field
    upscaler_list: Option<Rect>,
    /// The name for a new save, while it is written
    name: String,
    typing: bool,
    scroll: f32,
    backdrop: Backdrop,
    wordmark: Option<Image>,
    time: f32,
    skip_opening: bool,
    // The events of this picture
    mouse: Option<(f32, f32)>,
    down: bool,
    up: bool,
    enter: bool,
    /// The button that the mouse went down on
    held: Option<String>,
    /// The button that the Tab key is at
    focus: Option<String>,
    /// All buttons that can be pressed in this picture
    buttons: Vec<(String, Rect)>,
    clip: Option<Rect>,
    /// A dialog is open: what is under it does nothing
    covered: bool,
}

impl<'a> Ui<'a> {
    pub fn new(
        settings: Settings,
        saves: &'a Saves,
        game: &'a Game,
        checks: Checks,
        monitor: (u32, u32),
        system_spanish: bool,
        in_use: &'a dyn Fn() -> bool,
    ) -> Ui<'a> {
        let mut ui = Ui {
            settings,
            page: Page::Play,
            system_spanish,
            monitor,
            checks,
            game,
            parts: (game.has_apk(), game.has_data()),
            task: None,
            saves,
            in_use,
            list: Vec::new(),
            backups: Vec::new(),
            dialog: None,
            upscaler_list: None,
            name: String::new(),
            typing: false,
            scroll: 0.0,
            backdrop: Backdrop::default(),
            wordmark: None,
            time: 0.0,
            skip_opening: false,
            mouse: None,
            down: false,
            up: false,
            enter: false,
            held: None,
            focus: None,
            buttons: Vec::new(),
            clip: None,
            covered: false,
        };
        ui.refresh();
        ui
    }

    fn tr(&self, english: &'static str, spanish: &'static str) -> &'static str {
        if self.settings.spanish(self.system_spanish) {
            spanish
        } else {
            english
        }
    }

    // ---- what the buttons do ----

    /// Reads the folders again. If the chosen save is gone, the main one is chosen.
    fn refresh(&mut self) {
        self.list = self.saves.list();
        self.backups = self.saves.backups();
        if !self.list.iter().any(|s| s.name == self.settings.save) {
            self.settings.save.clear();
        }
    }

    fn save_name(&self, name: &str) -> String {
        if name.is_empty() {
            self.tr("Main save", "Partida principal").into()
        } else {
            name.into()
        }
    }

    fn describe(&self, state: &State) -> String {
        match state {
            State::Empty => self.tr("no character yet", "sin personaje todavía").into(),
            State::Characters(names) => names.join(", "),
            State::Unreadable => self.tr("cannot be read", "no se puede leer").into(),
        }
    }

    fn closed_game(&mut self) -> bool {
        if !(self.in_use)() {
            return true;
        }
        let text = self.tr(
            "The game or its server is running. Close it first: otherwise it would write over the change.",
            "El juego o su servidor están abiertos. Ciérralos antes: si no, escribirían encima del cambio.",
        );
        self.dialog = Some(Dialog::Note(text.into()));
        false
    }

    fn report(&mut self, result: io::Result<()>) -> bool {
        if let Err(e) = &result {
            let text = match e.kind() {
                io::ErrorKind::AlreadyExists => {
                    self.tr("There is already a save with that name.", "Ya hay una partida con ese nombre.").into()
                }
                io::ErrorKind::InvalidData => self
                    .tr("That backup cannot be read. Nothing was changed.", "Esa copia no se puede leer. No se ha cambiado nada.")
                    .into(),
                _ => format!("{} {e}", self.tr("It could not be done.", "No se ha podido hacer.")),
            };
            self.dialog = Some(Dialog::Note(text));
        }
        self.refresh();
        result.is_ok()
    }

    fn create(&mut self) {
        let name = self.name.trim().to_string();
        if !valid_name(&name) {
            let text = self.tr(
                "Write a name for the new save, of up to 40 characters and without \\ / : * ? \" < > |",
                "Escribe un nombre para la partida nueva, de hasta 40 caracteres y sin \\ / : * ? \" < > |",
            );
            self.dialog = Some(Dialog::Note(text.into()));
        } else if self.report(self.saves.create(&name)) {
            self.settings.save = name;
            self.name.clear();
            self.typing = false;
        }
    }

    fn has_game(&self) -> bool {
        self.parts == (true, true)
    }

    pub fn title(&self, part: Part) -> &'static str {
        match part {
            Part::Apk => self.tr("The APK of the game", "El APK del juego"),
            Part::Data => self.tr("The data folder of the game", "La carpeta data del juego"),
        }
    }

    /// The player has chosen a part of the game
    pub fn chosen(&mut self, part: Part, path: PathBuf) {
        match part {
            Part::Apk => self.task = Some(self.game.start_apk(path)),
            Part::Data => {
                let result = self.game.add_data(&path);
                self.added(result);
            }
        }
    }

    fn added(&mut self, result: Result<(), Problem>) {
        self.parts = (self.game.has_apk(), self.game.has_data());
        let Err(problem) = result else { return };
        let text = match problem {
            Problem::NotAnApk => {
                self.tr("That file is not an APK, or it is damaged.", "Ese archivo no es un APK, o está dañado.").into()
            }
            Problem::NoLibraries => self
                .tr(
                    "That APK lacks the x86_64 version of the game. The one of a phone may only have that of phones: use the one of \
                     an emulator for PC, such as MuMu Player.",
                    "Ese APK no trae la versión x86_64 del juego. El de un móvil puede traer solo la de móviles: usa el de un \
                     emulador para PC, como MuMu Player.",
                )
                .into(),
            Problem::NotTheData => self
                .tr(
                    "The downloads of the game are not in that folder. Choose com.netease.g108na, from Android\\data, copied after \
                     the game has downloaded everything.",
                    "En esa carpeta no están las descargas del juego. Elige com.netease.g108na, de Android\\data, copiada después \
                     de que el juego lo haya descargado todo.",
                )
                .into(),
            Problem::Network => self
                .tr(
                    "That folder is on another computer. Copy it to a disk of this one.",
                    "Esa carpeta está en otro equipo. Cópiala a un disco de este.",
                )
                .into(),
            Problem::Failed(e) => format!("{} {e}", self.tr("It could not be done.", "No se ha podido hacer.")),
        };
        self.dialog = Some(Dialog::Note(text));
    }

    /// Why it is not possible to play now
    fn blocked(&self) -> Option<&'static str> {
        let broken = self.list.iter().any(|s| s.name == self.settings.save && s.state == State::Unreadable);
        if !self.checks.loader {
            Some(self.tr(
                "The port has not been built: run loader\\run.ps1 once.",
                "El port está sin compilar: ejecuta loader\\run.ps1 una vez.",
            ))
        } else if !self.checks.python {
            Some(self.tr("The server needs Python 3.14 (python.org).", "El servidor necesita Python 3.14 (python.org)."))
        } else if broken {
            Some(self.tr(
                "This save cannot be read. Restore a backup or choose another one.",
                "Esta partida no se puede leer. Restaura una copia o elige otra.",
            ))
        } else {
            None
        }
    }

    // ---- one picture ----

    /// `time` since the window opened and `step` since the last picture, in seconds
    pub fn draw(&mut self, c: &mut Canvas, events: &[Event], time: f32, step: f32) -> Actions {
        let mut actions = Actions::default();
        self.time = time;
        (self.down, self.up, self.enter) = (false, false, false);
        for event in events {
            self.event(*event);
        }
        if self.wordmark.is_none() {
            self.wordmark = Some(Image::png(include_bytes!("../assets/wordmark.png"), 820.0, 110.0, c.scale));
        }
        if self.task.as_ref().is_some_and(Task::is_finished) {
            let result = self.task.take().unwrap().result();
            self.added(result);
        }
        self.buttons.clear();
        self.covered = false;
        self.backdrop.draw(c, time, step, self.mouse, self.down);
        // The first click or key only ends the opening
        let opening_now = time < OPENING && !self.skip_opening;
        let list = self.upscaler_list;
        self.covered = opening_now || self.dialog.is_some() || list.is_some();

        self.title_bar(c, &mut actions);
        self.navigation(c);
        let home = self.page == Page::Play && self.has_game();
        let panel = if home { rect(PANEL.x, PANEL.y, PANEL.w, PANEL.h - 24.0) } else { PANEL };
        c.fill(panel, alpha(0x07_0C18, if home { 0.36 } else { 0.72 }));
        c.frame(panel, 0.0, BORDER);
        match self.page {
            Page::Play if home => self.play_page(c, &mut actions),
            Page::Play => self.setup_page(c, &mut actions),
            Page::Saves => self.saves_page(c),
            Page::Graphics => self.graphics_page(c),
            Page::Settings => self.settings_page(c, &mut actions),
        }
        if let Some(field) = list {
            self.covered = false;
            self.buttons.clear();
            self.upscaler_list(c, field);
        }
        if self.dialog.is_some() && !opening_now {
            self.covered = false;
            self.buttons.clear();
            self.dialog(c);
        }
        if opening_now {
            opening(c, time, |c, size| mark(c, (WIDTH / 2.0, HEIGHT / 2.0), size, TEXT));
            self.skip_opening = self.down || self.enter;
        }
        if self.up {
            self.held = None;
        }
        if self.focus.as_ref().is_some_and(|f| !self.buttons.iter().any(|b| b.0 == *f)) {
            self.focus = None;
        }
        actions
    }

    fn event(&mut self, event: Event) {
        match event {
            Event::Move(at) => self.mouse = at,
            Event::Down => {
                self.down = true;
                self.focus = None;
                self.typing = false; // the field takes it again if the click was there
            }
            Event::Up => self.up = true,
            Event::Wheel(n) if self.dialog.is_none() => self.scroll -= n * 60.0,
            Event::Wheel(_) => {}
            Event::Char(l) => {
                let writes = self.typing && self.dialog.is_none();
                if writes && l == '\u{8}' {
                    self.name.pop();
                } else if writes && !l.is_control() && self.name.chars().count() < 40 {
                    self.name.push(l);
                }
            }
            Event::Key(9, shift) => {
                self.typing = false;
                let n = self.buttons.len();
                let at = self.focus.as_ref().and_then(|f| self.buttons.iter().position(|b| b.0 == *f));
                let next = match (at, shift) {
                    (None, false) => 0,
                    (None, true) => n.saturating_sub(1),
                    (Some(i), false) => (i + 1) % n,
                    (Some(i), true) => (i + n - 1) % n,
                };
                self.focus = self.buttons.get(next).map(|b| b.0.clone());
                if let Some((_, r)) = self.buttons.get(next).filter(|b| b.0.contains(':')) {
                    // Keep it in sight; those of the lists have a colon in their name
                    self.scroll += (r.bottom() + 12.0 - LIST.bottom()).max(0.0) - (LIST.y + 12.0 - r.y).max(0.0);
                }
            }
            Event::Key(13, _) => self.enter = true,
            Event::Key(27, _) => {
                self.typing = false;
                self.focus = None;
                self.upscaler_list = None;
                self.dialog = None;
            }
            Event::Key(..) => {}
        }
    }

    /// A place that can be pressed: is it pressed, and is the mouse or the Tab key at it?
    fn press(&mut self, id: &str, r: Rect, enabled: bool) -> (bool, bool) {
        if !enabled || self.covered {
            return (false, false);
        }
        self.buttons.push((id.into(), r));
        let over = self.mouse.is_some_and(|m| r.has(m) && self.clip.is_none_or(|c| c.has(m)));
        if self.down && over {
            self.held = Some(id.into());
        }
        let clicked = self.up && over && self.held.as_deref() == Some(id);
        let focus = self.focus.as_deref() == Some(id);
        let entered = self.enter && focus;
        if entered {
            self.enter = false;
        }
        (clicked || entered, over || focus)
    }

    /// A dark button in four corners
    fn corner_button(&mut self, c: &mut Canvas, id: &str, right: f32, y: f32, label: &str, enabled: bool) -> (bool, f32) {
        let text = c.spaced(Font::Bold, 12.5, None, 1.2, 0, label);
        let r = rect(right - text - 30.0, y, text + 30.0, 34.0);
        let (pressed, hot) = self.press(id, r, enabled);
        c.fill(r, if hot { HOVER } else { alpha(CONTROL, 0.9) });
        let edge = if enabled { BLUE } else { alpha(MUTED, 0.5) };
        for (x, dx) in [(r.x, 7.0), (r.right(), -7.0)] {
            for (y, dy) in [(r.y, 7.0), (r.bottom(), -7.0)] {
                c.line(&[(x + dx, y), (x, y), (x, y + dy)], 1.5, edge);
            }
        }
        c.spaced(Font::Bold, 12.5, Some((r.x + 15.0, r.y + 8.0)), 1.2, if enabled { TEXT } else { alpha(MUTED, 0.6) }, label);
        (pressed, r.x)
    }

    fn switch(&mut self, c: &mut Canvas, id: &str, right: f32, y: f32, on: bool, enabled: bool) -> bool {
        let r = rect(right - 40.0, y, 40.0, 22.0);
        let (pressed, hot) = self.press(id, r, enabled);
        c.round(r, 11.0, alpha(if on { BLUE } else { HOVER }, if enabled { 1.0 } else { 0.4 }));
        if hot {
            c.frame(r, 11.0, TEXT);
        }
        c.circle(
            (if on { r.right() - 11.0 } else { r.x + 11.0 }, r.y + 11.0),
            8.0,
            if !enabled {
                alpha(MUTED, 0.5)
            } else if on {
                INK
            } else {
                TEXT
            },
        );
        pressed
    }

    /// `<  text  >`: -1, 1, or 0 when nothing was pressed
    fn chooser(&mut self, c: &mut Canvas, id: &str, right: f32, y: f32, text: &str, enabled: bool) -> i32 {
        let r = rect(right - 230.0, y, 230.0, 34.0);
        c.round(r, 6.0, alpha(CONTROL, if enabled { 1.0 } else { 0.5 }));
        let mut step = 0;
        for (n, x, d) in [(-1, r.x, -4.0), (1, r.right() - 34.0, 4.0)] {
            let b = rect(x, y, 34.0, 34.0);
            let (pressed, hot) = self.press(&format!("{id}:{n}"), b, enabled);
            if hot {
                c.round(b, 6.0, HOVER);
            }
            if pressed {
                step = n;
            }
            let (cx, cy) = b.centre();
            let ink = if enabled { TEXT } else { alpha(MUTED, 0.5) };
            c.line(&[(cx - d / 2.0, cy - 5.0), (cx + d / 2.0, cy), (cx - d / 2.0, cy + 5.0)], 1.6, ink);
        }
        let w = c.width(Font::Strong, 15.0, text);
        c.text(Font::Strong, 15.0, r.x + (r.w - w) / 2.0, y + 6.5, if enabled { TEXT } else { alpha(MUTED, 0.6) }, text);
        step
    }

    fn title_bar(&mut self, c: &mut Canvas, actions: &mut Actions) {
        mark(c, (28.0, 22.0), 11.0, TEXT);
        c.text(Font::Strong, 17.0, 46.0, 10.0, TEXT, "Lightkeeper");
        c.text(Font::Body, 14.0, 146.0, 12.5, MUTED, concat!("v", env!("CARGO_PKG_VERSION")));
        for (id, x) in [("close", WIDTH - 44.0), ("minimise", WIDTH - 88.0)] {
            let r = rect(x, 0.0, 44.0, TITLE_BAR);
            // These work also while something covers the window
            let covered = std::mem::replace(&mut self.covered, false);
            let (pressed, hot) = self.press(id, r, true);
            self.covered = covered;
            if hot {
                c.fill(r, HOVER);
            }
            let (cx, cy) = r.centre();
            if id == "close" {
                c.line(&[(cx - 4.0, cy - 4.0), (cx + 4.0, cy + 4.0)], 1.2, TEXT);
                c.line(&[(cx - 4.0, cy + 4.0), (cx + 4.0, cy - 4.0)], 1.2, TEXT);
                actions.close |= pressed;
            } else {
                c.line(&[(cx - 4.5, cy), (cx + 4.5, cy)], 1.2, TEXT);
                actions.minimise |= pressed;
            }
        }
        actions.drag = self.down && self.mouse.is_some_and(|m| rect(0.0, 0.0, WIDTH - 88.0, TITLE_BAR).has(m));
    }

    fn navigation(&mut self, c: &mut Canvas) {
        let y = 48.0;
        let links = [
            (Page::Play, Icon::Play, self.tr("Play", "Jugar")),
            (Page::Saves, Icon::Saves, self.tr("Saves", "Partidas")),
            (Page::Graphics, Icon::Graphics, self.tr("Graphics", "Gráficos")),
            (Page::Settings, Icon::Settings, self.tr("Settings", "Ajustes")),
        ];
        let widths = links.map(|l| c.width(Font::Strong, 17.0, l.2) + 52.0);
        let bar = rect(16.0, y, widths.iter().sum::<f32>() + 8.0, 40.0);
        c.round(bar, 6.0, alpha(0x0B_1222, 0.88));
        c.frame(bar, 6.0, BORDER);
        let mut x = bar.x + 4.0;
        for ((page, icon, title), w) in links.into_iter().zip(widths) {
            let r = rect(x, y + 4.0, w, 32.0);
            let (pressed, hot) = self.press(&format!("page {page:?}"), r, true);
            if pressed {
                self.page = page;
                self.scroll = 0.0;
            }
            let chosen = self.page == page;
            if chosen || hot {
                c.round(r, 4.0, if chosen { HOVER } else { CONTROL });
            }
            let ink = if chosen || hot { TEXT } else { MUTED };
            draw_icon(c, icon, (x + 20.0, y + 20.0), if chosen { BLUE } else { ink });
            c.text(Font::Strong, 17.0, x + 36.0, y + 8.0, ink, title);
            x += w;
        }
        // The chosen save, as the account in Solstice
        let name = self.save_name(&self.settings.save);
        let w = (c.width(Font::Strong, 16.0, &name) + 74.0).clamp(106.0, 300.0);
        let r = rect(WIDTH - 16.0 - w, y, w, 40.0);
        let (pressed, hot) = self.press("chosen save", r, true);
        c.round(r, 20.0, if hot { HOVER } else { alpha(CONTROL, 0.65) });
        c.frame(r, 20.0, BORDER);
        let who = self.list.iter().find(|s| s.name == self.settings.save).map(|s| match &s.state {
            State::Characters(names) => names[0].clone(),
            _ => name.clone(),
        });
        let initial = who.and_then(|n| n.chars().next()).unwrap_or('?').to_uppercase().to_string();
        c.circle((r.x + 21.0, y + 20.0), 15.0, WHITE);
        let iw = c.width(Font::Strong, 17.0, &initial);
        c.text(Font::Strong, 17.0, r.x + 21.0 - iw / 2.0, y + 8.0, INK, &initial);
        c.text_in(Font::Strong, 16.0, rect(r.x + 44.0, y + 8.5, w - 72.0, 24.0), TEXT, &name);
        draw_icon(c, Icon::Chevron, (r.right() - 17.0, y + 20.0), MUTED);
        if pressed {
            self.page = Page::Saves;
            self.scroll = 0.0;
        }
    }

    fn play_page(&mut self, c: &mut Canvas, actions: &mut Actions) {
        let left = 62.0;
        let line = self.tr("DESTINY RISING  ·  ON YOUR PC", "DESTINY RISING  ·  EN TU PC");
        c.spaced(Font::Strong, 14.0, Some((left, 232.0)), 1.75, BLUE, line);
        if let Some(wordmark) = &self.wordmark {
            c.image(wordmark, left - 6.0, 266.0);
        }
        let chips = [
            (true, self.tr("Your copy of the game", "Tu copia del juego"), ""),
            (self.checks.loader, self.tr("Port ready", "Port listo"), self.tr("The port is not built", "Port sin compilar")),
            (
                self.checks.python,
                self.tr("Local server", "Servidor local"),
                self.tr("Python 3.14 is missing", "Falta Python 3.14"),
            ),
        ];
        let mut x = left;
        for (fine, yes, no) in chips {
            let text = if fine { yes } else { no };
            let r = rect(x, 403.0, c.width(Font::Body, 14.5, text) + 38.0, 28.0);
            c.round(r, 14.0, alpha(CONTROL, 0.85));
            c.frame(r, 14.0, if fine { BORDER } else { TEXT });
            status(c, (r.x + 15.0, r.y + 14.0), fine);
            c.text(Font::Body, 14.5, r.x + 26.0, r.y + 4.0, TEXT, text);
            x += r.w + 9.0;
        }

        let bar = rect(36.0, HEIGHT - 136.0, WIDTH - 72.0, 90.0);
        c.fill(bar, 0xE003_060D);
        c.frame(bar, 0.0, BORDER);
        let blocked = self.blocked();
        let heading =
            if blocked.is_none() { self.tr("Ready to play", "Listo para jugar") } else { self.tr("Not yet", "Todavía no") };
        c.text(Font::Strong, 18.0, bar.x + 20.0, bar.y + 17.0, TEXT, heading);
        let s = &self.settings;
        let how = format!(
            "{}  ·  {}{}  ·  {}",
            self.save_name(&s.save),
            if s.fullscreen {
                let size = s.full_size.filter(|size| self.checks.draw_size && *size != self.monitor);
                let size = size.map(|size| format!(", {}", size_name(size))).unwrap_or_default();
                format!("{}{size}", self.tr("full screen", "pantalla completa"))
            } else {
                size_name((s.width, s.height))
            },
            self.upscaler().map(|u| format!("  ·  {}", u.1)).unwrap_or_default(),
            if s.touch {
                self.tr("touch controls", "controles táctiles")
            } else {
                self.tr("mouse and keyboard", "ratón y teclado")
            },
        );
        let detail = blocked.unwrap_or(&how);
        c.text_in(Font::Body, 15.0, rect(bar.x + 20.0, bar.y + 46.0, 780.0, 24.0), MUTED, detail);

        let r = rect(bar.right() - 214.0, bar.y + 17.0, 194.0, 56.0);
        let enabled = blocked.is_none();
        let (pressed, hot) = self.press("play", r, enabled);
        // Enter plays from here, if no other button has it
        let enter = enabled && self.enter && !self.covered && self.focus.is_none();
        actions.play |= pressed || enter;
        c.fill(
            r,
            if !enabled {
                CONTROL
            } else if hot {
                WHITE
            } else {
                BLUE
            },
        );
        let (label, ink) = (self.tr("PLAY", "JUGAR"), if enabled { INK } else { MUTED });
        let w = c.spaced(Font::Bold, 20.0, None, 1.4, 0, label);
        let x = r.x + (r.w - w - 24.0) / 2.0;
        draw_icon(c, Icon::Play, (x + 6.0, r.y + 28.0), ink);
        c.spaced(Font::Bold, 20.0, Some((x + 24.0, r.y + 14.5)), 1.4, ink, label);

        let foot = self.tr("Not affiliated with NetEase or Bungie", "Sin afiliación con NetEase ni Bungie");
        let w = c.width(Font::Body, 13.0, foot);
        c.text(Font::Body, 13.0, (WIDTH - w) / 2.0, HEIGHT - 26.0, alpha(MUTED, 0.65), foot);
    }

    /// The first start: the player's copy of the game is asked for
    fn setup_page(&mut self, c: &mut Canvas, actions: &mut Actions) {
        let mut y = self.begin(c, self.tr("Before you play", "Antes de jugar"));
        let intro = self.tr(
            "This program does not include the game: it needs your own copy. It asks only once.",
            "Este programa no incluye el juego: necesita tu propia copia. Solo se pide una vez.",
        );
        c.text(Font::Body, 16.0, LIST.x, y, TEXT, intro);
        y += 40.0;
        self.section(c, &mut y, self.tr("YOUR COPY OF THE GAME", "TU COPIA DEL JUEGO"));
        let percent = self.task.as_ref().map(Task::percent);
        let apk = match percent {
            Some(100) => self.tr("Taking out the libraries...", "Extrayendo las bibliotecas...").into(),
            Some(n) => format!("{} {n} %", self.tr("Copying...", "Copiando...")),
            None => self
                .tr(
                    "The .apk file, with the x86_64 version (that of the emulators for PC).",
                    "El archivo .apk, con la versión x86_64 (la de los emuladores para PC).",
                )
                .into(),
        };
        let data = self
            .tr(
                "Android\\data\\com.netease.g108na, after the game has downloaded everything.",
                "Android\\data\\com.netease.g108na, con todas las descargas del juego hechas.",
            )
            .to_string();
        for (part, there, detail) in [(Part::Apk, self.parts.0, apk), (Part::Data, self.parts.1, data)] {
            let bar = rect(LIST.x, y + ROW - 3.0, LIST.w, 3.0);
            let top = self.row(c, &mut y, there, false, self.title(part), &detail, 180.0);
            let label = if there { self.tr("READY", "LISTO") } else { self.tr("CHOOSE", "ELEGIR") };
            let busy = part == Part::Apk && percent.is_some();
            let id = format!("add:{part:?}");
            if self.corner_button(c, &id, LIST.right() - 12.0, top, label, !there && !busy).0 && self.closed_game() {
                actions.choose = Some(part);
            }
            if let Some(n) = percent.filter(|_| busy) {
                c.fill(rect(bar.x, bar.y, bar.w * n as f32 / 100.0, bar.h), BLUE);
            }
        }
        y += 8.0;
        for line in [
            self.tr(
                "The APK is copied. The data folder is not, because it is very big: the game reads it where it is, so do not move or delete it.",
                "El APK se copia. La carpeta data no, porque ocupa mucho: el juego la lee donde está, así que no la muevas ni la borres.",
            ),
            self.tr(
                "Is the game in MuMu Player? Then tools\\mumudump.py takes both out of it (CONTRIBUTING.md, 3.2).",
                "¿Tienes el juego en MuMu Player? Entonces tools\\mumudump.py saca las dos cosas (CONTRIBUTING.md, 3.2).",
            ),
        ] {
            c.text(Font::Body, 14.5, LIST.x, y, MUTED, line);
            y += 26.0;
        }
        y += 14.0;
        self.language(c, &mut y);
        self.end(c, y);
    }

    fn language(&mut self, c: &mut Canvas, y: &mut f32) {
        self.section(c, y, self.tr("LANGUAGE", "IDIOMA"));
        let hint = self.tr("That of this window and its messages.", "El de esta ventana y sus mensajes.");
        let top = self.row(c, y, true, false, self.tr("Language of the launcher", "Idioma del launcher"), hint, 260.0);
        let at = LANGUAGES.iter().position(|l| *l == self.settings.language).unwrap_or(0);
        let text = [self.tr("As Windows", "El de Windows"), "Español", "English"][at];
        let step = self.chooser(c, "language", LIST.right() - 12.0, top, text, true);
        let count = LANGUAGES.len() as i32;
        self.settings.language = LANGUAGES[(at as i32 + step).rem_euclid(count) as usize].into();
    }

    /// Begins a page with rows that can be scrolled, and gives the height of the first
    fn begin(&mut self, c: &mut Canvas, title: &str) -> f32 {
        c.text(Font::Strong, 28.0, LIST.x, PANEL.y + 16.0, TEXT, title);
        self.clip = Some(LIST);
        c.clip(self.clip);
        LIST.y - self.scroll
    }

    /// `end`: the height after the last row
    fn end(&mut self, c: &mut Canvas, end: f32) {
        let whole = end + self.scroll - LIST.y;
        let most = (whole - LIST.h).max(0.0);
        self.scroll = self.scroll.clamp(0.0, most);
        self.clip = None;
        c.clip(None);
        if most > 0.0 {
            let h = LIST.h * LIST.h / whole;
            c.round(rect(LIST.right() + 10.0, LIST.y + (LIST.h - h) * self.scroll / most, 4.0, h), 2.0, alpha(BLUE, 0.55));
        }
    }

    fn section(&self, c: &mut Canvas, y: &mut f32, text: &str) {
        c.spaced(Font::Bold, 12.5, Some((LIST.x, *y)), 1.6, MUTED, text);
        *y += 26.0;
    }

    #[allow(clippy::too_many_arguments)]
    /// The panel of a row. Its buttons go at the right, 12 below its top.
    fn row(&self, c: &mut Canvas, y: &mut f32, fine: bool, chosen: bool, heading: &str, detail: &str, room: f32) -> f32 {
        let r = rect(LIST.x, *y, LIST.w, ROW);
        c.round(r, 4.0, alpha(if chosen { CONTROL } else { WINDOW }, 0.78));
        c.frame(r, 4.0, if chosen { BLUE } else { BORDER });
        status(c, (r.x + 18.0, r.y + 21.0), fine);
        c.text_in(Font::Strong, 17.0, rect(r.x + 32.0, r.y + 7.0, r.w - 60.0 - room, 26.0), TEXT, heading);
        c.text_in(Font::Body, 14.5, rect(r.x + 32.0, r.y + 31.0, r.w - 60.0 - room, 22.0), MUTED, detail);
        *y += ROW + 8.0;
        r.y + 12.0
    }

    fn saves_page(&mut self, c: &mut Canvas) {
        let mut y = self.begin(c, self.tr("Saves", "Partidas"));
        let right = LIST.right() - 12.0;
        self.section(c, &mut y, self.tr("YOU PLAY WITH THE CHOSEN ONE", "JUEGAS CON LA ELEGIDA"));
        let (mut back_up, mut delete, mut restore, mut create) = (None, None, None, false);
        for n in 0..self.list.len() {
            let s = &self.list[n];
            let (name, chosen, file) = (s.name.clone(), s.name == self.settings.save, s.time.is_some());
            let time = s.time.as_ref().map(|t| format!("  ·  {}", &t[..16])).unwrap_or_default();
            let detail = format!("{}{time}", self.describe(&s.state));
            let fine = s.state != State::Unreadable;
            let top = self.row(c, &mut y, fine, chosen, &self.save_name(&name), &detail, 420.0);
            let (pressed, x) = self.corner_button(c, &format!("delete:{name}"), right, top, self.tr("DELETE", "BORRAR"), file);
            if pressed {
                delete = Some(name.clone());
            }
            let (pressed, x) =
                self.corner_button(c, &format!("back up:{name}"), x - 10.0, top, self.tr("BACK UP", "HACER COPIA"), file);
            if pressed {
                back_up = Some(name.clone());
            }
            let label = if chosen { self.tr("CHOSEN", "ELEGIDA") } else { self.tr("CHOOSE", "ELEGIR") };
            if self.corner_button(c, &format!("choose:{name}"), x - 10.0, top, label, !chosen).0 {
                self.settings.save = name;
            }
        }
        let hint = self.tr("It begins with making a character.", "Empieza creando un personaje.");
        let top = self.row(c, &mut y, true, false, self.tr("New save", "Partida nueva"), hint, 480.0);
        let (pressed, x) = self.corner_button(c, "create:", right, top, self.tr("CREATE", "CREAR"), true);
        create |= pressed;
        let field = rect(x - 330.0, top, 320.0, 34.0);
        let (pressed, hot) = self.press("name:", field, true);
        self.typing |= pressed || (self.down && hot);
        c.round(field, 6.0, if hot || self.typing { HOVER } else { CONTROL });
        if self.typing {
            c.frame(field, 6.0, BLUE);
        }
        if self.name.is_empty() && !self.typing {
            c.text(
                Font::Body,
                15.0,
                field.x + 12.0,
                field.y + 6.0,
                alpha(MUTED, 0.8),
                self.tr("Write a name", "Escribe un nombre"),
            );
        }
        // The end of a long name stays in sight
        let mut shown = self.name.as_str();
        while c.width(Font::Body, 15.0, shown) > field.w - 26.0 {
            shown = &shown[shown.chars().next().map_or(0, char::len_utf8)..];
        }
        c.text(Font::Body, 15.0, field.x + 12.0, field.y + 6.0, TEXT, shown);
        if self.typing && self.time.fract() < 0.55 {
            let x = field.x + 13.0 + c.width(Font::Body, 15.0, shown);
            c.fill(rect(x, field.y + 8.0, 1.2, 18.0), TEXT);
        }
        if self.typing && self.enter && !self.covered {
            (create, self.enter) = (true, false);
        }

        y += 10.0;
        self.section(c, &mut y, self.tr("BACKUPS", "COPIAS GUARDADAS"));
        if self.backups.is_empty() {
            let text = self.tr(
                "None yet. What you delete or replace is kept here.",
                "Ninguna todavía. Lo que borres o reemplaces queda aquí.",
            );
            c.text(Font::Body, 15.0, LIST.x, y - 4.0, MUTED, text);
            y += 26.0;
        }
        for n in 0..self.backups.len() {
            let b = &self.backups[n];
            let detail = format!("{}  ·  {}", self.describe(&b.state), b.time.replace('.', ":"));
            let fine = b.state != State::Unreadable;
            let top = self.row(c, &mut y, fine, false, &self.save_name(&b.save), &detail, 160.0);
            if self.corner_button(c, &format!("restore:{n}"), right, top, self.tr("RESTORE", "RESTAURAR"), fine).0 {
                restore = Some(n);
            }
        }
        self.end(c, y);

        // After the lists have been drawn: these change them
        if create {
            self.create();
        } else if let Some(name) = back_up {
            if self.closed_game() {
                self.report(self.saves.back_up(&name));
            }
        } else if let Some(name) = delete {
            if self.closed_game() {
                self.dialog = Some(Dialog::Delete(name));
            }
        } else if let Some(n) = restore {
            if self.closed_game() {
                self.dialog = Some(Dialog::Restore(n));
            }
        }
    }

    fn graphics_page(&mut self, c: &mut Canvas) {
        let mut y = self.begin(c, self.tr("Graphics", "Gráficos"));
        let right = LIST.right() - 12.0;
        let full = self.settings.fullscreen;
        let (monitor, any) = (self.monitor, self.checks.draw_size);
        let now = if full {
            self.settings.full_size.filter(|_| any).unwrap_or(monitor)
        } else {
            (self.settings.width, self.settings.height)
        };
        let larger = now.0 > monitor.0 || now.1 > monitor.1;
        let hint = if full && !any {
            self.tr("Full screen always has that of the monitor.", "A pantalla completa es siempre la del monitor.")
        } else if full && now == monitor {
            self.tr("That of your monitor.", "La de tu monitor.")
        } else if full && larger {
            self.tr(
                "More than your monitor has: a sharper picture, but much heavier.",
                "Mayor que la de tu monitor: imagen más nítida, pero exige mucho más.",
            )
        } else if full {
            self.tr(
                "Less than your monitor has: lighter, but a softer picture.",
                "Menor que la de tu monitor: exige menos, pero la imagen es menos nítida.",
            )
        } else if any && larger {
            self.tr(
                "Sharper, but much heavier. The window is made to fit on the screen.",
                "Más nítida, pero exige mucho más. La ventana se ajusta para caber en la pantalla.",
            )
        } else if any && (now.0 == monitor.0 || now.1 == monitor.1) {
            self.tr("The window is made to fit on the screen.", "La ventana se ajusta para caber en la pantalla.")
        } else {
            self.tr("The size of the window of the game.", "El tamaño de la ventana del juego.")
        };
        let top = self.row(c, &mut y, true, false, self.tr("Resolution", "Resolución"), hint, 260.0);
        let step = self.chooser(c, "size", right, top, &size_name(now), !full || any);
        if step != 0 {
            let mut list = sizes(monitor, now, any);
            if full && !list.contains(&monitor) {
                list.push(monitor);
                list.sort();
            }
            let at = list.iter().position(|s| *s == now).unwrap_or(0) as i32 + step;
            let size = list[at.rem_euclid(list.len() as i32) as usize];
            if full {
                self.settings.full_size = Some(size).filter(|size| *size != monitor);
            } else {
                (self.settings.width, self.settings.height) = size;
            }
        }
        let hint = self.tr("Alt+Enter changes it in the game too.", "Alt+Intro también la cambia dentro del juego.");
        let top = self.row(c, &mut y, true, false, self.tr("Full screen", "Pantalla completa"), hint, 80.0);
        if self.switch(c, "fullscreen:", right, top + 6.0, full, true) {
            self.settings.fullscreen = !full;
        }

        let chosen = self.upscaler();
        let detail = match chosen {
            None => self.tr("The game draws every pixel.", "El juego dibuja todos los píxeles."),
            Some((_, name)) => match name {
                "FSR 3.1" => self.tr(
                    "AMD. The best picture, but it may not be faster.",
                    "De AMD. La mejor imagen, pero puede no ir más rápido.",
                ),
                "FSR 1" => self.tr("AMD, for any card. Clean edges.", "De AMD, para cualquier tarjeta. Bordes limpios."),
                "SGSR" => self.tr("That of the game itself. The lightest.", "El del propio juego. El más ligero."),
                _ => self.tr("Only for NVIDIA RTX cards.", "Solo para tarjetas NVIDIA RTX."),
            },
        };
        let top = self.row(c, &mut y, true, false, self.tr("Upscaler", "Reescalador"), detail, 260.0);
        let field = rect(right - 230.0, top, 230.0, 34.0);
        let (pressed, hot) = self.press("upscaler:", field, true);
        c.round(field, 6.0, if hot { HOVER } else { CONTROL });
        let name = chosen.map_or(self.tr("None", "Ninguno"), |u| u.1);
        c.text(Font::Strong, 15.0, field.x + 14.0, field.y + 6.5, TEXT, name);
        draw_icon(c, Icon::Chevron, (field.right() - 18.0, field.y + 17.0), TEXT);
        if pressed {
            self.upscaler_list = Some(field);
        }
        if let Some((way, _)) = chosen {
            self.quality(c, &mut y, way, now);
        }
        self.frame_generation(c, &mut y, chosen.is_some_and(|u| u.0 == "fsr3"));
        self.end(c, y);
    }

    /// `fsr3`: FSR 3.1 is the upscaler. The rates are those of `loader/src/frame_gen_policy.h`.
    fn frame_generation(&mut self, c: &mut Canvas, y: &mut f32, fsr3: bool) {
        let there = self.checks.frame_generation;
        let rate = self.checks.refresh;
        let detail = if !there {
            self.tr("The loader that was built does not have it yet.", "El loader compilado aún no la tiene.").to_string()
        } else if !fsr3 {
            self.tr("Only with FSR 3.1.", "Solo con FSR 3.1.").to_string()
        } else if (1..119).contains(&rate) {
            let (needs, yours) = (
                self.tr("It needs a monitor of 120 Hz or more.", "Necesita un monitor de 120 Hz o más."),
                self.tr("Yours is at", "El tuyo está a"),
            );
            format!("{needs} {yours} {rate} Hz.")
        } else if rate == 0 {
            self.tr(
                "For monitors of 120 Hz or more. Smoother from 72 FPS, but the controls respond a little later.",
                "Para monitores de 120 Hz o más. Más fluido desde 72 FPS, pero los controles responden algo más tarde.",
            )
            .to_string()
        } else {
            let most = (rate as f32 * 0.92) as u32;
            let (from, later) = (
                self.tr("It turns itself on when the game runs at 72 to", "Se activa sola cuando el juego va de 72 a"),
                self.tr("FPS. The controls respond a little later.", "FPS. Los controles responden algo más tarde."),
            );
            format!("{from} {most} {later}")
        };
        let heading = self.tr("Frame generation (experimental)", "Generación de fotogramas (experimental)");
        let can = there && fsr3;
        let top = self.row(c, y, true, false, heading, &detail, 80.0);
        let on = self.settings.frame_generation;
        if self.switch(c, "frames:", LIST.right() - 12.0, top + 6.0, on && can, can) {
            self.settings.frame_generation = !on;
        }
    }

    fn knows(&self, way: &str, quality: &str) -> bool {
        self.checks.upscalers.iter().any(|mode| mode.split_once('-') == Some((way, quality)))
    }

    /// The slider with the qualities of an upscaler. The mouse can press a place or pull the knob to it.
    fn quality(&mut self, c: &mut Canvas, y: &mut f32, way: &str, size: (u32, u32)) {
        let now = self.settings.upscale.split_once('-').map_or("", |m| m.1).to_string();
        let scale = QUALITIES.iter().find(|q| q.0 == now).map_or(1.0, |q| q.1);
        let part = |n: u32| (n as f32 * scale).round() as u32;
        let mut detail = format!("{} {} x {}.", self.tr("Drawn at", "Se dibuja a"), part(size.0), part(size.1));
        if way == "fsr3" && scale * FSR3_LIMIT < 1.0 {
            // The game enlarges the rest of the way itself
            let made = |n: u32| (n as f32 * scale * FSR3_LIMIT).round() as u32;
            let to = self.tr("FSR makes", "FSR lo sube a");
            detail = format!("{} {} {} x {}.", detail, to, made(size.0), made(size.1));
        } else if now == "native" {
            detail = self.tr("Smoother edges. Heavier than None.", "Bordes más suaves. Exige más que Ninguno.").into();
        }
        let heading = self.tr("Quality of the upscaler", "Calidad del reescalador");
        let top = self.row(c, y, true, false, heading, &detail, 480.0);
        let stops: Vec<_> = QUALITIES.into_iter().filter(|q| has_quality(way, q.0)).collect();
        let step = 112.0;
        let left = LIST.right() - 12.0 - step * stops.len() as f32;
        let line = top + 7.0;
        let middle = |n: usize| left + step * (n as f32 + 0.5);
        let at = stops.iter().position(|q| q.0 == now).unwrap_or(0);
        c.line(&[(middle(0), line), (middle(stops.len() - 1), line)], 3.0, HOVER);
        c.line(&[(middle(0), line), (middle(at), line)], 3.0, BLUE);
        let pulled = self.held.as_ref().is_some_and(|h| h.starts_with("quality:"));
        for (n, (quality, _)) in stops.iter().enumerate() {
            let there = self.knows(way, quality);
            let place = rect(left + step * n as f32, top - 8.0, step, 48.0);
            let (pressed, hot) = self.press(&format!("quality:{quality}"), place, there);
            let is = n == at;
            if is {
                c.circle((middle(n), line), 8.0, WHITE);
            } else {
                c.circle(
                    (middle(n), line),
                    4.5,
                    if hot {
                        TEXT
                    } else if n < at {
                        BLUE
                    } else {
                        HOVER
                    },
                );
            }
            let label = match *quality {
                "performance" => self.tr("Performance", "Rendimiento"),
                "balanced" => self.tr("Balanced", "Equilibrado"),
                "quality" => self.tr("Quality", "Calidad"),
                _ if there => self.tr("Native", "Nativo"),
                _ => self.tr("Native: not yet", "Nativo: aún no"),
            };
            let ink = if !there {
                alpha(MUTED, 0.5)
            } else if is || hot {
                TEXT
            } else {
                MUTED
            };
            let w = c.width(Font::Body, 13.5, label);
            c.text(Font::Body, 13.5, middle(n) - w / 2.0, top + 18.0, ink, label);
            let over = there && !self.covered && self.mouse.is_some_and(|m| m.0 >= place.x && m.0 < place.right());
            if pressed || (pulled && over) {
                self.settings.upscale = format!("{way}-{quality}");
            }
        }
    }

    /// The open list of upscalers, under its field and over the page
    fn upscaler_list(&mut self, c: &mut Canvas, field: Rect) {
        let list = rect(field.x, field.bottom() + 4.0, field.w, 34.0 * (UPSCALERS.len() + 1) as f32 + 8.0);
        c.round(list, 6.0, 0xFF0C_172C);
        c.frame(list, 6.0, BLUE);
        let chosen = self.upscaler().map_or("", |u| u.0);
        let mut y = list.y + 4.0;
        // A click anywhere closes it
        let mut open = !self.up;
        for (mode, name) in [("", self.tr("None", "Ninguno"))].into_iter().chain(UPSCALERS) {
            // The same quality as now if this one has it, or else the usual one
            let now = self.settings.upscale.split_once('-').map_or("quality", |m| m.1).to_string();
            let quality = [now.as_str(), "quality"].into_iter().chain(QUALITIES.map(|q| q.0)).find(|q| self.knows(mode, q));
            let there = mode.is_empty() || quality.is_some();
            let value = quality.map(|q| format!("{mode}-{q}")).unwrap_or_default();
            let item = rect(list.x + 4.0, y, list.w - 8.0, 34.0);
            let (pressed, hot) = self.press(&format!("upscale:{mode}"), item, there);
            if hot || mode == chosen {
                c.round(item, 4.0, if hot { HOVER } else { CONTROL });
            }
            let ink = if there { TEXT } else { alpha(MUTED, 0.6) };
            c.text(Font::Strong, 15.0, item.x + 10.0, y + 6.5, ink, name);
            if mode == chosen {
                c.circle((item.right() - 14.0, y + 17.0), 3.5, BLUE);
            } else if !there {
                let text = self.tr("Not yet", "Aún no");
                let w = c.width(Font::Body, 13.5, text);
                c.text(Font::Body, 13.5, item.right() - w - 10.0, y + 7.5, ink, text);
            }
            if pressed {
                self.settings.upscale = value;
                open = false;
            }
            y += 34.0;
        }
        if !open {
            self.upscaler_list = None;
        }
    }

    /// The chosen one, if the loader has it
    fn upscaler(&self) -> Option<(&'static str, &'static str)> {
        let (way, quality) = self.settings.upscale.split_once('-')?;
        UPSCALERS.into_iter().find(|u| u.0 == way && self.knows(way, quality))
    }

    fn settings_page(&mut self, c: &mut Canvas, actions: &mut Actions) {
        let mut y = self.begin(c, self.tr("Settings", "Ajustes"));
        let right = LIST.right() - 12.0;
        self.language(c, &mut y);
        y += 10.0;
        self.section(c, &mut y, self.tr("CONTROLS", "CONTROLES"));
        let rows = [
            (
                false,
                "controls:mouse",
                self.tr("Mouse and keyboard", "Ratón y teclado"),
                self.tr("The game's own controls for a computer.", "Los controles de ordenador del propio juego."),
            ),
            (
                true,
                "controls:touch",
                self.tr("Touch", "Táctil"),
                self.tr(
                    "The mouse is a finger, and keys press the buttons on the screen.",
                    "El ratón es un dedo y las teclas pulsan los botones de la pantalla.",
                ),
            ),
        ];
        for (touch, id, heading, detail) in rows {
            let chosen = self.settings.touch == touch;
            let top = self.row(c, &mut y, true, chosen, heading, detail, 160.0);
            let label = if chosen { self.tr("CHOSEN", "ELEGIDO") } else { self.tr("CHOOSE", "ELEGIR") };
            if self.corner_button(c, id, right, top, label, !chosen).0 {
                self.settings.touch = touch;
            }
        }

        // Only a link is changed here, never a real folder in dump
        if let Some(folder) = self.game.linked_data() {
            y += 10.0;
            self.section(c, &mut y, self.tr("YOUR COPY OF THE GAME", "TU COPIA DEL JUEGO"));
            let detail = folder.display().to_string();
            let top = self.row(c, &mut y, self.parts.1, false, self.title(Part::Data), &detail, 160.0);
            let pressed = self.corner_button(c, "change:data", right, top, self.tr("CHANGE", "CAMBIAR"), true).0;
            if pressed && self.closed_game() {
                actions.choose = Some(Part::Data);
            }
        }
        self.end(c, y);
    }

    fn dialog(&mut self, c: &mut Canvas) {
        let Some(dialog) = self.dialog.take() else { return };
        c.fill(rect(0.0, TITLE_BAR, WIDTH, HEIGHT - TITLE_BAR), 0xB002_050B);
        let (heading, name, text, label) = match &dialog {
            Dialog::Delete(name) => (
                self.tr("Delete this save?", "¿Borrar esta partida?"),
                self.save_name(name),
                self.tr(
                    "It is kept in the list of backups, from where you can restore it.",
                    "Queda en la lista de copias, desde donde puedes restaurarla.",
                )
                .to_string(),
                self.tr("DELETE", "BORRAR"),
            ),
            Dialog::Restore(n) => (
                self.tr("Restore this backup?", "¿Restaurar esta copia?"),
                format!("{}  ·  {}", self.save_name(&self.backups[*n].save), self.backups[*n].time.replace('.', ":")),
                self.tr(
                    "If the save still exists, what it has now is kept as another backup.",
                    "Si la partida todavía existe, lo que tiene ahora se guarda como otra copia.",
                )
                .to_string(),
                self.tr("RESTORE", "RESTAURAR"),
            ),
            Dialog::Note(text) => (self.tr("Note", "Aviso"), String::new(), text.clone(), ""),
        };
        let lines = wrap(c, &text, 480.0);
        let h = 122.0 + 24.0 * lines.len() as f32 + if name.is_empty() { 0.0 } else { 32.0 };
        let r = rect((WIDTH - 540.0) / 2.0, (HEIGHT - h) / 2.0, 540.0, h);
        c.fill(r, 0xFF0C_172C);
        c.frame(r, 0.0, HOVER);
        c.text(Font::Strong, 21.0, r.x + 28.0, r.y + 20.0, TEXT, heading);
        let mut y = r.y + 56.0;
        if !name.is_empty() {
            c.text_in(Font::Strong, 16.0, rect(r.x + 28.0, y, 484.0, 26.0), BLUE, &name);
            y += 32.0;
        }
        for line in lines {
            c.text(Font::Body, 15.5, r.x + 28.0, y, MUTED, &line);
            y += 24.0;
        }
        let (right, top) = (r.right() - 24.0, r.bottom() - 54.0);
        let (mut yes, mut right) = (false, right);
        if !label.is_empty() {
            let (pressed, x) = self.corner_button(c, "yes", right, top, label, true);
            (yes, right) = (pressed, x - 10.0);
        }
        let no = if label.is_empty() { self.tr("CLOSE", "CERRAR") } else { self.tr("CANCEL", "CANCELAR") };
        let mut closed = self.corner_button(c, "no", right, top, no, true).0;
        // Enter closes a note. A question needs a button.
        closed |= self.enter && label.is_empty();
        if closed {
            return;
        }
        if !yes {
            self.dialog = Some(dialog);
        } else if self.closed_game() {
            match dialog {
                Dialog::Delete(name) => self.report(self.saves.delete(&name)),
                Dialog::Restore(n) => self.report(self.saves.restore(&self.backups[n])),
                Dialog::Note(_) => true,
            };
        }
    }
}

fn wrap(c: &mut Canvas, text: &str, width: f32) -> Vec<String> {
    let mut lines = vec![String::new()];
    for word in text.split_whitespace() {
        let last = lines.last_mut().unwrap();
        let longer = if last.is_empty() { word.to_string() } else { format!("{last} {word}") };
        if last.is_empty() || c.width(Font::Body, 15.5, &longer) <= width {
            *last = longer;
        } else {
            lines.push(word.into());
        }
    }
    lines
}

/// Fine is a blue dot. A problem is a white ring, so that it does not depend on the colour alone.
fn status(c: &mut Canvas, at: (f32, f32), fine: bool) {
    if fine {
        c.circle(at, 3.5, BLUE);
    } else {
        c.arc(at, 3.8, 0.0, 360.0, 1.8, WHITE);
    }
}

/// The mark of the program: a light in the circles of the banner
pub fn mark(c: &mut Canvas, (x, y): (f32, f32), size: f32, ink: Colour) {
    if size < 1.0 {
        return;
    }
    let line = (size * 0.055).max(1.0);
    c.arc((x, y), size * 0.72, -62.0, 124.0, line, ink);
    c.arc((x, y), size * 0.72, 118.0, 124.0, line, ink);
    let star = |long: f32, wide: f32, turn: usize| -> Vec<(f32, f32)> {
        (0..8)
            .map(|n| {
                let r = if n % 2 == 1 {
                    wide
                } else if n % 4 == turn {
                    long
                } else {
                    long * 0.55
                };
                let a = n as f32 * std::f32::consts::FRAC_PI_4;
                (x + size * r * a.sin(), y - size * r * a.cos())
            })
            .collect()
    };
    c.polygon(&star(1.0, 0.13, 0), ink);
}

fn draw_icon(c: &mut Canvas, icon: Icon, (x, y): (f32, f32), ink: Colour) {
    match icon {
        Icon::Play => c.polygon(&[(x - 4.0, y - 5.5), (x + 6.0, y), (x - 4.0, y + 5.5)], ink),
        Icon::Saves => {
            c.frame(rect(x - 6.0, y - 5.5, 12.0, 11.0), 2.0, ink);
            c.line(&[(x - 6.0, y - 1.5), (x + 6.0, y - 1.5)], 1.2, ink);
        }
        Icon::Graphics => {
            c.frame(rect(x - 7.0, y - 6.0, 14.0, 9.5), 1.5, ink);
            c.line(&[(x - 3.5, y + 6.0), (x + 3.5, y + 6.0)], 1.3, ink);
        }
        Icon::Settings => {
            for (dy, dx) in [(-4.5, -2.0), (0.0, 2.5), (4.5, -2.0)] {
                c.line(&[(x - 6.5, y + dy), (x + 6.5, y + dy)], 1.3, ink);
                c.circle((x + dx, y + dy), 2.2, ink);
            }
        }
        Icon::Chevron => c.line(&[(x - 4.0, y - 2.0), (x, y + 2.0), (x + 4.0, y - 2.0)], 1.4, ink),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::tests::phone;
    use std::cell::Cell;
    use std::fs;

    /// The window without a window
    struct Player<'a> {
        ui: Ui<'a>,
        canvas: Canvas,
        time: f32,
    }

    impl<'a> Player<'a> {
        fn new(saves: &'a Saves, in_use: &'a dyn Fn() -> bool) -> Player<'a> {
            // Without a copy of the game, and as if there was one
            let game = Box::leak(Box::new(Game::new(&PathBuf::new(), &PathBuf::new())));
            Player::with(saves, game, (true, true), in_use)
        }

        fn with(saves: &'a Saves, game: &'a Game, parts: (bool, bool), in_use: &'a dyn Fn() -> bool) -> Player<'a> {
            let checks = Checks {
                loader: true,
                python: true,
                upscalers: ["sgsr-quality", "fsr1-quality"].map(String::from).to_vec(),
                draw_size: false,
                frame_generation: false,
                refresh: 120,
            };
            let mut ui = Ui::new(Settings::default(), saves, game, checks, (1920, 1080), true, in_use);
            ui.parts = parts;
            let mut p = Player { ui, canvas: Canvas::new(1120, 680, 1.0), time: OPENING };
            p.draw(&[]);
            p
        }

        fn draw(&mut self, events: &[Event]) -> Actions {
            self.time += 0.016;
            self.ui.draw(&mut self.canvas, events, self.time, 0.016)
        }

        fn click(&mut self, id: &str) -> Actions {
            let place = self.ui.buttons.iter().find(|b| b.0 == id).unwrap_or_else(|| panic!("no button {id}")).1;
            self.draw(&[Event::Move(Some(place.centre())), Event::Down]);
            let actions = self.draw(&[Event::Up]);
            self.draw(&[Event::Move(None)]);
            actions
        }

        fn can(&self, id: &str) -> bool {
            self.ui.buttons.iter().any(|b| b.0 == id)
        }

        fn write(&mut self, text: &str) {
            let events: Vec<_> = text.chars().map(Event::Char).collect();
            self.draw(&events);
        }

        /// Set LIGHTKEEPER_PICTURES to a folder to look at the pages
        fn picture(&mut self, name: &str) {
            let Some(dir) = std::env::var_os("LIGHTKEEPER_PICTURES") else { return };
            self.draw(&[]);
            let (w, h) = (self.canvas.w, self.canvas.h);
            let mut file = b"BM".to_vec();
            for n in [54 + w * h * 4, 0, 54, 40, w, -h, 1 | 32 << 16, 0, 0, 0, 0, 0, 0] {
                file.extend(n.to_le_bytes());
            }
            self.canvas.pixels().iter().for_each(|p| file.extend(p.to_le_bytes()));
            fs::write(PathBuf::from(dir).join(name), file).unwrap();
        }
    }

    fn folder(test: &str) -> (PathBuf, Saves) {
        let dir = std::env::temp_dir().join(format!("lightkeeper-ui-{}-{test}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("gate_db.json"), "{\"avatars\": {\"1\": {\"name\": \"Prueba\"}}}").unwrap();
        let saves = Saves::new(&dir);
        (dir, saves)
    }

    #[test]
    fn only_sizes_that_fit_and_the_chosen_one() {
        assert_eq!(sizes((1920, 1080), (1280, 720), false), [(1280, 720), (1366, 768), (1600, 900)]);
        assert_eq!(sizes((1920, 1080), (1000, 500), false), [(1000, 500), (1280, 720), (1366, 768), (1600, 900)]);
        assert_eq!(sizes((800, 600), (1280, 720), false), [(1280, 720)]);
        let all = [(1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440), (3840, 2160)];
        assert_eq!(sizes((1920, 1080), (1920, 1080), true), all); // and not the wide ones
        assert_eq!(sizes((3440, 1440), (1280, 720), true), SIZES);
    }

    #[test]
    fn the_saves_page_does_what_it_says() {
        let (dir, saves) = folder("saves");
        let running = Cell::new(false);
        let in_use = || running.get();
        let mut p = Player::new(&saves, &in_use);
        p.picture("play.bmp");
        p.click("page Saves");
        p.click("create:"); // without a name
        p.picture("note.bmp");
        assert!(matches!(p.ui.dialog, Some(Dialog::Note(_))) && !p.can("create:"));
        p.draw(&[Event::Key(13, false)]);
        p.draw(&[]);
        p.click("name:");
        p.write("Año 22\u{8}");
        p.picture("typing.bmp");
        p.draw(&[Event::Key(13, false)]);
        assert_eq!((p.ui.settings.save.as_str(), p.ui.list.len(), p.ui.typing), ("Año 2", 2, false));
        p.draw(&[]);
        assert!(!p.can("choose:Año 2"));
        p.click("choose:");
        assert_eq!(p.ui.settings.save, "");
        p.click("back up:");
        assert_eq!(p.ui.backups.len(), 1);
        p.click("delete:");
        p.picture("delete.bmp");
        p.click("no");
        assert!(dir.join("gate_db.json").exists());
        p.click("delete:");
        p.draw(&[Event::Key(13, false)]); // Enter does not delete
        assert!(dir.join("gate_db.json").exists() && p.ui.dialog.is_some());
        p.click("yes");
        assert!(!dir.join("gate_db.json").exists() && p.ui.backups.len() == 2);
        assert!(!p.can("delete:"));
        running.set(true);
        p.click("restore:1");
        assert!(matches!(p.ui.dialog, Some(Dialog::Note(_))));
        running.set(false);
        p.click("no");
        p.click("restore:1");
        p.click("yes");
        assert!(dir.join("gate_db.json").exists());
        p.picture("saves.bmp");
    }

    #[test]
    fn settings_change() {
        let (_, saves) = folder("settings");
        let mut p = Player::new(&saves, &|| false);
        p.click("page Settings");
        p.picture("settings.bmp");
        p.click("controls:touch");
        assert!(p.ui.settings.touch);
    }

    #[test]
    fn the_graphics_page_has_the_resolution_and_the_upscaler() {
        let (_, saves) = folder("graphics");
        let mut p = Player::new(&saves, &|| false);
        p.click("page Graphics");
        p.click("size:1");
        p.click("size:1");
        assert_eq!((p.ui.settings.width, p.ui.settings.height), (1600, 900));
        p.click("size:1");
        p.click("size:-1");
        assert_eq!(p.ui.settings.width, 1600);
        p.click("upscaler:");
        p.picture("list.bmp");
        // Those that the loader does not have cannot be chosen
        assert!(!p.can("upscale:dlss") && !p.can("upscale:fsr3") && !p.can("size:1"));
        p.click("upscale:fsr1");
        p.picture("graphics.bmp");
        assert_eq!(p.ui.settings.upscale, "fsr1-quality");
        // A click elsewhere, or Escape, closes the list and changes nothing
        p.click("upscaler:");
        p.draw(&[Event::Move(Some((1050.0, 270.0))), Event::Down]); // on the switch of the full screen
        p.draw(&[Event::Up]);
        p.draw(&[]);
        assert!(p.can("size:1") && !p.ui.settings.fullscreen);
        p.click("upscaler:");
        p.draw(&[Event::Key(27, false)]);
        p.draw(&[]);
        assert!(p.can("size:1") && p.ui.settings.upscale == "fsr1-quality");
        p.click("fullscreen:");
        assert!(p.ui.settings.fullscreen && !p.can("size:1"));
        p.picture("fullscreen.bmp");
        p.click("page Play");
        p.picture("play-upscaled.bmp");
        // With an older loader the choice stays, but does not count
        p.ui.checks.upscalers.clear();
        p.click("page Graphics");
        p.picture("old-loader.bmp");
        assert!(p.ui.upscaler().is_none() && p.ui.settings.upscale == "fsr1-quality");
        p.ui.checks.upscalers = vec!["fsr1-quality".into()];
        p.draw(&[]);
        p.click("upscaler:");
        p.click("upscale:");
        assert_eq!(p.ui.settings.upscale, "");
    }

    #[test]
    fn the_game_can_have_a_larger_picture_than_the_monitor() {
        let (_, saves) = folder("larger");
        let mut p = Player::new(&saves, &|| false);
        p.ui.checks.draw_size = true;
        p.ui.checks.upscalers = crate::settings::upscale_modes();
        p.click("page Graphics");
        p.click("fullscreen:");
        assert_eq!(p.ui.settings.full_size, None); // that of the monitor until another one is chosen
        p.click("size:1");
        assert_eq!(p.ui.settings.full_size, Some((2560, 1440)));
        p.picture("2k.bmp");
        p.click("size:1");
        p.click("upscaler:");
        p.click("upscale:fsr3");
        p.picture("4k.bmp");
        assert_eq!(p.ui.settings.full_size, Some((3840, 2160)));
        p.click("page Play");
        p.picture("play-4k.bmp");
        p.click("page Graphics");
        p.click("size:-1");
        p.click("size:-1");
        assert_eq!(p.ui.settings.full_size, None);
        p.click("size:-1");
        assert_eq!(p.ui.settings.full_size, Some((1600, 900)));
        // The window has a size of its own
        p.click("fullscreen:");
        assert_eq!((p.ui.settings.width, p.ui.settings.height), (1280, 720));
        p.click("size:-1");
        assert_eq!((p.ui.settings.width, p.ui.settings.height), (3840, 2160));
        p.picture("window-4k.bmp");
    }

    #[test]
    fn frame_generation_is_a_switch_with_fsr_3() {
        let (_, saves) = folder("frames");
        let mut p = Player::new(&saves, &|| false);
        p.ui.checks.upscalers = crate::settings::upscale_modes();
        p.ui.settings.upscale = "fsr3-quality".into();
        p.click("page Graphics");
        assert!(!p.can("frames:")); // an older loader
        p.picture("frames-old.bmp");
        p.ui.checks.frame_generation = true;
        p.draw(&[]);
        assert!(p.can("frames:") && !p.ui.settings.frame_generation);
        p.click("frames:");
        assert!(p.ui.settings.frame_generation);
        p.picture("frames.bmp");
        p.ui.checks.refresh = 60;
        p.picture("frames-60.bmp");
        p.ui.checks.refresh = 0;
        p.picture("frames-0.bmp");
        // With another upscaler it is off, but the choice stays
        p.click("upscaler:");
        p.click("upscale:fsr1");
        assert!(!p.can("frames:") && p.ui.settings.frame_generation);
        p.picture("frames-fsr1.bmp");
        p.click("upscaler:");
        p.click("upscale:fsr3");
        p.click("frames:");
        assert!(!p.ui.settings.frame_generation);
    }

    #[test]
    fn the_quality_of_the_upscaler_is_a_slider() {
        let (_, saves) = folder("quality");
        let mut p = Player::new(&saves, &|| false);
        p.ui.checks.upscalers = crate::settings::upscale_modes();
        p.click("page Graphics");
        assert!(!p.can("quality:quality")); // nothing to choose without an upscaler
        p.click("upscaler:");
        p.click("upscale:fsr3");
        assert_eq!(p.ui.settings.upscale, "fsr3-quality");
        p.click("quality:balanced");
        assert_eq!(p.ui.settings.upscale, "fsr3-balanced");
        p.click("quality:performance");
        p.picture("fsr3-performance.bmp");
        p.click("quality:balanced");
        // Pulled to the end, also when the mouse leaves the line
        let place = |p: &Player, id: &str| p.ui.buttons.iter().find(|b| b.0 == id).unwrap().1.centre();
        let (from, to) = (place(&p, "quality:balanced"), place(&p, "quality:native"));
        p.draw(&[Event::Move(Some(from)), Event::Down]);
        p.draw(&[Event::Move(Some((to.0, to.1 + 90.0)))]);
        p.draw(&[Event::Up]);
        assert_eq!(p.ui.settings.upscale, "fsr3-native");
        p.draw(&[Event::Move(Some(from))]); // let go: it stays
        p.picture("native.bmp");
        assert_eq!(p.ui.settings.upscale, "fsr3-native");
        // FSR 1 has no native mode, and takes the usual one; the others keep the quality
        p.click("upscaler:");
        p.click("upscale:fsr1");
        assert!(p.ui.settings.upscale == "fsr1-quality" && !p.can("quality:native"));
        p.click("quality:performance");
        p.picture("performance.bmp");
        p.click("upscaler:");
        p.click("upscale:sgsr");
        assert_eq!(p.ui.settings.upscale, "sgsr-performance");
        // A loader without some of them
        p.ui.settings.upscale = "fsr3-quality".into();
        p.ui.checks.upscalers.retain(|m| m != "fsr3-native");
        p.draw(&[]);
        p.picture("no-native.bmp");
        assert!(!p.can("quality:native") && p.can("quality:balanced"));
    }

    #[test]
    fn the_language_changes_at_once() {
        let (_, saves) = folder("language");
        let mut p = Player::new(&saves, &|| false);
        p.click("page Settings");
        assert_eq!(p.ui.tr("a", "b"), "b"); // Windows is in Spanish here
        p.click("language:1");
        assert_eq!((p.ui.settings.language.as_str(), p.ui.tr("a", "b")), ("es", "b"));
        p.click("language:1");
        assert_eq!((p.ui.settings.language.as_str(), p.ui.tr("a", "b")), ("en", "a"));
        p.picture("english.bmp");
        p.click("language:1");
        assert_eq!(p.ui.settings.language, "");
    }

    #[test]
    fn the_first_start_asks_for_the_game() {
        let (_, saves) = folder("first");
        let (dir, game) = phone("first");
        let running = Cell::new(true);
        let in_use = || running.get();
        let mut p = Player::with(&saves, &game, (false, false), &in_use);
        p.picture("first.bmp");
        assert!(!p.can("play") && !p.draw(&[Event::Key(13, false)]).play);
        assert_eq!(p.click("add:Apk").choose, None); // a game is open
        p.click("no");
        running.set(false);
        assert_eq!(p.click("add:Apk").choose, Some(Part::Apk));
        let add = |p: &mut Player, part, name: &str| {
            p.ui.chosen(part, dir.join(name));
            while p.ui.task.is_some() {
                p.draw(&[]);
            }
            p.draw(&[]);
        };
        add(&mut p, Part::Apk, "phone.apk");
        assert!(p.ui.dialog.is_some());
        p.picture("wrong.bmp");
        p.click("no");
        add(&mut p, Part::Apk, "game.apk");
        assert!(p.ui.dialog.is_none() && !p.can("add:Apk") && !p.can("play"));
        p.picture("half.bmp");
        assert_eq!(p.click("add:Data").choose, Some(Part::Data));
        add(&mut p, Part::Data, "phone-apk");
        assert!(p.ui.dialog.is_some());
        p.click("no");
        add(&mut p, Part::Data, "Android");
        assert!(p.can("play"));
        p.click("page Settings");
        p.draw(&[Event::Wheel(-100.0)]);
        p.draw(&[]);
        p.picture("change.bmp");
        assert_eq!(p.click("change:data").choose, Some(Part::Data));
    }

    #[test]
    fn it_plays_only_if_it_can() {
        let (dir, saves) = folder("play");
        let mut p = Player::new(&saves, &|| false);
        assert!(p.click("play").play);
        assert!(p.draw(&[Event::Key(13, false)]).play);
        assert!(p.click("close").close && p.click("minimise").minimise);
        assert!(p.draw(&[Event::Move(Some((400.0, 20.0))), Event::Down]).drag);
        fs::write(dir.join("gate_db.json"), "{\"avatars\"").unwrap();
        p.ui.refresh();
        p.draw(&[]);
        assert!(!p.can("play") && !p.draw(&[Event::Key(13, false)]).play);
        p.ui.checks =
            Checks { loader: false, python: false, upscalers: vec![], draw_size: false, frame_generation: false, refresh: 0 };
        p.picture("missing.bmp");
        assert!(!p.can("play"));
    }

    #[test]
    fn the_keyboard_is_enough() {
        let (_, saves) = folder("keys");
        let mut p = Player::new(&saves, &|| false);
        for _ in 0..10 {
            if p.ui.focus.as_deref() == Some("page Settings") {
                break;
            }
            p.draw(&[Event::Key(9, false)]);
        }
        let a = p.draw(&[Event::Key(13, false)]);
        assert!(p.ui.page == Page::Settings && !a.play);
    }

    #[test]
    fn a_long_list_scrolls_and_what_is_out_of_sight_cannot_be_clicked() {
        let (_, saves) = folder("scroll");
        (0..12).for_each(|n| saves.create(&format!("s{n:02}")).unwrap());
        let mut p = Player::new(&saves, &|| false);
        p.click("page Saves");
        p.click("choose:s11"); // below the window
        assert_eq!(p.ui.settings.save, "");
        p.draw(&[Event::Wheel(-100.0)]);
        p.draw(&[]);
        p.picture("scroll.bmp");
        p.click("choose:s11");
        assert_eq!(p.ui.settings.save, "s11");
        p.draw(&[Event::Wheel(100.0)]);
        p.draw(&[]);
        assert_eq!(p.ui.scroll, 0.0);
    }

    #[test]
    fn the_opening_ends_with_a_click() {
        let (_, saves) = folder("opening");
        let mut p = Player::new(&saves, &|| false);
        p.time = 0.5;
        p.draw(&[]);
        p.picture("opening.bmp");
        assert!(!p.can("play") && p.can("close"));
        p.draw(&[Event::Move(Some((980.0, 590.0))), Event::Down]);
        assert!(!p.draw(&[Event::Up]).play);
        assert!(p.can("play"));
    }

    /// `cargo test --release speed -- --ignored --nocapture`
    #[test]
    #[ignore]
    fn speed() {
        let (_, saves) = folder("speed");
        let mut p = Player::new(&saves, &|| false);
        for page in ["page Play", "page Saves"] {
            p.click(page);
            let start = std::time::Instant::now();
            for _ in 0..200 {
                p.draw(&[]);
            }
            println!("{page}: {:.2} ms a picture", start.elapsed().as_secs_f32() * 5.0);
        }
    }
}
