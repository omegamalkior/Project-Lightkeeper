//! Puts app.manifest in the program: the current look of buttons and lists, and real pixels on scaled screens.
fn main() {
    println!("cargo:rerun-if-changed=app.manifest");
    let manifest = std::path::Path::new(&std::env::var("CARGO_MANIFEST_DIR").unwrap()).join("app.manifest");
    println!("cargo:rustc-link-arg-bins=/MANIFEST:EMBED");
    println!("cargo:rustc-link-arg-bins=/MANIFESTINPUT:{}", manifest.display());
}
