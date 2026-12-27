//! The saves: files that the server writes (DRGATE_DB). The main one is runtime\gate_db.json, the others are
//! runtime\saves\NAME.json. Backups are runtime\saves\backups\NAME\TIME.json, with MAIN as the name of the main one.
//! Nothing here removes a save: one that is deleted or replaced goes to the backups.
use crate::json::Json;
use crate::win;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::os::windows::fs::MetadataExt;
use std::path::{Path, PathBuf};

const MAIN: &str = "gate_db";
const EMPTY: &str = "{\"avatars\": {}}";

#[derive(Debug, PartialEq)]
pub enum State {
    /// No character yet: the game begins with making one
    Empty,
    Characters(Vec<String>),
    /// Not a save, or a broken one
    Unreadable,
}

pub struct Save {
    /// Empty for the main one
    pub name: String,
    pub state: State,
    /// Local time of the last change, if there is a file
    pub time: Option<String>,
}

pub struct Backup {
    pub save: String,
    pub time: String,
    pub state: State,
    path: PathBuf,
}

pub struct Saves {
    runtime: PathBuf,
}

fn read(path: &Path) -> State {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return State::Empty,
        Err(_) => return State::Unreadable,
    };
    match Json::parse(&text).as_ref().and_then(|j| j.get("avatars")) {
        Some(Json::Object(list)) if list.is_empty() => State::Empty,
        Some(Json::Object(list)) => State::Characters(
            list.iter()
                .map(|(_, a)| match a.get("name") {
                    Some(Json::Text(name)) if !name.is_empty() => name.clone(),
                    _ => "?".into(),
                })
                .collect(),
        ),
        _ => State::Unreadable,
    }
}

fn json_files(dir: &Path) -> Vec<(String, PathBuf)> {
    let entries = fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path());
    entries
        .filter(|p| p.is_file() && p.extension().is_some_and(|e| e.eq_ignore_ascii_case("json")))
        .filter_map(|p| Some((p.file_stem()?.to_str()?.to_string(), p)))
        .collect()
}

/// A name that Windows takes as a file name and that is not used for something else
pub fn valid_name(name: &str) -> bool {
    let device = name.split('.').next().unwrap_or("").trim_end().to_uppercase();
    let numbered =
        |d: &str| device.strip_prefix(d).is_some_and(|n| n.chars().count() == 1 && !n.starts_with(|c: char| c.is_alphabetic()));
    !name.is_empty()
        && name.chars().count() <= 40
        && name.trim() == name
        && !name.ends_with('.')
        && !name.contains(|c: char| c.is_control() || "<>:\"/\\|?*".contains(c))
        && !["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"].contains(&device.as_str())
        && !numbered("COM")
        && !numbered("LPT")
        && !name.eq_ignore_ascii_case(MAIN)
}

impl Saves {
    pub fn new(runtime: &Path) -> Saves {
        Saves { runtime: runtime.into() }
    }

    pub fn path(&self, name: &str) -> PathBuf {
        if name.is_empty() {
            return self.runtime.join(format!("{MAIN}.json"));
        }
        self.runtime.join("saves").join(format!("{name}.json"))
    }

    pub fn exists(&self, name: &str) -> bool {
        name.is_empty() || (valid_name(name) && self.path(name).is_file())
    }

    /// The main one is always there, also without a file.
    pub fn list(&self) -> Vec<Save> {
        let mut others: Vec<String> =
            json_files(&self.runtime.join("saves")).into_iter().map(|(name, _)| name).filter(|n| valid_name(n)).collect();
        others.sort_by_key(|n| n.to_lowercase());
        std::iter::once(String::new())
            .chain(others)
            .map(|name| {
                let path = self.path(&name);
                let time = fs::metadata(&path).ok().map(|m| win::local_time(m.last_write_time()));
                Save { state: read(&path), name, time }
            })
            .collect()
    }

    /// The newest first
    pub fn backups(&self) -> Vec<Backup> {
        let folders = fs::read_dir(self.runtime.join("saves").join("backups")).into_iter().flatten().flatten();
        let mut list = Vec::new();
        for folder in folders {
            let Ok(folder_name) = folder.file_name().into_string() else { continue };
            let save = if folder_name == MAIN { String::new() } else { folder_name };
            if save.is_empty() || valid_name(&save) {
                let files = json_files(&folder.path()).into_iter();
                list.extend(files.map(|(time, path)| Backup { save: save.clone(), time, state: read(&path), path }));
            }
        }
        list.sort_by(|a, b| b.time.cmp(&a.time));
        list
    }

    pub fn create(&self, name: &str) -> io::Result<()> {
        let path = self.path(name);
        fs::create_dir_all(self.runtime.join("saves"))?;
        OpenOptions::new().write(true).create_new(true).open(path)?.write_all(EMPTY.as_bytes())
    }

    /// A file name for a backup that is not taken
    fn backup_path(&self, name: &str) -> io::Result<PathBuf> {
        let dir = self.runtime.join("saves").join("backups").join(if name.is_empty() { MAIN } else { name });
        fs::create_dir_all(&dir)?;
        let now = win::now().replace(':', ".");
        let mut path = dir.join(format!("{now}.json"));
        for n in 2.. {
            if !path.exists() {
                break;
            }
            path = dir.join(format!("{now} ({n}).json"));
        }
        Ok(path)
    }

    pub fn back_up(&self, name: &str) -> io::Result<()> {
        let to = self.backup_path(name)?;
        let part = to.with_extension("tmp"); // half a copy is not a backup
        fs::copy(self.path(name), &part)?;
        fs::rename(part, to)
    }

    /// The save goes to the backups.
    pub fn delete(&self, name: &str) -> io::Result<()> {
        fs::rename(self.path(name), self.backup_path(name)?)
    }

    /// The save that is there now goes to the backups. The backup stays.
    pub fn restore(&self, backup: &Backup) -> io::Result<()> {
        if read(&backup.path) == State::Unreadable {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let path = self.path(&backup.save);
        let part = path.with_extension("restore.tmp");
        fs::copy(&backup.path, &part)?;
        if path.exists() {
            let old = self.backup_path(&backup.save)?;
            fs::rename(&path, &old)?;
            return fs::rename(&part, &path).inspect_err(|_| {
                let _ = fs::rename(&old, &path);
            });
        }
        fs::rename(part, path)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(test: &str) -> Saves {
        let dir = std::env::temp_dir().join(format!("lightkeeper-saves-{}-{test}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        Saves::new(&dir)
    }

    fn write(saves: &Saves, name: &str, character: &str) {
        fs::write(saves.path(name), format!("{{\"avatars\": {{\"1\": {{\"name\": \"{character}\"}}}}}}")).unwrap();
    }

    fn character(name: &str) -> State {
        State::Characters(vec![name.into()])
    }

    #[test]
    fn a_new_save_is_empty_and_does_not_replace_another() {
        let s = folder("new");
        assert_eq!(s.list().len(), 1);
        assert!(s.list()[0].time.is_none());
        s.create("Año 2").unwrap();
        assert_eq!(read(&s.path("Año 2")), State::Empty);
        write(&s, "Año 2", "A");
        assert!(s.create("año 2").is_err());
        assert_eq!(s.list()[1].state, character("A"));
        assert!(s.exists("Año 2") && s.exists("") && !s.exists("other") && !s.exists(r"..\gate_db"));
    }

    #[test]
    fn a_deleted_save_comes_back() {
        for name in ["", "second"] {
            let s = folder(&format!("delete{name}"));
            s.create("other").unwrap();
            write(&s, name, "A");
            s.delete(name).unwrap();
            assert!(!s.path(name).exists());
            let b = s.backups();
            assert_eq!((b.len(), b[0].save.as_str(), &b[0].state), (1, name, &character("A")));
            s.restore(&b[0]).unwrap();
            assert_eq!(read(&s.path(name)), character("A"));
            assert_eq!(s.backups().len(), 1);
            assert!(s.delete("missing").is_err());
        }
    }

    #[test]
    fn restoring_keeps_what_was_there() {
        let s = folder("restore");
        write(&s, "", "old");
        s.back_up("").unwrap();
        s.back_up("").unwrap(); // in the same second: another name
        write(&s, "", "new");
        let b = s.backups();
        assert_eq!(b.len(), 2);
        s.restore(&b[1]).unwrap();
        assert_eq!(read(&s.path("")), character("old"));
        assert_eq!(s.backups().iter().filter(|b| b.state == character("new")).count(), 1);
    }

    #[test]
    fn a_broken_backup_changes_nothing() {
        let s = folder("broken");
        write(&s, "", "good");
        s.back_up("").unwrap();
        let b = s.backups();
        fs::write(&b[0].path, "{\"avatars\": {\"1\"").unwrap();
        assert!(s.restore(&b[0]).is_err());
        assert_eq!(read(&s.path("")), character("good"));
        assert_eq!(s.backups().len(), 1);
    }

    #[test]
    fn names() {
        for good in ["a", "Año 2", "Ana - prueba", "v1.2", "COMMON", "común"] {
            assert!(valid_name(good), "{good}");
        }
        for bad in [
            "",
            " a",
            "a ",
            "a.",
            "..",
            r"a\b",
            "a/b",
            "a:b",
            "nul",
            "NUL.x",
            "com1",
            "LPT9.a",
            "Gate_DB",
            "a\nb",
            &"x".repeat(41),
        ] {
            assert!(!valid_name(bad), "{bad}");
        }
    }
}
