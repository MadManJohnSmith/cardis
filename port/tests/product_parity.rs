//! Python<->Rust parity bridge for `port::product::parse_product` (#1302).
//!
//! When `PRODUCT_PARITY_DIR` names a directory, every `.bin` fixture in it is
//! decoded with [`port::product::parse_product`] and written next to it as
//! `.json`. Without the environment variable the test is inert, so a bare
//! `cargo test` never touches the filesystem.

use std::ffi::OsStr;

use port::product::parse_product;

#[test]
fn dump_products_for_parity() {
    let Ok(dir) = std::env::var("PRODUCT_PARITY_DIR") else {
        return;
    };
    let dir = std::path::PathBuf::from(dir);
    let mut entries: Vec<_> = std::fs::read_dir(&dir)
        .expect("read PRODUCT_PARITY_DIR")
        .filter_map(|e| e.ok().map(|entry| entry.path()))
        .filter(|path| path.extension() == Some(OsStr::new("bin")))
        .collect();
    entries.sort();

    for path in entries {
        let data = std::fs::read(&path).expect("read fixture bin");
        let payload = match parse_product(&data) {
            Ok(doc) => serde_json::json!({ "ok": true, "doc": doc }),
            Err(err) => serde_json::json!({
                "ok": false,
                "error_class": err.class,
                "detail": err.detail,
            }),
        };
        let out_path = path.with_extension("json");
        std::fs::write(
            &out_path,
            serde_json::to_string(&payload).expect("serialize product parity json"),
        )
        .expect("write parity json");
    }
}
