//! The player's own copy of the game, in dump\: the APK with its native libraries, and the data folder. The APK is copied.
//! The data folder is about 20 GB, so it is only linked (a junction): the game reads it where it is.
use crate::win;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;
use std::thread::{spawn, JoinHandle};

const PACKAGE: &str = "com.netease.g108na";
const PATCHES: &str = "files/LocalData/Patch";

/// Why a copy cannot be used
#[derive(Debug)]
pub enum Problem {
    NotAnApk,
    /// No x86_64 libraries in it: only for phones, or only a part of the installed game
    NoLibraries,
    NotTheData,
    /// Windows only links folders of its own disks
    Network,
    Failed(io::Error),
}

impl From<io::Error> for Problem {
    fn from(e: io::Error) -> Problem {
        Problem::Failed(e)
    }
}

#[derive(Clone)]
pub struct Game {
    dump: PathBuf,
    runtime: PathBuf,
}

/// The work on the APK, which takes a while on a hard disk
pub struct Task {
    percent: Arc<AtomicU32>,
    thread: JoinHandle<Result<(), Problem>>,
}

impl Task {
    pub fn percent(&self) -> u32 {
        self.percent.load(Ordering::Relaxed)
    }

    pub fn is_finished(&self) -> bool {
        self.thread.is_finished()
    }

    pub fn result(self) -> Result<(), Problem> {
        self.thread.join().unwrap_or_else(|_| Err(io::Error::other("the copy stopped").into()))
    }
}

impl Game {
    pub fn new(dump: &Path, runtime: &Path) -> Game {
        Game { dump: dump.into(), runtime: runtime.into() }
    }

    pub fn has_apk(&self) -> bool {
        self.dump.join("apk/base.apk").is_file() && self.dump.join("apk/lib/x86_64/libGame.so").is_file()
    }

    pub fn has_data(&self) -> bool {
        is_data(&self.data())
    }

    fn data(&self) -> PathBuf {
        self.dump.join("data").join(PACKAGE)
    }

    /// Where the data folder really is, if it is only linked
    pub fn linked_data(&self) -> Option<PathBuf> {
        fs::symlink_metadata(self.data()).ok().filter(|m| m.is_symlink())?;
        fs::canonicalize(self.data()).ok().map(|p| plain(&p))
    }

    pub fn start_apk(&self, apk: PathBuf) -> Task {
        let (game, percent) = (self.clone(), Arc::new(AtomicU32::new(0)));
        let progress = percent.clone();
        Task { percent, thread: spawn(move || game.add_apk(&apk, &progress)) }
    }

    /// Copies the APK and takes the libraries out of it. The new files get their names when all of them are there.
    fn add_apk(&self, apk: &Path, percent: &AtomicU32) -> Result<(), Problem> {
        let names = names_in_zip(apk).map_err(|e| match e.kind() {
            io::ErrorKind::InvalidData | io::ErrorKind::UnexpectedEof => Problem::NotAnApk,
            _ => Problem::Failed(e),
        })?;
        if !names.iter().any(|n| n == "lib/x86_64/libGame.so") {
            return Err(Problem::NoLibraries);
        }
        let folder = self.dump.join("apk");
        fs::create_dir_all(folder.join("lib"))?;
        let (base, libraries) = (folder.join("base.apk"), folder.join("lib/x86_64"));
        let (new_base, new_libraries) = (folder.join("base.apk.new"), folder.join("lib/x86_64.new"));
        let in_place = base.is_file() && fs::canonicalize(&base)? == fs::canonicalize(apk)?;
        // Only this program makes these two, and an earlier try may have left them
        let clean = || {
            let _ = fs::remove_file(&new_base);
            let _ = fs::remove_dir_all(&new_libraries);
        };
        clean();
        let made = (|| {
            if !in_place {
                copy(apk, &new_base, percent)?;
            }
            fs::create_dir(&new_libraries)?;
            // The tar of Windows opens zip files. Short names from the folder itself: it is not good at accents.
            let tar = Path::new(&std::env::var_os("SystemRoot").unwrap_or("C:\\Windows".into())).join("System32\\tar.exe");
            let out = Command::new(tar)
                .args(["-xf", if in_place { "base.apk" } else { "base.apk.new" }, "-C", "lib/x86_64.new"])
                .args(["--strip-components", "2", "lib/x86_64/*"])
                .current_dir(&folder)
                .creation_flags(crate::CREATE_NO_WINDOW)
                .stdin(Stdio::null())
                .output()?;
            if !out.status.success() || !new_libraries.join("libGame.so").is_file() {
                return Err(io::Error::other(format!("tar.exe: {}", String::from_utf8_lossy(&out.stderr).trim())));
            }
            set_aside(&libraries)?;
            fs::rename(&new_libraries, &libraries)?;
            if !in_place {
                set_aside(&base)?;
                fs::rename(&new_base, &base)?;
            }
            Ok(())
        })();
        if made.is_err() {
            clean();
        }
        made.map_err(Problem::Failed)
    }

    /// Links the data folder that is in, or around, the chosen one
    pub fn add_data(&self, chosen: &Path) -> Result<(), Problem> {
        let target = plain(&fs::canonicalize(find_data(chosen).ok_or(Problem::NotTheData)?)?);
        if target.to_string_lossy().starts_with(r"\\") {
            return Err(Problem::Network);
        }
        let link = self.data();
        if fs::canonicalize(&link).is_ok_and(|now| plain(&now) == target) {
            return Ok(());
        }
        fs::create_dir_all(self.dump.join("data"))?;
        // Removes a link, never what it leads to, or an empty folder. Anything else is kept under another name.
        if fs::remove_dir(&link).is_err() {
            set_aside(&link)?;
        }
        win::link_folder(&link, &target)?;
        Ok(self.forget_patch_indexes()?)
    }

    /// The game writes these again in runtime\, where they hide those of the new data (CONTRIBUTING.md, 3.2)
    fn forget_patch_indexes(&self) -> io::Result<()> {
        let Ok(folder) = fs::read_dir(self.runtime.join("external").join(PATCHES)) else { return Ok(()) };
        let old = self.runtime.join("old-patch-indexes").join(win::now().replace(':', "."));
        for file in folder.flatten().filter(|f| f.path().extension().is_some_and(|e| e == "mpkinfo")) {
            fs::create_dir_all(&old)?;
            fs::rename(file.path(), old.join(file.file_name()))?;
        }
        Ok(())
    }
}

/// Without the \\?\ of canonicalize
fn plain(path: &Path) -> PathBuf {
    let text = path.to_string_lossy();
    match text.strip_prefix(r"\\?\UNC\") {
        Some(rest) => format!(r"\\{rest}").into(),
        None => text.strip_prefix(r"\\?\").unwrap_or(&text).into(),
    }
}

/// The game has downloaded its files there
fn is_data(folder: &Path) -> bool {
    fs::read_dir(folder.join(PATCHES))
        .is_ok_and(|files| files.flatten().any(|f| f.path().extension().is_some_and(|e| e == "mpk")))
}

/// Players may choose the folder itself, one above it (data, Android, a whole copy), or `files` in it
fn find_data(chosen: &Path) -> Option<PathBuf> {
    let below = ["", PACKAGE, "data", "Android/data"].map(|d| if d.is_empty() { chosen.into() } else { chosen.join(d) });
    let deeper = below.iter().map(|d: &PathBuf| d.join(PACKAGE));
    below.iter().cloned().chain(deeper).chain(chosen.parent().map(Path::to_path_buf)).find(|d| is_data(d))
}

/// Gives what is there another name: nothing of the player is deleted
fn set_aside(path: &Path) -> io::Result<()> {
    if fs::symlink_metadata(path).is_err() {
        return Ok(());
    }
    let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
    let free = (1..).map(|n| path.with_file_name(format!("{name}.old{n}"))).find(|p| fs::symlink_metadata(p).is_err());
    fs::rename(path, free.unwrap())
}

fn copy(from: &Path, to: &Path, percent: &AtomicU32) -> io::Result<()> {
    let (mut from, mut to) = (File::open(from)?, File::create(to)?);
    let whole = from.metadata()?.len().max(1);
    let (mut part, mut done) = (vec![0; 4 << 20], 0);
    loop {
        let n = from.read(&mut part)?;
        if n == 0 {
            break;
        }
        to.write_all(&part[..n])?;
        done += n as u64;
        percent.store((done * 100 / whole) as u32, Ordering::Relaxed);
    }
    if done != whole {
        return Err(io::ErrorKind::UnexpectedEof.into());
    }
    to.sync_all()
}

/// The names in the directory at the end of a zip file, which is what an APK is
fn names_in_zip(path: &Path) -> io::Result<Vec<String>> {
    let bad = || io::Error::from(io::ErrorKind::InvalidData);
    let mut file = File::open(path)?;
    let size = file.metadata()?.len();
    let mut end = vec![0; size.min(22 + 0xFFFF) as usize];
    file.seek(SeekFrom::Start(size - end.len() as u64))?;
    file.read_exact(&mut end)?;
    let at = end.windows(4).rposition(|w| w == b"PK\x05\x06").filter(|at| at + 22 <= end.len()).ok_or_else(bad)?;
    let number = |b: &[u8], at: usize| u32::from_le_bytes(b[at..at + 4].try_into().unwrap());
    let (length, start) = (number(&end, at + 12) as u64, number(&end, at + 16) as u64);
    if start + length > size {
        return Err(bad());
    }
    let mut list = vec![0; length as usize];
    file.seek(SeekFrom::Start(start))?;
    file.read_exact(&mut list)?;
    let (mut names, mut rest) = (Vec::new(), &list[..]);
    while rest.len() >= 46 && rest.starts_with(b"PK\x01\x02") {
        let short = |at: usize| u16::from_le_bytes([rest[at], rest[at + 1]]) as usize;
        let (name, more) = (short(28), short(30) + short(32));
        names.push(String::from_utf8_lossy(rest.get(46..46 + name).ok_or_else(bad)?).into_owned());
        rest = rest.get(46 + name + more..).ok_or_else(bad)?;
    }
    Ok(names)
}

#[cfg(test)]
pub mod tests {
    use super::*;

    /// A folder with an accent and a space, as players have them, with a made-up phone in it
    pub fn phone(test: &str) -> (PathBuf, Game) {
        let dir = std::env::temp_dir().join(format!("lightkeeper-game-{}-{test} ñ", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let patches = dir.join("Android/data").join(PACKAGE).join(PATCHES);
        fs::create_dir_all(&patches).unwrap();
        fs::write(patches.join("Patch.mpk"), "data").unwrap();
        for (apk, library) in [("game.apk", "x86_64/libGame.so"), ("phone.apk", "arm64-v8a/libGame.so")] {
            let build = dir.join(apk.replace('.', "-"));
            let library = build.join("lib").join(library);
            fs::create_dir_all(library.parent().unwrap()).unwrap();
            fs::write(library, "a library ".repeat(1000)).unwrap();
            fs::write(build.join("x.txt"), "x").unwrap();
            let done = Command::new("C:\\Windows\\System32\\tar.exe")
                .args(["-a", "-cf", "made.zip", "lib", "x.txt"])
                .current_dir(&build)
                .status();
            assert!(done.unwrap().success());
            fs::rename(build.join("made.zip"), dir.join(apk)).unwrap();
        }
        let game = Game::new(&dir.join("dump"), &dir.join("runtime"));
        (dir, game)
    }

    #[test]
    fn the_apk_is_copied_and_its_libraries_taken_out() {
        let (dir, game) = phone("apk");
        assert!(!game.has_apk());
        let task = game.start_apk(dir.join("game.apk"));
        task.result().unwrap();
        assert!(game.has_apk());
        let apk = dir.join("dump/apk");
        assert_eq!(fs::read(apk.join("base.apk")).unwrap(), fs::read(dir.join("game.apk")).unwrap());
        assert_eq!(fs::read_to_string(apk.join("lib/x86_64/libGame.so")).unwrap(), "a library ".repeat(1000));
        assert!(!apk.join("base.apk.new").exists() && !apk.join("lib/x86_64.new").exists());
        // Again, from the place itself: the old libraries are kept
        fs::write(apk.join("lib/x86_64/mine.txt"), "").unwrap();
        game.start_apk(apk.join("base.apk")).result().unwrap();
        assert!(game.has_apk() && apk.join("lib/x86_64.old1/mine.txt").exists() && !apk.join("base.apk.old1").exists());
    }

    #[test]
    fn other_files_are_refused() {
        let (dir, game) = phone("refused");
        fs::write(dir.join("text.apk"), "hello").unwrap();
        fs::write(dir.join("empty.apk"), "").unwrap();
        // The directory at the end is fine, the library is not
        let mut broken = fs::read(dir.join("game.apk")).unwrap();
        let at = broken.windows(9).position(|w| w == b"libGame.s").unwrap() + 30;
        broken[at..at + 20].fill(0x55);
        fs::write(dir.join("broken.apk"), broken).unwrap();
        let add = |name: &str| game.start_apk(dir.join(name)).result().unwrap_err();
        assert!(matches!(add("text.apk"), Problem::NotAnApk) && matches!(add("empty.apk"), Problem::NotAnApk));
        assert!(matches!(add("phone.apk"), Problem::NoLibraries));
        assert!(matches!(add("broken.apk"), Problem::Failed(_)) && matches!(add("none.apk"), Problem::Failed(_)));
        assert!(!game.has_apk() && !dir.join("dump/apk/base.apk.new").exists());
        assert!(matches!(game.add_data(&dir.join("runtime")), Err(Problem::NotTheData)));
    }

    #[test]
    fn the_data_is_linked_from_any_folder_near_it() {
        let (dir, game) = phone("data");
        let real = dir.join("Android/data").join(PACKAGE);
        for near in ["", "Android", "Android/data", "Android/data/com.netease.g108na", "Android/data/com.netease.g108na/files"] {
            assert_eq!(find_data(&dir.join(near)).map(|p| fs::canonicalize(p).unwrap()), fs::canonicalize(&real).ok(), "{near}");
        }
        let indexes = dir.join("runtime/external").join(PATCHES);
        fs::create_dir_all(&indexes).unwrap();
        fs::write(indexes.join("Patch.mpkinfo"), "old").unwrap();
        // A copy that was not finished
        fs::create_dir_all(game.data().join("files")).unwrap();
        assert!(!game.has_data());
        game.add_data(&dir.join("Android")).unwrap();
        assert!(game.has_data() && game.linked_data() == Some(plain(&fs::canonicalize(&real).unwrap())));
        assert!(dir.join("dump/data/com.netease.g108na.old1/files").is_dir() && !indexes.join("Patch.mpkinfo").exists());
        // Another one: the first keeps its files
        let other = dir.join("other");
        fs::create_dir_all(other.join(PATCHES)).unwrap();
        fs::write(other.join(PATCHES).join("Patch.mpk"), "").unwrap();
        game.add_data(&other).unwrap();
        assert!(is_data(&real) && game.linked_data() == Some(plain(&fs::canonicalize(&other).unwrap())));
        // It is gone, and is chosen again
        fs::rename(&other, dir.join("moved")).unwrap();
        assert!(!game.has_data());
        game.add_data(&dir.join("moved")).unwrap();
        assert!(game.has_data());
    }
}
