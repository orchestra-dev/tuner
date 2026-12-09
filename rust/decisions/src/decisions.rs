use std::mem::discriminant;

use proc_macro2::{Delimiter, Group, TokenStream, TokenTree};
use syn::parse::Parser as _;
use syn::punctuated::Punctuated;
use syn::visit::{self, Visit};
use syn::{
    Attribute, BinOp, Block, Expr, ExprBinary, ExprForLoop, ExprIf, ExprMatch,
    ExprWhile, File, Ident, ImplItemFn, Item, ItemFn, ItemImpl, ItemMod, Local,
    Macro, PatGuard, Stmt, Token, TraitItemFn,
};

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct Function {
    pub(crate) name: String,
    pub(crate) line: usize,
    pub(crate) decisions: usize,
}

pub(crate) fn functions(file: &File) -> Vec<Function> {
    let mut found = Functions::default();
    found.visit_file(file);
    found.into_found()
}

pub(crate) fn is_test(attrs: &[Attribute]) -> bool {
    attrs
        .iter()
        .any(|attr| is_test_attribute(attr) || is_cfg_test(attr))
}

fn is_test_attribute(attr: &Attribute) -> bool {
    attr.path()
        .segments
        .last()
        .iter()
        .any(|segment| segment.ident == "test")
}

fn is_cfg_test(attr: &Attribute) -> bool {
    attr.path().is_ident("cfg")
        && attr
            .parse_args::<Ident>()
            .iter()
            .any(|ident| ident == "test")
}

#[derive(Default)]
struct Functions(Vec<Function>);

impl Functions {
    fn into_found(self) -> Vec<Function> {
        self.0
    }

    fn record(&mut self, name: &Ident, block: &Block) {
        self.0.push(measured(name, block));
    }
}

impl<'ast> Visit<'ast> for Functions {
    fn visit_item_fn(&mut self, item: &'ast ItemFn) {
        if !is_test(&item.attrs) {
            self.record(&item.sig.ident, &item.block);
            visit::visit_item_fn(self, item);
        }
    }

    fn visit_impl_item_fn(&mut self, item: &'ast ImplItemFn) {
        if !is_test(&item.attrs) {
            self.record(&item.sig.ident, &item.block);
            visit::visit_impl_item_fn(self, item);
        }
    }

    fn visit_trait_item_fn(&mut self, item: &'ast TraitItemFn) {
        if let Some(block) = &item.default
            && !is_test(&item.attrs)
        {
            self.record(&item.sig.ident, block);
            visit::visit_trait_item_fn(self, item);
        }
    }

    fn visit_item_mod(&mut self, item: &'ast ItemMod) {
        if !is_test(&item.attrs) {
            visit::visit_item_mod(self, item);
        }
    }

    fn visit_item_impl(&mut self, item: &'ast ItemImpl) {
        if !is_test(&item.attrs) {
            visit::visit_item_impl(self, item);
        }
    }
}

fn measured(name: &Ident, block: &Block) -> Function {
    let mut counter = Counter::default();
    counter.visit_block(block);
    Function {
        name: name.to_string(),
        line: name.span().start().line,
        decisions: counter.total(),
    }
}

#[derive(Default)]
struct Counter(usize);

impl Counter {
    const fn total(&self) -> usize {
        self.0
    }

    const fn count(&mut self) {
        self.0 += 1;
    }

    const fn add(&mut self, decisions: usize) {
        self.0 += decisions;
    }
}

impl<'ast> Visit<'ast> for Counter {
    fn visit_expr_if(&mut self, expr: &'ast ExprIf) {
        self.count();
        visit::visit_expr_if(self, expr);
    }

    fn visit_expr_match(&mut self, expr: &'ast ExprMatch) {
        if expr.arms.len() > 1 {
            self.count();
        }
        visit::visit_expr_match(self, expr);
    }

    fn visit_pat_guard(&mut self, pat: &'ast PatGuard) {
        self.count();
        visit::visit_pat_guard(self, pat);
    }

    fn visit_expr_for_loop(&mut self, expr: &'ast ExprForLoop) {
        self.count();
        visit::visit_expr_for_loop(self, expr);
    }

    fn visit_expr_while(&mut self, expr: &'ast ExprWhile) {
        self.count();
        visit::visit_expr_while(self, expr);
    }

    fn visit_local(&mut self, local: &'ast Local) {
        if let Some(init) = &local.init
            && init.diverge.is_some()
        {
            self.count();
        }
        visit::visit_local(self, local);
    }

    fn visit_expr_binary(&mut self, expr: &'ast ExprBinary) {
        if is_logical(&expr.op) && !is_continued(&expr.left, &expr.op) {
            self.count();
        }
        visit::visit_expr_binary(self, expr);
    }

    fn visit_item(&mut self, _item: &'ast Item) {}

    fn visit_macro(&mut self, mac: &'ast Macro) {
        self.add(in_macro(&mac.tokens));
    }
}

const fn is_logical(op: &BinOp) -> bool {
    matches!(op, BinOp::And(_) | BinOp::Or(_))
}

fn is_continued(left: &Expr, op: &BinOp) -> bool {
    matches!(left, Expr::Binary(inner)
        if discriminant(&inner.op) == discriminant(op))
}

fn in_expr(expr: &Expr) -> usize {
    let mut counter = Counter::default();
    counter.visit_expr(expr);
    counter.total()
}

fn in_stmt(stmt: &Stmt) -> usize {
    let mut counter = Counter::default();
    counter.visit_stmt(stmt);
    counter.total()
}

fn in_macro(tokens: &TokenStream) -> usize {
    match Punctuated::<Expr, Token![,]>::parse_terminated.parse2(tokens.clone())
    {
        Ok(exprs) => exprs.iter().map(in_expr).sum(),
        Err(_) => in_groups(tokens.clone()),
    }
}

fn in_groups(tokens: TokenStream) -> usize {
    tokens.into_iter().map(in_tree).sum()
}

fn in_tree(tree: TokenTree) -> usize {
    match tree {
        TokenTree::Group(group) => in_group(&group),
        TokenTree::Ident(_) | TokenTree::Punct(_) | TokenTree::Literal(_) => 0,
    }
}

fn in_group(group: &Group) -> usize {
    match statements(group) {
        Some(stmts) => stmts.iter().map(in_stmt).sum(),
        None => in_groups(group.stream()),
    }
}

fn statements(group: &Group) -> Option<Vec<Stmt>> {
    if group.delimiter() == Delimiter::Brace {
        Block::parse_within.parse2(group.stream()).ok()
    } else {
        None
    }
}

#[cfg(test)]
mod tests;
