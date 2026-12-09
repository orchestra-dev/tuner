use super::{Function, functions};

#[derive(Debug, PartialEq, Eq)]
struct Named {
    name: String,
    decisions: usize,
}

impl Named {
    fn new(name: &str, decisions: usize) -> Self {
        Self {
            name: name.to_owned(),
            decisions,
        }
    }
}

fn named(function: Function) -> Named {
    Named {
        name: function.name,
        decisions: function.decisions,
    }
}

const fn decisions_of(found: &Named) -> usize {
    found.decisions
}

fn measure(source: &str) -> Result<Vec<Named>, String> {
    syn::parse_file(source)
        .map(|file| functions(&file).into_iter().map(named).collect())
        .map_err(|error| error.to_string())
}

fn one(source: &str) -> Result<Vec<usize>, String> {
    measure(&format!("fn f() {{ {source} }}"))
        .map(|found| found.iter().map(decisions_of).collect())
}

#[test]
fn written_control_flow_counts() {
    assert_eq!(one("if a { b }"), Ok(vec![1]));
    assert_eq!(one("if a { b } else if c { d } else { e }"), Ok(vec![2]));
    assert_eq!(one("if let Some(x) = a { x }"), Ok(vec![1]));
    assert_eq!(one("match a { 0 => b, _ => c }"), Ok(vec![1]));
    assert_eq!(one("match a { 0 => b, 1 => c, _ => d }"), Ok(vec![1]));
    assert_eq!(one("match a { x if x > 1 => b, _ => c }"), Ok(vec![2]));
    assert_eq!(one("for x in a { b(x); }"), Ok(vec![1]));
    assert_eq!(one("while a { b(); }"), Ok(vec![1]));
    assert_eq!(one("while let Some(x) = a.pop() { b(x); }"), Ok(vec![1]));
    assert_eq!(one("let Some(x) = a else { return };"), Ok(vec![1]));
}

#[test]
fn logical_operators_count_once_per_sequence() {
    assert_eq!(one("a && b && c"), Ok(vec![1]));
    assert_eq!(one("a || b || c"), Ok(vec![1]));
    assert_eq!(one("a && b || c"), Ok(vec![2]));
    assert_eq!(one("a || b && c"), Ok(vec![2]));
    assert_eq!(one("if let Some(x) = a && x > 1 { b }"), Ok(vec![2]));
    assert_eq!(one("a & b | c == d"), Ok(vec![0]));
}

#[test]
fn desugaring_does_not_count() {
    assert_eq!(one("a()?.b().await?; c.await"), Ok(vec![0]));
    assert_eq!(one("loop { a(); }"), Ok(vec![0]));
    assert_eq!(one("match a { b => c }"), Ok(vec![0]));
    assert_eq!(one("return a; break; continue;"), Ok(vec![0]));
    assert_eq!(one("let x = a;"), Ok(vec![0]));
}

#[test]
fn closures_and_async_blocks_belong_to_their_function() {
    assert_eq!(one("a.filter(|x| if x { b } else { c })"), Ok(vec![1]));
    assert_eq!(
        one("Box::pin(async move { if a { b.await } else { 0 } })"),
        Ok(vec![1])
    );
}

#[test]
fn macros_count_only_the_code_written_in_them() {
    assert_eq!(one("tracing::info!(value, \"seen\");"), Ok(vec![0]));
    assert_eq!(one("info!(target: \"t\", ?x, \"seen\");"), Ok(vec![0]));
    assert_eq!(one("println!(\"{}\", if a { b } else { c });"), Ok(vec![1]));
    assert_eq!(one("assert!(a && b);"), Ok(vec![1]));
    assert_eq!(one("vec![a.then(|| b)]"), Ok(vec![0]));
    assert_eq!(
        one("tokio::select! { x = a.recv() => x, y = b => y }"),
        Ok(vec![0])
    );
    assert_eq!(
        one("tokio::select! { x = a => { if x { b } }, else => {} }"),
        Ok(vec![1])
    );
    assert_eq!(one("m!(a => [{ for x in y {} }])"), Ok(vec![1]));
    assert_eq!(one("json!({ \"a\": 1 })"), Ok(vec![0]));
    assert_eq!(
        one("macro_rules! m { ($x:expr) => { if $x {} } }"),
        Ok(vec![0])
    );
}

#[test]
fn every_function_is_measured_on_its_own() {
    assert_eq!(
        measure(
            "fn outer() { fn inner() { if a {} } if b {} }
             struct S;
             impl S { fn method(&self) { for x in y {} } }
             trait T { fn provided() { while a {} } fn required(); }
             mod m { fn nested() {} }"
        ),
        Ok(vec![
            Named::new("outer", 1),
            Named::new("inner", 1),
            Named::new("method", 1),
            Named::new("provided", 1),
            Named::new("nested", 0),
        ])
    );
}

#[test]
fn tests_are_not_measured() {
    assert_eq!(
        measure(
            "#[test] fn a() {}
             #[tokio::test] async fn b() {}
             #[cfg(test)] mod tests { fn c() {} }
             #[cfg(test)] impl S { fn d() {} }
             trait T { #[cfg(test)] fn e() {} }
             struct S;
             impl S { #[cfg(test)] fn f() {} }
             #[cfg(not(test))] fn g() {}"
        ),
        Ok(vec![Named::new("g", 0)])
    );
}

#[test]
fn functions_report_the_line_of_their_name() {
    let file = syn::parse_file("\n\nfn first() {}\nfn\nsecond() {}");
    assert_eq!(
        file.map(|syntax| functions(&syntax))
            .map_err(|error| error.to_string()),
        Ok(vec![
            Function {
                name: "first".to_owned(),
                line: 3,
                decisions: 0
            },
            Function {
                name: "second".to_owned(),
                line: 5,
                decisions: 0
            },
        ])
    );
}
