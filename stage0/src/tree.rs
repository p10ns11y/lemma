//! Stable parse-tree dump shared with the Python prototype.

use crate::ast::{Callee, EnumDecl, Expr, Func, Module, NotationDecl, SpecDecl, Stmt, StructDecl};
use crate::dump::escape_lexeme;

pub fn format_tree_dump(module: &Module) -> String {
    let mut lines = Vec::new();
    write_line(&mut lines, 0, &format!("module {}", module.name));
    for (used, _) in &module.uses {
        write_line(&mut lines, 1, &format!("use {used}"));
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
    write_line(lines, 1, &format!("struct {}", decl.name));
    for field in &decl.fields {
        write_line(
            lines,
            2,
            &format!("field {} {}", field.name, field.ty.display()),
        );
    }
}

fn dump_enum(decl: &EnumDecl, lines: &mut Vec<String>) {
    write_line(lines, 1, &format!("enum {}", decl.name));
    for variant in &decl.variants {
        write_line(lines, 2, &format!("variant {}", variant.name));
    }
}

fn dump_func(func: &Func, lines: &mut Vec<String>) {
    write_line(lines, 1, &format!("fn {}", func.name));
    for param in &func.params {
        write_line(
            lines,
            2,
            &format!("param {} {}", param.name, param.ty.display()),
        );
    }
    write_line(lines, 2, &format!("ret {}", func.ret.display()));
    if let Some(body) = &func.body {
        write_line(lines, 2, "body");
        for stmt in body {
            dump_stmt(stmt, lines, 3);
        }
    }
}

fn dump_notation(decl: &NotationDecl, lines: &mut Vec<String>) {
    write_line(lines, 1, &format!("notation {} {}", decl.symbol, decl.target));
}

fn dump_spec(spec: &SpecDecl, lines: &mut Vec<String>) {
    write_line(lines, 1, &format!("{} {}", spec.kind.as_str(), spec.name));
    if let Some(quantifier) = spec.quantifier.as_str() {
        write_line(lines, 2, &format!("quantifier {quantifier}"));
    }
    for param in &spec.params {
        write_line(
            lines,
            2,
            &format!("param {} {}", param.name, param.ty.display()),
        );
    }
    write_line(lines, 2, "body");
    dump_expr(&spec.body, lines, 3);
}

fn dump_stmt(stmt: &Stmt, lines: &mut Vec<String>, indent: usize) {
    match stmt {
        Stmt::Let {
            name, ty, init, ..
        } => {
            write_line(lines, indent, &format!("let {name}"));
            if let Some(ty) = ty {
                write_line(lines, indent + 1, &format!("type {}", ty.display()));
            }
            if let Some(init) = init {
                write_line(lines, indent + 1, "init");
                dump_expr(init, lines, indent + 2);
            }
        }
        Stmt::Assign { name, expr, .. } => {
            write_line(lines, indent, &format!("assign {name}"));
            dump_expr(expr, lines, indent + 1);
        }
        Stmt::Return { expr, .. } => {
            write_line(lines, indent, "return");
            dump_expr(expr, lines, indent + 1);
        }
        Stmt::If {
            cond,
            then_body,
            else_body,
            ..
        } => {
            write_line(lines, indent, "if");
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
        Stmt::While { cond, body, .. } => {
            write_line(lines, indent, "while");
            write_line(lines, indent + 1, "cond");
            dump_expr(cond, lines, indent + 2);
            write_line(lines, indent + 1, "body");
            for child in body {
                dump_stmt(child, lines, indent + 2);
            }
        }
        Stmt::Expr { expr, .. } => {
            write_line(lines, indent, "expr");
            dump_expr(expr, lines, indent + 1);
        }
    }
}

fn dump_expr(expr: &Expr, lines: &mut Vec<String>, indent: usize) {
    match expr {
        Expr::IntLit { value, .. } => write_line(lines, indent, &format!("int {value}")),
        Expr::BoolLit { value, .. } => {
            write_line(lines, indent, &format!("bool {}", if *value { "true" } else { "false" }));
        }
        Expr::StringLit { value, .. } => {
            write_line(lines, indent, &format!("string \"{}\"", escape_string(value)));
        }
        Expr::Name { name, .. } => write_line(lines, indent, &format!("name {name}")),
        Expr::Unary { op, expr, .. } => {
            write_line(lines, indent, &format!("unary {op}"));
            dump_expr(expr, lines, indent + 1);
        }
        Expr::Binary {
            op, left, right, ..
        } => {
            write_line(lines, indent, &format!("binary {op}"));
            write_line(lines, indent + 1, "left");
            dump_expr(left, lines, indent + 2);
            write_line(lines, indent + 1, "right");
            dump_expr(right, lines, indent + 2);
        }
        Expr::Call { callee, args, .. } => {
            write_line(lines, indent, &format!("call {}", callee_text(callee)));
            for arg in args {
                write_line(lines, indent + 1, "arg");
                dump_expr(arg, lines, indent + 2);
            }
        }
        Expr::FieldAccess { target, field, .. } => {
            write_line(lines, indent, &format!("field {field}"));
            dump_expr(target, lines, indent + 1);
        }
        Expr::StructLit {
            module,
            name,
            fields,
            ..
        } => {
            let text = match module {
                Some(module) => format!("{module}.{name}"),
                None => name.clone(),
            };
            write_line(lines, indent, &format!("structlit {text}"));
            for (field, value, _) in fields {
                write_line(lines, indent + 1, &format!("field {field}"));
                dump_expr(value, lines, indent + 2);
            }
        }
        Expr::SliceLit { elements, .. } => {
            write_line(lines, indent, "slicelit");
            for elem in elements {
                write_line(lines, indent + 1, "elem");
                dump_expr(elem, lines, indent + 2);
            }
        }
        Expr::Index { target, index, .. } => {
            write_line(lines, indent, "index");
            write_line(lines, indent + 1, "target");
            dump_expr(target, lines, indent + 2);
            write_line(lines, indent + 1, "index");
            dump_expr(index, lines, indent + 2);
        }
        Expr::NotationAtom { symbol, .. } => {
            write_line(lines, indent, &format!("notation-atom {symbol}"));
        }
        Expr::NotationPrefix { symbol, expr, .. } => {
            write_line(lines, indent, &format!("notation-prefix {symbol}"));
            dump_expr(expr, lines, indent + 1);
        }
        Expr::NotationInfix {
            symbol,
            left,
            right,
            ..
        } => {
            write_line(lines, indent, &format!("notation-infix {symbol}"));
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

fn write_line(lines: &mut Vec<String>, indent: usize, text: &str) {
    lines.push(format!("{}{text}", "  ".repeat(indent)));
}
