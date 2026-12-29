//! Stable parse-tree dump shared with the Python prototype.

use crate::ast::{
    Callee, EnumDecl, Expr, Func, Module, NotationDecl, Span, SpecDecl, Stmt, StructDecl,
};
use crate::dump::escape_lexeme;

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

fn dump_stmt(stmt: &Stmt, lines: &mut Vec<String>, indent: usize) {
    match stmt {
        Stmt::Let {
            name,
            ty,
            init,
            span,
        } => {
            write_line(lines, indent, &format!("let {name} {}", at(span)));
            if let Some(ty) = ty {
                write_line(
                    lines,
                    indent + 1,
                    &format!("type {} {}", ty.display(), at(&ty.span)),
                );
            }
            if let Some(init) = init {
                write_line(lines, indent + 1, "init");
                dump_expr(init, lines, indent + 2);
            }
        }
        Stmt::Assign { name, expr, span } => {
            write_line(lines, indent, &format!("assign {name} {}", at(span)));
            dump_expr(expr, lines, indent + 1);
        }
        Stmt::Return { expr, span } => {
            write_line(lines, indent, &format!("return {}", at(span)));
            dump_expr(expr, lines, indent + 1);
        }
        Stmt::If {
            cond,
            then_body,
            else_body,
            span,
        } => {
            write_line(lines, indent, &format!("if {}", at(span)));
            write_line(lines, indent + 1, "cond");
            dump_expr(cond, lines, indent + 2);
            write_line(lines, indent + 1, "then");
            for child in then_body {
                dump_stmt(child, lines, indent + 2);
            }
            if let Some(else_body) = else_body {
                write_line(lines, indent + 1, "else");
                for child in else_body {
                    dump_stmt(child, lines, indent + 2);
                }
            }
        }
        Stmt::While { cond, body, span } => {
            write_line(lines, indent, &format!("while {}", at(span)));
            write_line(lines, indent + 1, "cond");
            dump_expr(cond, lines, indent + 2);
            write_line(lines, indent + 1, "body");
            for child in body {
                dump_stmt(child, lines, indent + 2);
            }
        }
        Stmt::Expr { expr, span } => {
            write_line(lines, indent, &format!("expr {}", at(span)));
            dump_expr(expr, lines, indent + 1);
        }
    }
}

fn dump_expr(expr: &Expr, lines: &mut Vec<String>, indent: usize) {
    match expr {
        Expr::IntLit { value, span } => {
            write_line(lines, indent, &format!("int {value} {}", at(span)));
        }
        Expr::BoolLit { value, span } => {
            write_line(
                lines,
                indent,
                &format!(
                    "bool {} {}",
                    if *value { "true" } else { "false" },
                    at(span)
                ),
            );
        }
        Expr::StringLit { value, span } => {
            write_line(
                lines,
                indent,
                &format!("string \"{}\" {}", escape_string(value), at(span)),
            );
        }
        Expr::Name { name, span } => {
            write_line(lines, indent, &format!("name {name} {}", at(span)));
        }
        Expr::Unary { op, expr, span } => {
            write_line(lines, indent, &format!("unary {op} {}", at(span)));
            dump_expr(expr, lines, indent + 1);
        }
        Expr::Binary {
            op,
            left,
            right,
            span,
        } => {
            write_line(lines, indent, &format!("binary {op} {}", at(span)));
            write_line(lines, indent + 1, "left");
            dump_expr(left, lines, indent + 2);
            write_line(lines, indent + 1, "right");
            dump_expr(right, lines, indent + 2);
        }
        Expr::Call { callee, args, span } => {
            write_line(
                lines,
                indent,
                &format!("call {} {}", callee_text(callee), at(span)),
            );
            for arg in args {
                write_line(lines, indent + 1, "arg");
                dump_expr(arg, lines, indent + 2);
            }
        }
        Expr::FieldAccess {
            target,
            field,
            span,
        } => {
            write_line(lines, indent, &format!("field {field} {}", at(span)));
            dump_expr(target, lines, indent + 1);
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
            write_line(lines, indent, &format!("structlit {text} {}", at(span)));
            for (field, value, field_span) in fields {
                write_line(
                    lines,
                    indent + 1,
                    &format!("field {field} {}", at(field_span)),
                );
                dump_expr(value, lines, indent + 2);
            }
        }
        Expr::SliceLit { elements, span } => {
            write_line(lines, indent, &format!("slicelit {}", at(span)));
            for elem in elements {
                write_line(lines, indent + 1, "elem");
                dump_expr(elem, lines, indent + 2);
            }
        }
        Expr::Index {
            target,
            index,
            span,
        } => {
            write_line(lines, indent, &format!("index {}", at(span)));
            write_line(lines, indent + 1, "target");
            dump_expr(target, lines, indent + 2);
            write_line(lines, indent + 1, "index");
            dump_expr(index, lines, indent + 2);
        }
        Expr::NotationAtom { symbol, span } => {
            write_line(
                lines,
                indent,
                &format!("notation-atom {symbol} {}", at(span)),
            );
        }
        Expr::NotationPrefix { symbol, expr, span } => {
            write_line(
                lines,
                indent,
                &format!("notation-prefix {symbol} {}", at(span)),
            );
            dump_expr(expr, lines, indent + 1);
        }
        Expr::NotationInfix {
            symbol,
            left,
            right,
            span,
        } => {
            write_line(
                lines,
                indent,
                &format!("notation-infix {symbol} {}", at(span)),
            );
            write_line(lines, indent + 1, "left");
            dump_expr(left, lines, indent + 2);
            write_line(lines, indent + 1, "right");
            dump_expr(right, lines, indent + 2);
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

fn write_line(lines: &mut Vec<String>, indent: usize, text: &str) {
    lines.push(format!("{}{text}", "  ".repeat(indent)));
}
