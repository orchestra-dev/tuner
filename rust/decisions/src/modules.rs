use std::fs;
use std::path::{Path, PathBuf};

use serde::Serialize;
use syn::ext::IdentExt as _;
use syn::{Attribute, Expr, ExprLit, Item, ItemMod, Lit, Meta};

use crate::decisions::{self, Function};

struct Module {
    path: PathBuf,
    dir: PathBuf,
}

#[derive(Serialize)]
#[serde(untagged)]
pub(crate) enum Measurement {
    Function {
        decisions: usize,
        function: String,
        line: usize,
        path: String,
        root: String,
    },
    Error {
        error: String,
        path: String,
        root: String,
    },
}

pub(crate) fn measure(root: &Path) -> Vec<Measurement> {
    file(root, root, &parent(root))
}

fn parent(path: &Path) -> PathBuf {
    match path.parent() {
        Some(dir) => dir.to_path_buf(),
        None => PathBuf::new(),
    }
}

fn shown(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

fn file(root: &Path, path: &Path, dir: &Path) -> Vec<Measurement> {
    match parsed(path) {
        Ok(syntax) => decisions::functions(&syntax)
            .into_iter()
            .map(|function| record(root, path, function))
            .chain(
                modules(&syntax.items, dir, &parent(path))
                    .iter()
                    .flat_map(|module| file(root, &module.path, &module.dir)),
            )
            .collect(),
        Err(error) => Vec::from([Measurement::Error {
            root: shown(root),
            path: shown(path),
            error,
        }]),
    }
}

fn record(root: &Path, path: &Path, function: Function) -> Measurement {
    Measurement::Function {
        root: shown(root),
        path: shown(path),
        function: function.name,
        line: function.line,
        decisions: function.decisions,
    }
}

fn parsed(path: &Path) -> Result<syn::File, String> {
    let text = fs::read_to_string(path).map_err(|error| error.to_string())?;
    syn::parse_file(&text)
        .map_err(|error| format!("line {}: {error}", error.span().start().line))
}

fn modules(items: &[Item], dir: &Path, base: &Path) -> Vec<Module> {
    items
        .iter()
        .filter_map(declared_mod)
        .flat_map(|module| declared(module, dir, base))
        .collect()
}

fn declared_mod(item: &Item) -> Option<&ItemMod> {
    match item {
        Item::Mod(module) => non_test(module),
        Item::Const(_)
        | Item::Enum(_)
        | Item::ExternCrate(_)
        | Item::Fn(_)
        | Item::ForeignMod(_)
        | Item::Impl(_)
        | Item::Macro(_)
        | Item::Static(_)
        | Item::Struct(_)
        | Item::Trait(_)
        | Item::TraitAlias(_)
        | Item::Type(_)
        | Item::Union(_)
        | Item::Use(_)
        | Item::Verbatim(_)
        | _ => None,
    }
}

fn non_test(module: &ItemMod) -> Option<&ItemMod> {
    if decisions::is_test(&module.attrs) {
        None
    } else {
        Some(module)
    }
}

fn declared(module: &ItemMod, dir: &Path, base: &Path) -> Vec<Module> {
    let name = module.ident.unraw().to_string();
    match (&module.content, path_attribute(&module.attrs)) {
        (Some((_, items)), path) => {
            let inner = dir.join(path.unwrap_or(name));
            modules(items, &inner, &inner)
        }
        (None, Some(path)) => {
            let file = base.join(path);
            Vec::from([Module {
                dir: parent(&file),
                path: file,
            }])
        }
        (None, None) => Vec::from([located(&dir.join(name))]),
    }
}

fn located(stem: &Path) -> Module {
    let flat = stem.with_extension("rs");
    let path = if flat.is_file() {
        flat
    } else {
        stem.join("mod.rs")
    };
    Module {
        path,
        dir: stem.to_path_buf(),
    }
}

fn path_attribute(attrs: &[Attribute]) -> Option<String> {
    attrs
        .iter()
        .find(|attr| attr.path().is_ident("path"))
        .and_then(|attr| match &attr.meta {
            Meta::NameValue(pair) => literal(&pair.value),
            Meta::Path(_) | Meta::List(_) => None,
        })
}

fn literal(expr: &Expr) -> Option<String> {
    if let Expr::Lit(ExprLit {
        lit: Lit::Str(text),
        ..
    }) = expr
    {
        Some(text.value())
    } else {
        None
    }
}

#[cfg(test)]
mod tests;
