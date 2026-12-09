use std::fs;
use std::io;
use std::path::Path;

use super::{Measurement, measure};

struct Source {
    path: &'static str,
    text: &'static str,
}

const FILES: &[Source] = &[
    Source {
        path: "src/main.rs",
        text: "mod a; mod b; #[path = \"other/c.rs\"] mod c;
         mod inline { mod d; #[path = \"e.rs\"] mod renamed; }
         mod r#broken; mod missing;
         #[cfg(test)] mod tests;
         fn main() { if a {} }",
    },
    Source {
        path: "src/a.rs",
        text: "mod child; fn a() {}",
    },
    Source {
        path: "src/a/child.rs",
        text: "fn a_child() {}",
    },
    Source {
        path: "src/b/mod.rs",
        text: "mod child; fn b() {}",
    },
    Source {
        path: "src/b/child.rs",
        text: "fn b_child() {}",
    },
    Source {
        path: "src/other/c.rs",
        text: "mod child; fn c() {}",
    },
    Source {
        path: "src/other/child.rs",
        text: "fn c_child() {}",
    },
    Source {
        path: "src/inline/d.rs",
        text: "fn d() {}",
    },
    Source {
        path: "src/inline/e.rs",
        text: "fn e() {}",
    },
    Source {
        path: "src/broken.rs",
        text: "fn broken() -> {}",
    },
];

#[derive(Debug, PartialEq, Eq)]
struct Seen {
    path: String,
    name: String,
}

impl Seen {
    fn new(path: &str, name: &str) -> Self {
        Self {
            path: path.to_owned(),
            name: name.to_owned(),
        }
    }
}

fn error_kind(error: &str) -> &str {
    if error.starts_with("line 1: ") {
        "syntax error"
    } else {
        ""
    }
}

fn found(root: &Path, record: &Measurement) -> Seen {
    let shown = root.to_string_lossy();
    match record {
        Measurement::Function { path, function, .. } => {
            Seen::new(path.trim_start_matches(&*shown), function)
        }
        Measurement::Error { path, error, .. } => {
            Seen::new(path.trim_start_matches(&*shown), error_kind(error))
        }
    }
}

fn written(root: &Path, source: &Source) -> io::Result<()> {
    let file = root.join(source.path);
    if let Some(dir) = file.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::write(file, source.text)
}

fn walked(root: &Path) -> io::Result<Vec<Seen>> {
    for source in FILES {
        written(root, source)?;
    }
    let records = measure(&root.join("src/main.rs"));
    fs::remove_dir_all(root)?;
    Ok(records.iter().map(|record| found(root, record)).collect())
}

#[test]
fn modules_are_followed_from_the_root() -> io::Result<()> {
    let root = std::env::temp_dir()
        .join(format!("rust-decisions-{}", std::process::id()));
    let expected = Vec::from([
        Seen::new("/src/main.rs", "main"),
        Seen::new("/src/a.rs", "a"),
        Seen::new("/src/a/child.rs", "a_child"),
        Seen::new("/src/b/mod.rs", "b"),
        Seen::new("/src/b/child.rs", "b_child"),
        Seen::new("/src/other/c.rs", "c"),
        Seen::new("/src/other/child.rs", "c_child"),
        Seen::new("/src/inline/d.rs", "d"),
        Seen::new("/src/inline/e.rs", "e"),
        Seen::new("/src/broken.rs", "syntax error"),
        Seen::new("/src/missing/mod.rs", ""),
    ]);
    assert_eq!(walked(&root)?, expected);
    Ok(())
}
