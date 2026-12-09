mod decisions;
mod modules;

use std::env;
use std::ffi::OsString;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

fn main() -> ExitCode {
    let roots: Vec<OsString> = env::args_os().skip(1).collect();
    let written = if is_version(&roots) {
        version(&mut io::stdout())
    } else {
        readings(&mut io::stdout(), &roots)
    };
    match written {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}

fn is_version(roots: &[OsString]) -> bool {
    roots.first().iter().any(|first| *first == "--version")
}

fn version(out: &mut impl Write) -> io::Result<()> {
    writeln!(out, "rust-decisions {}", env!("CARGO_PKG_VERSION"))
}

fn readings(out: &mut impl Write, roots: &[OsString]) -> io::Result<()> {
    for record in roots
        .iter()
        .flat_map(|root| modules::measure(Path::new(root)))
    {
        serde_json::to_writer(&mut *out, &record)?;
        writeln!(out)?;
    }
    Ok(())
}
