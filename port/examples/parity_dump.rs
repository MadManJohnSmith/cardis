//! Maintainer harness for `scripts/triage/parity_unmeasured.py`: print the
//! native document as one JSON line, for comparison with the Python twin.
//!
//! ```text
//! parity_dump bytemap <file>
//! parity_dump product <file>
//! parity_dump spectree <file>
//! ```

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[2]).expect("input file");
    let document = match args[1].as_str() {
        "bytemap" => port::byte_map::map_document_bytes(&data).to_dict(),
        "product" => match port::product::parse_product(&data) {
            Ok(doc) => serde_json::to_value(doc).expect("the document serializes"),
            Err(refusal) => serde_json::json!({ "error": refusal.class }),
        },
        "spectree" => {
            serde_json::to_value(port::parametric::spec_tree::scan_spec_tree(&data).to_document())
                .expect("the document serializes")
        }
        other => panic!("unknown mode {other}"),
    };
    println!("{document}");
}
