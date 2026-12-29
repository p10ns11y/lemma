//! Stable parse-tree dump shared with the Python prototype.

use crate::ast::{
    Callee, EnumDecl, Expr, Func, Module, NotationDecl, Span, SpecDecl, Stmt, StructDecl,
};
use crate::dump::escape_lexeme;

enum Work<'a> {
    Line(usize, String),
    Stmt(usize, &'a Stmt),
    Expr(usize, &'a Expr),
}

pub fn format_tree_dump(module: &Module) -> String {
    let mut lines = Vec::new();
    write_line(
        &mut lines,
        0,
        &format!(
            "module {} {} {} name {}",
            module.name,
            module.path,
            at(&module.span),
            at(&module.name_span)
        ),
    );
    if module.allow_escape {
        write_line(&mut lines, 1, "escapes");
    }
    for (used, span) in &module.uses {
        write_line(&mut lines, 1, &format!("use {used} {}", at(span)));
    }
    for decl in &module.structs {
        dump_struct(decl, &mut lines);
    }
    for decl in &module.enums {
        dump_enum(decl, &mut lines);
    }
    for func in &module.funcs {
        dump_func(func, &mut lines);
    }
    for decl in &module.notations {
        dump_notation(decl, &mut lines);
    }
    for spec in &module.specs {
        dump_spec(spec, &mut lines);
    }
    let mut out = String::new();
    for line in lines {
        out.push_str(&line);
        out.push('\n');
    }
    out
}

fn dump_struct(decl: &StructDecl, lines: &mut Vec<String>) {
    write_line(
        lines,
        1,
        &format!(
            "struct {} {} name {}",
            decl.name,
            at(&decl.span),
            at(&decl.name_span)
        ),
    );
    for field in &decl.fields {
        write_line(
            lines,
            2,
            &format!(
                "field {} {} {} type {}",
                field.name,
                field.ty.display(),
                at(&field.span),
                at(&field.ty.span)
            ),
        );
    }
}

fn dump_enum(decl: &EnumDecl, lines: &mut Vec<String>) {
    write_line(
        lines,
        1,
        &format!(
            "enum {} {} name {}",
            decl.name,
            at(&decl.span),
            at(&decl.name_span)
        ),
    );
    for variant in &decl.variants {
        write_line(
            lines,
            2,
            &format!("variant {} {}", variant.name, at(&variant.span)),
        );
    }
}

fn dump_func(func: &Func, lines: &mut Vec<String>) {
    write_line(
        lines,
        1,
        &format!(
            "fn {} {} name {}",
            func.name,
            at(&func.span),
            at(&func.name_span)
        ),
    );
    for param in &func.params {
        write_line(
            lines,
            2,
            &format!(
                "param {} {} {} type {}",
                param.name,
                param.ty.display(),
                at(&param.span),
                at(&param.ty.span)
            ),
        );
    }
    write_line(
        lines,
        2,
        &format!("ret {} {}", func.ret.display(), at(&func.ret.span)),
    );
    if let Some(decreases) = &func.decreases {
        write_line(lines, 2, "decreases");
        dump_expr(decreases, lines, 3);
    }
    if let Some(body) = &func.body {
        write_line(lines, 2, "body");
        for stmt in body {
            dump_stmt(stmt, lines, 3);
        }
    }
}

fn dump_notation(decl: &NotationDecl, lines: &mut Vec<String>) {
    write_line(
        lines,
        1,
        &format!(
            "notation {} {} {} target {}",
            decl.symbol,
            decl.target,
            at(&decl.span),
            at(&decl.target_span)
        ),
    );
}

fn dump_spec(spec: &SpecDecl, lines: &mut Vec<String>) {
    write_line(
        lines,
        1,
        &format!(
            "{} {} {} name {}",
            spec.kind.as_str(),
            spec.name,
            at(&spec.span),
            at(&spec.name_span)
        ),
    );
    if let Some(quantifier) = spec.quantifier.as_str() {
        write_line(lines, 2, &format!("quantifier {quantifier}"));
    }
    for param in &spec.params {
        write_line(
            lines,
            2,
            &format!(
                "param {} {} {} type {}",
                param.name,
                param.ty.display(),
                at(&param.span),
                at(&param.ty.span)
            ),
        );
    }
    write_line(lines, 2, "body");
    dump_expr(&spec.body, lines, 3);
}

fn dump_stmt(stmt: &Stmt, lines: &mut Vec<String>, depth: usize) {
    let mut stack = vec![Work::Stmt(depth, stmt)];
    drain(&mut stack, lines);
}

fn dump_expr(expr: &Expr, lines: &mut Vec<String>, depth: usize) {
    let mut stack = vec![Work::Expr(depth, expr)];
    drain(&mut stack, lines);
}

fn drain(stack: &mut Vec<Work<'_>>, lines: &mut Vec<String>) {
    while let Some(item) = stack.pop() {
        match item {
            Work::Line(depth, text) => write_line(lines, depth, &text),
            Work::Stmt(depth, stmt) => push_stmt(stack, stmt, depth),
            Work::Expr(depth, expr) => push_expr(stack, expr, depth),
        }
    }
}

fn push_stmt<'a>(stack: &mut Vec<Work<'a>>, stmt: &'a Stmt, depth: usize) {
    match stmt {
        Stmt::Let {
            name,
            ty,
            init,
            span,
        } => {
            if let Some(init) = init {
                stack.push(Work::Expr(depth + 2, init));
                stack.push(Work::Line(depth + 1, "init".to_string()));
            }
            if let Some(ty) = ty {
                stack.push(Work::Line(
                    depth + 1,
                    format!("type {} {}", ty.display(), at(&ty.span)),
                ));
            }
            stack.push(Work::Line(depth, format!("let {name} {}", at(span))));
        }
        Stmt::Assign { name, expr, span } => {
            stack.push(Work::Expr(depth + 1, expr));
            stack.push(Work::Line(depth, format!("assign {name} {}", at(span))));
        }
        Stmt::Return { expr, span } => {
            stack.push(Work::Expr(depth + 1, expr));
            stack.push(Work::Line(depth, format!("return {}", at(span))));
        }
        Stmt::If {
            cond,
            then_body,
            else_body,
            span,
        } => {
            if let Some(else_body) = else_body {
                for child in else_body.iter().rev() {
                    stack.push(Work::Stmt(depth + 2, child));
                }
                stack.push(Work::Line(depth + 1, "else".to_string()));
            }
            for child in then_body.iter().rev() {
                stack.push(Work::Stmt(depth + 2, child));
            }
            stack.push(Work::Line(depth + 1, "then".to_string()));
            stack.push(Work::Expr(depth + 2, cond));
            stack.push(Work::Line(depth + 1, "cond".to_string()));
            stack.push(Work::Line(depth, format!("if {}", at(span))));
        }
        Stmt::While { cond, body, span } => {
            for child in body.iter().rev() {
                stack.push(Work::Stmt(depth + 2, child));
            }
            stack.push(Work::Line(depth + 1, "body".to_string()));
            stack.push(Work::Expr(depth + 2, cond));
            stack.push(Work::Line(depth + 1, "cond".to_string()));
            stack.push(Work::Line(depth, format!("while {}", at(span))));
        }
        Stmt::Forever { body, span } => {
            for child in body.iter().rev() {
                stack.push(Work::Stmt(depth + 2, child));
            }
            stack.push(Work::Line(depth + 1, "body".to_string()));
            stack.push(Work::Line(depth, format!("forever {}", at(span))));
        }
        Stmt::Escape { reason, body, span } => {
            for child in body.iter().rev() {
                stack.push(Work::Stmt(depth + 2, child));
            }
            stack.push(Work::Line(depth + 1, "body".to_string()));
            stack.push(Work::Line(
                depth,
                format!("escape \"{}\" {}", escape_string(reason), at(span)),
            ));
        }
        Stmt::Expr { expr, span } => {
            stack.push(Work::Expr(depth + 1, expr));
            stack.push(Work::Line(depth, format!("expr {}", at(span))));
        }
    }
}

fn push_expr<'a>(stack: &mut Vec<Work<'a>>, expr: &'a Expr, depth: usize) {
    match expr {
        Expr::IntLit { value, span } => {
            stack.push(Work::Line(depth, format!("int {value} {}", at(span))));
        }
        Expr::BoolLit { value, span } => {
            stack.push(Work::Line(
                depth,
                format!(
                    "bool {} {}",
                    if *value { "true" } else { "false" },
                    at(span)
                ),
            ));
        }
        Expr::StringLit { value, span } => {
            stack.push(Work::Line(
                depth,
                format!("string \"{}\" {}", escape_string(value), at(span)),
            ));
        }
        Expr::Name { name, span } => {
            stack.push(Work::Line(depth, format!("name {name} {}", at(span))));
        }
        Expr::Unary { op, expr, span } => {
            stack.push(Work::Expr(depth + 1, expr));
            stack.push(Work::Line(depth, format!("unary {op} {}", at(span))));
        }
        Expr::Binary {
            op,
            left,
            right,
            span,
        } => {
            stack.push(Work::Expr(depth + 2, right));
            stack.push(Work::Line(depth + 1, "right".to_string()));
            stack.push(Work::Expr(depth + 2, left));
            stack.push(Work::Line(depth + 1, "left".to_string()));
            stack.push(Work::Line(depth, format!("binary {op} {}", at(span))));
        }
        Expr::Call { callee, args, span } => {
            for arg in args.iter().rev() {
                stack.push(Work::Expr(depth + 2, arg));
                stack.push(Work::Line(depth + 1, "arg".to_string()));
            }
            stack.push(Work::Line(
                depth,
                format!("call {} {}", callee_text(callee), at(span)),
            ));
        }
        Expr::FieldAccess {
            target,
            field,
            span,
        } => {
            stack.push(Work::Expr(depth + 1, target));
            stack.push(Work::Line(depth, format!("field {field} {}", at(span))));
        }
        Expr::StructLit {
            module,
            name,
            fields,
            span,
        } => {
            let text = match module {
                Some(module) => format!("{module}.{name}"),
                None => name.clone(),
            };
            for (field, value, field_span) in fields.iter().rev() {
                stack.push(Work::Expr(depth + 2, value));
                stack.push(Work::Line(
                    depth + 1,
                    format!("field {field} {}", at(field_span)),
                ));
            }
            stack.push(Work::Line(depth, format!("structlit {text} {}", at(span))));
        }
        Expr::SliceLit { elements, span } => {
            for elem in elements.iter().rev() {
                stack.push(Work::Expr(depth + 2, elem));
                stack.push(Work::Line(depth + 1, "elem".to_string()));
            }
            stack.push(Work::Line(depth, format!("slicelit {}", at(span))));
        }
        Expr::Index {
            target,
            index,
            span,
        } => {
            stack.push(Work::Expr(depth + 2, index));
            stack.push(Work::Line(depth + 1, "index".to_string()));
            stack.push(Work::Expr(depth + 2, target));
            stack.push(Work::Line(depth + 1, "target".to_string()));
            stack.push(Work::Line(depth, format!("index {}", at(span))));
        }
        Expr::NotationAtom { symbol, span } => {
            stack.push(Work::Line(
                depth,
                format!("notation-atom {symbol} {}", at(span)),
            ));
        }
        Expr::NotationPrefix { symbol, expr, span } => {
            stack.push(Work::Expr(depth + 1, expr));
            stack.push(Work::Line(
                depth,
                format!("notation-prefix {symbol} {}", at(span)),
            ));
        }
        Expr::NotationInfix {
            symbol,
            left,
            right,
            span,
        } => {
            stack.push(Work::Expr(depth + 2, right));
            stack.push(Work::Line(depth + 1, "right".to_string()));
            stack.push(Work::Expr(depth + 2, left));
            stack.push(Work::Line(depth + 1, "left".to_string()));
            stack.push(Work::Line(
                depth,
                format!("notation-infix {symbol} {}", at(span)),
            ));
        }
        Expr::Range { start, end, span } => {
            stack.push(Work::Expr(depth + 2, end));
            stack.push(Work::Line(depth + 1, "end".to_string()));
            stack.push(Work::Expr(depth + 2, start));
            stack.push(Work::Line(depth + 1, "start".to_string()));
            stack.push(Work::Line(depth, format!("range {}", at(span))));
        }
        Expr::Fold {
            op,
            name,
            domain,
            body,
            span,
            name_span,
        } => {
            stack.push(Work::Expr(depth + 2, body));
            stack.push(Work::Line(depth + 1, "body".to_string()));
            stack.push(Work::Expr(depth + 2, domain));
            stack.push(Work::Line(depth + 1, "domain".to_string()));
            stack.push(Work::Line(
                depth,
                format!("fold {op} {name} {} name {}", at(span), at(name_span)),
            ));
        }
        Expr::NoneLit { span } => {
            stack.push(Work::Line(depth, format!("none {}", at(span))));
        }
    }
}

fn callee_text(callee: &Callee) -> String {
    match callee {
        Callee::Name { name, .. } => name.clone(),
        Callee::Select { module, name, .. } => format!("{module}.{name}"),
    }
}

fn escape_string(value: &str) -> String {
    escape_lexeme(value).replace('"', "\\\"")
}

fn at(span: &Span) -> String {
    format!("@{}:{}", span.line, span.column)
}

fn write_line(lines: &mut Vec<String>, depth: usize, text: &str) {
    lines.push(format!("{depth}\t{text}"));
}
