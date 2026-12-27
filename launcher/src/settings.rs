//! What the player chose in the window: runtime\launcher.ini, one `name=value` per line.
use std::fs;
use std::io;
use std::path::Path;

/// The ways of upscaling: the first half of the `--upscale` value of drloader, and the name in the window. The window
/// offers those that the loader that was built knows, and shows the others as not there yet.
pub const UPSCALERS: [(&str, &str); 4] = [("fsr3", "FSR 3.1"), ("fsr1", "FSR 1"), ("sgsr", "SGSR"), ("dlss", "DLSS")];

/// How much of the width and of the height the game draws: the second half of the value, and the ScreenScale of the loader
/// (docs/upscaling.md). From the least to the most.
pub const QUALITIES: [(&str, f32); 4] = [("performance", 0.5), ("balanced", 0.6), ("quality", 0.6667), ("native", 1.0)];

/// The engine gives FSR 3.1 a target of at most this many times the size that it draws (docs/fsr3.md)
pub const FSR3_LIMIT: f32 = 1.7;

/// All values of `--upscale` that the window can give
pub fn upscale_modes() -> Vec<String> {
    let all = UPSCALERS.iter().flat_map(|u| QUALITIES.iter().map(move |q| (u.0, q.0)));
    all.filter(|(way, quality)| has_quality(way, quality)).map(|(way, quality)| format!("{way}-{quality}")).collect()
}

/// Those that only enlarge have nothing to do at the full size
pub fn has_quality(way: &str, quality: &str) -> bool {
    quality != "native" || way == "fsr3"
}

/// The first is that of Windows
pub const LANGUAGES: [&str; 3] = ["", "es", "en"];

#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub width: u32,
    pub height: u32,
    pub fullscreen: bool,
    /// The size at which the game draws in full screen; None for that of the monitor
    pub full_size: Option<(u32, u32)>,
    /// The game's touch controls instead of its own mouse and keyboard controls
    pub touch: bool,
    /// The name of the save; empty for the main one
    pub save: String,
    /// One of `upscale_modes`, or empty
    pub upscale: String,
    /// A made picture between two of the game. It counts only with a mode of FSR 3.1.
    pub frame_generation: bool,
    /// "es", "en", or empty for that of Windows
    pub language: String,
}

impl Default for Settings {
    fn default() -> Settings {
        Settings {
            width: 1280,
            height: 720,
            fullscreen: false,
            full_size: None,
            touch: false,
            save: String::new(),
            upscale: String::new(),
            frame_generation: false,
            language: String::new(),
        }
    }
}

/// WIDTHxHEIGHT, within the limits of `drloader --draw-size`
fn size(text: &str) -> Option<(u32, u32)> {
    let (w, h) = text.split_once('x')?;
    Some((w.parse().ok()?, h.parse().ok()?)).filter(|(w, h)| (320..=7680).contains(w) && (200..=4320).contains(h))
}

impl Settings {
    /// Lines that make no sense are left out: the file may be edited by hand.
    fn parse(text: &str) -> Settings {
        let mut s = Settings::default();
        for (name, value) in text.lines().filter_map(|l| l.split_once('=')) {
            let value = value.trim();
            match name.trim() {
                "size" => {
                    if let Some(size) = size(value) {
                        (s.width, s.height) = size;
                    }
                }
                "full_size" => s.full_size = size(value),
                "fullscreen" => s.fullscreen = value == "yes",
                "controls" => s.touch = value == "touch",
                "save" => s.save = value.into(),
                "upscale" => s.upscale = value.into(),
                "frame_generation" => s.frame_generation = value == "yes",
                "language" if LANGUAGES.contains(&value) => s.language = value.into(),
                _ => {}
            }
        }
        s
    }

    fn text(&self) -> String {
        format!(
            "size={}x{}\nfullscreen={}\nfull_size={}\ncontrols={}\nsave={}\nupscale={}\nframe_generation={}\nlanguage={}\n",
            self.width,
            self.height,
            if self.fullscreen { "yes" } else { "no" },
            self.full_size.map(|(w, h)| format!("{w}x{h}")).unwrap_or_default(),
            if self.touch { "touch" } else { "mouse" },
            self.save,
            self.upscale,
            if self.frame_generation { "yes" } else { "no" },
            self.language
        )
    }

    /// `system`: is Windows in Spanish?
    pub fn spanish(&self, system: bool) -> bool {
        if self.language.is_empty() {
            system
        } else {
            self.language == "es"
        }
    }

    pub fn load(file: &Path) -> Settings {
        fs::read_to_string(file).map(|t| Settings::parse(&t)).unwrap_or_default()
    }

    pub fn store(&self, file: &Path) -> io::Result<()> {
        let new = file.with_extension("ini.tmp");
        fs::write(&new, self.text())?;
        fs::rename(new, file)
    }

    /// The options for drloader. Those of the command line win: a size there also means a window.
    /// `upscalers`: the modes that the loader knows. With another one it would refuse to start.
    /// `draw_size`: the size of the monitor, if the loader can draw at another size than that of the window.
    /// `frame_generation`: the loader has it.
    pub fn game_options(
        &self,
        given: &[String],
        touch_given: bool,
        upscalers: &[String],
        draw_size: Option<(u32, u32)>,
        frame_generation: bool,
    ) -> Vec<String> {
        let has = |names: &[&str]| given.iter().any(|a| names.contains(&a.as_str()));
        let mut list: Vec<String> = Vec::new();
        if !has(&["--width", "--height", "--fullscreen"]) {
            let (w, h) = (self.width, self.height);
            let draw = if self.fullscreen {
                list.push("--fullscreen".into()); // the window has the size of the monitor
                self.full_size.filter(|size| draw_size.is_some_and(|monitor| monitor != *size))
            } else {
                // The loader makes the window for it as large as fits
                draw_size.filter(|monitor| w >= monitor.0 || h >= monitor.1).map(|_| (w, h))
            };
            if has(&["--draw-size"]) {
            } else if let Some((w, h)) = draw {
                list.extend(["--draw-size".into(), format!("{w}x{h}")]);
            } else if !self.fullscreen {
                list.extend(["--width".into(), w.to_string(), "--height".into(), h.to_string()]);
            }
        }
        if !touch_given && !has(&["--mouse", "--touch-keys"]) {
            list.push(if self.touch { "--touch-keys" } else { "--mouse" }.into());
        }
        if !has(&["--upscale"]) && upscalers.contains(&self.upscale) {
            list.extend(["--upscale".into(), self.upscale.clone()]);
        }
        let mode = |args: &[String]| args.iter().rposition(|a| a == "--upscale").and_then(|n| args.get(n + 1).cloned());
        let fsr3 = mode(given).or_else(|| mode(&list)).is_some_and(|mode| mode.starts_with("fsr3-"));
        if self.frame_generation && frame_generation && fsr3 && !has(&["--frame-generation", "--frame-generation-always"]) {
            list.push("--frame-generation".into());
        }
        list.extend_from_slice(given);
        list
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_stored_is_read_again() {
        let s = Settings {
            width: 1920,
            height: 1080,
            fullscreen: true,
            full_size: Some((3840, 2160)),
            touch: true,
            save: "Año 2 = x".into(),
            upscale: "a".into(),
            frame_generation: true,
            language: "en".into(),
        };
        assert_eq!(Settings::parse(&s.text()), s);
    }

    #[test]
    fn nonsense_is_left_out() {
        for text in [
            "",
            "size=",
            "size=x",
            "size=0x0",
            "size=99999x1",
            "size=-1x5\nhello\n=\n",
            "fullscreen=\u{0}",
            "language=xx",
            "full_size=4K",
        ] {
            assert_eq!(Settings::parse(text), Settings::default(), "{text:?}");
        }
    }

    #[test]
    fn the_modes_are_those_of_the_loader() {
        let modes = upscale_modes();
        assert_eq!(modes.len(), 13);
        assert!(modes.contains(&"fsr3-native".into()) && modes.contains(&"sgsr-balanced".into()));
        assert!(!modes.contains(&"fsr1-native".into()));
    }

    #[test]
    fn the_command_line_wins() {
        let list = |s: &Settings, given: &[&str], touch| {
            s.game_options(&given.iter().map(|a| a.to_string()).collect::<Vec<_>>(), touch, &["fsr3-quality".into()], None, true)
        };
        let s = Settings::default();
        assert_eq!(list(&s, &[], false), ["--width", "1280", "--height", "720", "--mouse"]);
        assert_eq!(list(&s, &["--fullscreen", "--touch-keys"], false), ["--fullscreen", "--touch-keys"]);
        let s = Settings { fullscreen: true, touch: true, upscale: "untested".into(), ..s };
        assert_eq!(list(&s, &[], false), ["--fullscreen", "--touch-keys"]);
        assert_eq!(list(&s, &["--width", "800"], true), ["--width", "800"]);
        let s = Settings { upscale: "fsr3-quality".into(), ..Settings::default() };
        assert_eq!(list(&s, &["--fullscreen"], true), ["--upscale", "fsr3-quality", "--fullscreen"]);
        assert!(!s.game_options(&[], false, &["fsr1-quality".into()], None, true).contains(&"--upscale".into()));
    }

    #[test]
    fn frame_generation_goes_with_fsr_3() {
        let has = |s: &Settings, given: &[&str], known| {
            let given: Vec<_> = given.iter().map(|a| a.to_string()).collect();
            let list = s.game_options(&given, true, &["fsr3-quality".into(), "fsr1-quality".into()], None, known);
            list.iter().filter(|a| *a == "--frame-generation").count()
        };
        let s = Settings { frame_generation: true, upscale: "fsr3-quality".into(), ..Settings::default() };
        assert_eq!(has(&s, &[], true), 1);
        assert_eq!(has(&s, &[], false), 0); // an older loader would refuse to start
        assert_eq!(has(&s, &["--frame-generation"], true), 1);
        assert_eq!(has(&s, &["--upscale", "fsr1-quality"], true), 0);
        assert_eq!(has(&Settings { frame_generation: false, ..s.clone() }, &[], true), 0);
        for upscale in ["", "fsr1-quality", "fsr3-native"] {
            assert_eq!(has(&Settings { upscale: upscale.into(), ..s.clone() }, &[], true), 0, "{upscale}");
            // or not known
        }
    }

    #[test]
    fn the_game_can_draw_more_than_the_monitor_has() {
        let list = |s: &Settings, given: &[&str], monitor| {
            s.game_options(&given.iter().map(|a| a.to_string()).collect::<Vec<_>>(), true, &[], monitor, true)
        };
        let monitor = Some((1920, 1080));
        let s = Settings { fullscreen: true, full_size: Some((3840, 2160)), ..Settings::default() };
        assert_eq!(list(&s, &[], monitor), ["--fullscreen", "--draw-size", "3840x2160"]);
        assert_eq!(list(&s, &[], Some((3840, 2160))), ["--fullscreen"]);
        assert_eq!(list(&s, &[], None), ["--fullscreen"]); // an older loader would refuse to start
        assert_eq!(list(&s, &["--draw-size", "640x360"], monitor), ["--fullscreen", "--draw-size", "640x360"]);
        // The size of the window is another setting
        let s = Settings { fullscreen: false, ..s };
        assert_eq!(list(&s, &[], monitor), ["--width", "1280", "--height", "720"]);
        let s = Settings { width: 2560, height: 1440, ..s };
        assert_eq!(list(&s, &[], monitor), ["--draw-size", "2560x1440"]);
        assert_eq!(list(&s, &[], None), ["--width", "2560", "--height", "1440"]);
        assert_eq!(list(&s, &["--draw-size", "640x360"], monitor), ["--draw-size", "640x360"]);
    }
}
