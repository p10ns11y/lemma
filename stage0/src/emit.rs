//! Lower a checked program to C.

use crate::ast::{Callee, Expr, Func, Program, Stmt, TypeRef};
use crate::check::{
    cyclic_functions, is_enum_type, is_option_type, is_slice_type, is_struct_type, option_elem,
    parse_named_type, slice_elem, Typed,
};
use std::cell::RefCell;
use std::collections::{HashMap, HashSet};

const I32_MIN: i64 = -2147483648;
const I32_MAX: i64 = 2147483647;

thread_local! {
    static CONSTS: RefCell<Vec<i64>> = const { RefCell::new(Vec::new()) };
}

fn reset_consts() {
    CONSTS.with(|consts| consts.borrow_mut().clear());
}

fn const_name(value: i64) -> String {
    if value < 0 {
        format!("lm_c_m{}", -value)
    } else {
        format!("lm_c_{value}")
    }
}

fn remember_const(value: i64) {
    if value == 0 || value == 1 {
        return;
    }
    CONSTS.with(|consts| {
        let mut consts = consts.borrow_mut();
        if !consts.contains(&value) {
            consts.push(value);
        }
    });
}

fn emit_constants(writer: &mut Writer) {
    let values = CONSTS.with(|consts| consts.borrow().clone());
    if values.is_empty() {
        return;
    }
    writer.line("enum {");
    writer.level += 1;
    for (index, value) in values.iter().enumerate() {
        let comma = if index + 1 < values.len() { "," } else { "" };
        if *value == I32_MIN {
            writer.line(&format!("{} = (-2147483647 - 1){comma}", const_name(*value)));
        } else {
            writer.line(&format!("{} = {value}{comma}", const_name(*value)));
        }
    }
    writer.level -= 1;
    writer.line("};");
    writer.line("");
}

type Interval = (i64, i64);

fn fits_i32(lo: i64, hi: i64) -> bool {
    lo >= I32_MIN && hi <= I32_MAX
}

fn literal_value(expr: &Expr) -> Option<i64> {
    match expr {
        Expr::IntLit { value, .. } => value.parse().ok(),
        Expr::Unary { op, expr, .. } if op == "-" => {
            if let Expr::IntLit { value, .. } = expr.as_ref() {
                value.parse::<i64>().ok().map(|item| -item)
            } else {
                None
            }
        }
        _ => None,
    }
}

fn div_trunc(left: i64, right: i64) -> i64 {
    let quotient = (left as i128).abs() / (right as i128).abs();
    if (left < 0) != (right < 0) {
        -(quotient as i64)
    } else {
        quotient as i64
    }
}

fn assigned_names(stmts: &[Stmt]) -> HashSet<String> {
    let mut names = HashSet::new();
    fn walk(stmt: &Stmt, names: &mut HashSet<String>) {
        match stmt {
            Stmt::Assign { name, .. } => {
                names.insert(name.clone());
            }
            Stmt::If {
                then_body,
                else_body,
                ..
            } => {
                for child in then_body {
                    walk(child, names);
                }
                if let Some(body) = else_body {
                    for child in body {
                        walk(child, names);
                    }
                }
            }
            Stmt::While { body, .. } | Stmt::Forever { body, .. } | Stmt::Escape { body, .. } => {
                for child in body {
                    walk(child, names);
                }
            }
            // Leaf kinds hold expressions, not nested statements.
            Stmt::Let { .. } | Stmt::Return { .. } | Stmt::Expr { .. } => {}
        }
    }
    for stmt in stmts {
        walk(stmt, &mut names);
    }
    names
}

fn expr_pure(expr: &Expr) -> bool {
    match expr {
        Expr::IntLit { .. }
        | Expr::BoolLit { .. }
        | Expr::StringLit { .. }
        | Expr::Name { .. }
        | Expr::NoneLit { .. } => true,
        Expr::FieldAccess { target, .. } => expr_pure(target),
        Expr::Unary { op, expr, .. } => {
            (op == "-" && matches!(expr.as_ref(), Expr::IntLit { .. }))
                || (op == "!" && expr_pure(expr))
        }
        Expr::Binary {
            op, left, right, ..
        } => {
            matches!(
                op.as_str(),
                "==" | "!=" | "<" | "<=" | ">" | ">=" | "<=>" | "&&" | "||" | "=>"
            ) && expr_pure(left)
                && expr_pure(right)
        }
        _ => false,
    }
}

fn same_callee(left: &Callee, right: &Callee) -> bool {
    match (left, right) {
        (Callee::Name { name: a, .. }, Callee::Name { name: b, .. }) => a == b,
        (
            Callee::Select {
                module: am,
                name: an,
                ..
            },
            Callee::Select {
                module: bm,
                name: bn,
                ..
            },
        ) => am == bm && an == bn,
        _ => false,
    }
}

fn same_expr(left: &Expr, right: &Expr) -> bool {
    match (left, right) {
        (Expr::IntLit { value: a, .. }, Expr::IntLit { value: b, .. }) => a == b,
        (Expr::BoolLit { value: a, .. }, Expr::BoolLit { value: b, .. }) => a == b,
        (Expr::StringLit { value: a, .. }, Expr::StringLit { value: b, .. }) => a == b,
        (Expr::Name { name: a, .. }, Expr::Name { name: b, .. }) => a == b,
        (Expr::NoneLit { .. }, Expr::NoneLit { .. }) => true,
        (
            Expr::Unary {
                op: a, expr: ae, ..
            },
            Expr::Unary {
                op: b, expr: be, ..
            },
        ) => a == b && same_expr(ae, be),
        (
            Expr::Binary {
                op: a,
                left: al,
                right: ar,
                ..
            },
            Expr::Binary {
                op: b,
                left: bl,
                right: br,
                ..
            },
        ) => a == b && same_expr(al, bl) && same_expr(ar, br),
        (
            Expr::FieldAccess {
                target: at,
                field: af,
                ..
            },
            Expr::FieldAccess {
                target: bt,
                field: bf,
                ..
            },
        ) => af == bf && same_expr(at, bt),
        (
            Expr::Call {
                callee: ac,
                args: aa,
                ..
            },
            Expr::Call {
                callee: bc,
                args: ba,
                ..
            },
        ) => {
            same_callee(ac, bc)
                && aa.len() == ba.len()
                && aa.iter().zip(ba.iter()).all(|(a, b)| same_expr(a, b))
        }
        _ => false,
    }
}

fn folded_compare(expr: &Expr) -> Option<&'static str> {
    let Expr::Binary {
        op, left, right, ..
    } = expr
    else {
        return None;
    };
    if !matches!(op.as_str(), "==" | "!=" | "<" | "<=" | ">" | ">=" | "<=>") {
        return None;
    }
    if !same_expr(left, right) || !expr_pure(left) || !expr_pure(right) {
        return None;
    }
    if matches!(op.as_str(), "==" | "<=" | ">=" | "<=>") {
        Some("true")
    } else {
        Some("false")
    }
}

fn neg_range(inner: Option<Interval>) -> Option<Interval> {
    let inner = inner?;
    if inner.0 == I32_MIN {
        return None;
    }
    let lo = -inner.1;
    let hi = -inner.0;
    if fits_i32(lo, hi) {
        Some((lo, hi))
    } else {
        None
    }
}

fn field_range(expr: &Expr, emitter: &Emitter<'_>) -> Option<Interval> {
    let Expr::FieldAccess { target, field, .. } = expr else {
        return None;
    };
    if emitter.typed.enum_variant(expr).is_some() {
        return None;
    }
    let Expr::Name { name, .. } = target.as_ref() else {
        return None;
    };
    if emitter.assigned.contains(name) {
        return None;
    }
    emitter
        .fields
        .get(&(name.clone(), field.clone()))
        .copied()
        .flatten()
}

fn struct_field<'a>(expr: &'a Expr, emitter: &Emitter<'_>) -> Option<&'a Expr> {
    let Expr::FieldAccess { target, field, .. } = expr else {
        return None;
    };
    if emitter.typed.enum_variant(expr).is_some() {
        return None;
    }
    let Expr::StructLit { fields, .. } = target.as_ref() else {
        return None;
    };
    for (name, value, _) in fields {
        if name == field {
            return Some(value);
        }
    }
    None
}

fn binary_range(expr: &Expr, left: Option<Interval>, right: Option<Interval>) -> Option<Interval> {
    let Expr::Binary { op, .. } = expr else {
        return None;
    };
    if op == "/" || op == "%" {
        return div_range(expr, left);
    }
    let left = left?;
    let right = right?;
    let (lo, hi) = if op == "+" {
        (left.0 + right.0, left.1 + right.1)
    } else if op == "-" {
        (left.0 - right.1, left.1 - right.0)
    } else if op == "*" {
        let corners = [
            left.0 * right.0,
            left.0 * right.1,
            left.1 * right.0,
            left.1 * right.1,
        ];
        (
            *corners.iter().min().expect("mul"),
            *corners.iter().max().expect("mul"),
        )
    } else {
        return None;
    };
    if fits_i32(lo, hi) {
        Some((lo, hi))
    } else {
        None
    }
}

fn div_range(expr: &Expr, dividend: Option<Interval>) -> Option<Interval> {
    let Expr::Binary { op, right, .. } = expr else {
        return None;
    };
    let divisor = literal_value(right)?;
    if divisor == 0 {
        return None;
    }
    let dividend = dividend.unwrap_or((I32_MIN, I32_MAX));
    if divisor == -1 && dividend.0 <= I32_MIN && I32_MIN <= dividend.1 {
        return None;
    }
    if op == "%" {
        let bound = divisor.abs() - 1;
        return Some((-bound, bound));
    }
    let ends = [
        div_trunc(dividend.0, divisor),
        div_trunc(dividend.1, divisor),
    ];
    Some((
        *ends.iter().min().expect("div"),
        *ends.iter().max().expect("div"),
    ))
}

enum RangeItem<'a> {
    Enter(&'a Expr),
    Field(&'a Expr),
    Neg(&'a Expr),
    Bin(&'a Expr),
}

fn expr_key(expr: &Expr) -> usize {
    expr as *const Expr as usize
}

fn remember(emitter: &mut Emitter<'_>, expr: &Expr, interval: Option<Interval>) -> Option<Interval> {
    emitter.range_cache.insert(expr_key(expr), interval);
    interval
}

fn range_of(expr: &Expr, emitter: &mut Emitter<'_>) -> Option<Interval> {
    if let Some(cached) = emitter.range_cache.get(&expr_key(expr)) {
        return *cached;
    }
    let mut values: Vec<Option<Interval>> = Vec::new();
    let mut stack = vec![RangeItem::Enter(expr)];
    while let Some(item) = stack.pop() {
        match item {
            RangeItem::Enter(node) => {
                if let Some(cached) = emitter.range_cache.get(&expr_key(node)) {
                    values.push(*cached);
                    continue;
                }
                if let Some(literal) = literal_value(node) {
                    let interval = if fits_i32(literal, literal) {
                        Some((literal, literal))
                    } else {
                        None
                    };
                    values.push(remember(emitter, node, interval));
                    continue;
                }
                match node {
                    Expr::Name { name, .. } => {
                        let interval = if emitter.assigned.contains(name) {
                            None
                        } else {
                            emitter.ranges.get(name).copied().flatten()
                        };
                        values.push(remember(emitter, node, interval));
                    }
                    Expr::FieldAccess { .. } => {
                        if let Some(field_expr) = struct_field(node, emitter) {
                            stack.push(RangeItem::Field(node));
                            stack.push(RangeItem::Enter(field_expr));
                        } else {
                            let interval = field_range(node, emitter);
                            values.push(remember(emitter, node, interval));
                        }
                    }
                    Expr::Unary { op, expr, .. } if op == "-" => {
                        stack.push(RangeItem::Neg(node));
                        stack.push(RangeItem::Enter(expr));
                    }
                    Expr::Binary { left, right, .. } => {
                        stack.push(RangeItem::Bin(node));
                        stack.push(RangeItem::Enter(right));
                        stack.push(RangeItem::Enter(left));
                    }
                    Expr::Call {
                        callee: Callee::Name { name, .. },
                        ..
                    } if name == "len" => {
                        values.push(remember(emitter, node, Some((0, I32_MAX))));
                    }
                    _ => values.push(remember(emitter, node, None)),
                }
            }
            RangeItem::Field(node) => {
                let interval = *values.last().expect("field range");
                remember(emitter, node, interval);
            }
            RangeItem::Neg(node) => {
                let inner = values.pop().expect("neg range");
                values.push(remember(emitter, node, neg_range(inner)));
            }
            RangeItem::Bin(node) => {
                let right = values.pop().expect("right range");
                let left = values.pop().expect("left range");
                values.push(remember(emitter, node, binary_range(node, left, right)));
            }
        }
    }
    values.pop().expect("range walk")
}

fn op_fits(expr: &Expr, emitter: &mut Emitter<'_>) -> bool {
    range_of(expr, emitter).is_some()
}

fn record_let(emitter: &mut Emitter<'_>, name: &str, init: Option<&Expr>) {
    emitter.fields.retain(|(owner, _), _| owner != name);
    let Some(init) = init else {
        emitter.ranges.insert(name.to_string(), None);
        emitter.range_cache.clear();
        return;
    };
    if emitter.assigned.contains(name) {
        emitter.ranges.insert(name.to_string(), None);
        emitter.range_cache.clear();
        return;
    }
    emitter.range_cache.clear();
    let interval = range_of(init, emitter);
    emitter.ranges.insert(name.to_string(), interval);
    if let Expr::StructLit { fields, .. } = init {
        for (field, value, _) in fields {
            let field_interval = range_of(value, emitter);
            emitter
                .fields
                .insert((name.to_string(), field.clone()), field_interval);
        }
    }
}

fn induction_range(start: &Expr, end: &Expr) -> Option<Interval> {
    let start = literal_value(start)?;
    let end = literal_value(end)?;
    if start >= end || !fits_i32(start, end) {
        return None;
    }
    Some((start, end - 1))
}

fn range_step(name: &str, end: &Expr) -> String {
    let var = var_name(name);
    if literal_value(end).is_some() {
        format!("{var} = ({var} + INT32_C(1));")
    } else {
        format!("{var} = lm_add_i32({var}, INT32_C(1));")
    }
}

struct Writer {
    lines: Vec<String>,
    level: usize,
}

impl Writer {
    fn new() -> Self {
        Self {
            lines: Vec::new(),
            level: 0,
        }
    }

    fn line(&mut self, text: &str) {
        if text.is_empty() {
            self.lines.push(String::new());
        } else {
            self.lines
                .push(format!("{}{text}", "    ".repeat(self.level)));
        }
    }

    fn text(&self) -> String {
        let mut out = self.lines.join("\n");
        out.push('\n');
        out
    }
}

const ARITH_HELPERS: [&str; 6] = [
    "lm_add_i32",
    "lm_sub_i32",
    "lm_mul_i32",
    "lm_neg_i32",
    "lm_div_i32",
    "lm_mod_i32",
];

pub fn emit_c(program: &Program, typed: &Typed, entry_name: Option<&str>) -> String {
    reset_consts();
    let mut types = Writer::new();
    let mut funcs = Writer::new();
    let order = order(program);
    let slice_types = collect_slice_types(program, typed, &order);
    let option_types = collect_option_types(program, typed, &order);

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for enum_decl in &module.enums {
            types.line("typedef enum {");
            types.level += 1;
            for (idx, variant) in enum_decl.variants.iter().enumerate() {
                let comma = if idx + 1 < enum_decl.variants.len() {
                    ","
                } else {
                    ""
                };
                types.line(&format!(
                    "{}{comma}",
                    enum_variant(name, &enum_decl.name, &variant.name)
                ));
            }
            types.level -= 1;
            types.line(&format!("}} {};", type_ident(name, &enum_decl.name)));
            types.line("");
        }
    }

    let non_struct_slices: Vec<&String> = slice_types
        .iter()
        .filter(|ty| !is_struct_type(slice_elem(ty)))
        .collect();
    for st in non_struct_slices {
        emit_slice_typedef(&mut types, st);
    }

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for struct_decl in &module.structs {
            types.line("typedef struct {");
            types.level += 1;
            for field in &struct_decl.fields {
                let ty = resolve_typeref(program, name, &field.ty);
                types.line(&format!("{} {};", c_type(&ty), field_name(&field.name)));
            }
            types.level -= 1;
            types.line(&format!("}} {};", type_ident(name, &struct_decl.name)));
            types.line("");
        }
    }

    let struct_slices: Vec<&String> = slice_types
        .iter()
        .filter(|ty| is_struct_type(slice_elem(ty)))
        .collect();
    for st in struct_slices {
        emit_slice_typedef(&mut types, st);
    }

    for ot in &option_types {
        emit_option_def(&mut types, ot);
    }

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for func in &module.funcs {
            funcs.line(&format!(
                "{};",
                prototype(program, name, func, entry_name)
            ));
        }
    }
    funcs.line("");

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for func in &module.funcs {
            emit_function(&mut funcs, program, typed, name, func, entry_name);
            funcs.line("");
        }
    }

    let mut types_text = types.text();
    let funcs_text = funcs.text();
    let body_text = format!("{types_text}{funcs_text}");
    let used: Vec<&str> = ARITH_HELPERS
        .iter()
        .copied()
        .filter(|name| body_text.contains(&format!("{name}(")))
        .collect();
    let mut helpers = Writer::new();
    if body_text.contains("lm_trap(") || !used.is_empty() {
        emit_trap(&mut helpers);
    }
    emit_arith_helpers(&mut helpers, &used);
    for st in &slice_types {
        emit_slice_def(&mut helpers, st);
    }
    let helpers_text = helpers.text();

    let mut writer = Writer::new();
    writer.line("#include <stdbool.h>");
    writer.line("#include <stdint.h>");
    writer.line("#include <inttypes.h>");
    writer.line("#include <stdio.h>");
    writer.line("#include <stdlib.h>");
    writer.line("#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT");
    writer.line("#include <unistd.h>");
    writer.line("#endif");
    writer.line("");
    emit_constants(&mut writer);

    let (funcs_text, frame_types) = split_long_functions(&funcs_text);
    types_text.push_str(&frame_types);
    let mut out = writer.text();
    if !types_text.trim().is_empty() {
        out.push_str(&types_text);
    }
    if !helpers_text.trim().is_empty() {
        out.push_str(&helpers_text);
    }
    out.push_str(&funcs_text);
    out
}

fn return_type(signature: &str) -> String {
    let head = signature.split('(').next().unwrap_or("");
    let name = head.split_whitespace().last().unwrap_or("");
    let mut ty = head[..head.rfind(name).unwrap_or(0)].trim().to_string();
    if let Some(rest) = ty.strip_prefix("static ") {
        ty = rest.to_string();
    }
    ty
}

fn rewrite_returns(lines: &[String]) -> (Vec<String>, bool) {
    let mut out = Vec::new();
    let mut found = false;
    for line in lines {
        let trimmed = line.trim_start();
        if let Some(expr) = trimmed
            .strip_prefix("return ")
            .and_then(|rest| rest.strip_suffix(';'))
        {
            found = true;
            let indent = &line[..line.len() - trimmed.len()];
            out.push(format!("{indent}lm_frame->ret = {expr};"));
            out.push(format!("{indent}lm_frame->returned = true;"));
            out.push(format!("{indent}return;"));
        } else {
            out.push(line.clone());
        }
    }
    (out, found)
}

fn hoist_prefix(func: &str) -> String {
    if func == "main" {
        "lm_main".to_string()
    } else if func.starts_with("lm_") {
        func.to_string()
    } else {
        format!("lm_{func}")
    }
}

fn rename_locals(text: &str, names: &[(String, String)]) -> String {
    if names.is_empty() {
        return text.to_string();
    }
    let mut out = String::new();
    let bytes = text.as_bytes();
    let mut index = 0;
    while index < bytes.len() {
        let start = index;
        if bytes[index].is_ascii_alphabetic() || bytes[index] == b'_' {
            index += 1;
            while index < bytes.len()
                && (bytes[index].is_ascii_alphanumeric() || bytes[index] == b'_')
            {
                index += 1;
            }
            let word = &text[start..index];
            if let Some((_, renamed)) = names.iter().find(|(name, _)| name == word) {
                out.push_str(renamed);
            } else {
                out.push_str(word);
            }
        } else {
            out.push(bytes[index] as char);
            index += 1;
        }
    }
    out
}

fn signature_params(signature: &str) -> Vec<(String, String)> {
    let start = signature.find('(').unwrap_or(0) + 1;
    let end = signature.rfind(')').unwrap_or(signature.len());
    let inside = signature[start..end].trim();
    if inside.is_empty() || inside == "void" {
        return Vec::new();
    }
    inside
        .split(',')
        .map(|part| {
            let piece = part.trim();
            let local = piece.split_whitespace().last().unwrap_or("").to_string();
            let ty = piece[..piece.rfind(&local).unwrap_or(0)].trim().to_string();
            (ty, local)
        })
        .collect()
}

fn declaration(line: &str) -> Option<(String, String, Option<String>)> {
    let indent = line.len() - line.trim_start().len();
    if indent < 4 || indent % 4 != 0 || !line.ends_with(';') {
        return None;
    }
    let body = line.trim().trim_end_matches(';');
    let (left, init) = if let Some((left, init)) = body.split_once(" = ") {
        (left, Some(init.to_string()))
    } else {
        (body, None)
    };
    let mut parts = left.split_whitespace().collect::<Vec<_>>();
    if parts.len() < 2 {
        return None;
    }
    let local = parts.pop()?.to_string();
    if !local
        .chars()
        .next()
        .is_some_and(|ch| ch.is_ascii_alphabetic() || ch == '_')
        || !local
            .chars()
            .all(|ch| ch.is_ascii_alphanumeric() || ch == '_')
    {
        return None;
    }
    let ty = parts.join(" ");
    if ty.is_empty() {
        return None;
    }
    Some((ty, local, init))
}

fn top_statements(lines: &[String]) -> Vec<Vec<String>> {
    let mut statements = Vec::new();
    let mut current = Vec::new();
    let mut depth = 0i32;
    for line in lines {
        current.push(line.clone());
        depth += line.matches('{').count() as i32;
        depth -= line.matches('}').count() as i32;
        if depth == 0 {
            statements.push(current);
            current = Vec::new();
        }
    }
    if !current.is_empty() {
        statements.push(current);
    }
    statements
}


fn split_top_commas(text: &str) -> Vec<String> {
    let mut parts = Vec::new();
    let mut current = String::new();
    let mut depth = 0i32;
    for ch in text.chars() {
        if matches!(ch, '{' | '(' | '[') {
            depth += 1;
        } else if matches!(ch, '}' | ')' | ']') {
            depth -= 1;
        }
        if ch == ',' && depth == 0 {
            let piece = current.trim().to_string();
            if !piece.is_empty() {
                parts.push(piece);
            }
            current.clear();
            continue;
        }
        current.push(ch);
    }
    let tail = current.trim().to_string();
    if !tail.is_empty() {
        parts.push(tail);
    }
    parts
}

fn hoist_slice_literals(lines: &[String], fields: &mut Vec<(String, String)>) -> Vec<String> {
    let mut out = Vec::new();
    let mut counter = 0usize;
    let needle = "[]){";
    for line in lines {
        let mut assigns = Vec::new();
        let mut rewritten = line.clone();
        let mut search_from = 0usize;
        loop {
            let Some(rel) = rewritten[search_from..].find(needle) else {
                break;
            };
            let marker = search_from + rel;
            let Some(start) = rewritten[search_from..marker].rfind('(').map(|at| search_from + at) else {
                break;
            };
            let storage = &rewritten[start + 1..marker];
            if storage.contains('(') || storage.contains('{') || storage.trim().is_empty() {
                search_from = marker + needle.len();
                continue;
            }
            let body_start = marker + needle.len();
            let mut depth = 1i32;
            let mut index = body_start;
            let bytes = rewritten.as_bytes();
            while index < bytes.len() && depth > 0 {
                if bytes[index] == b'{' {
                    depth += 1;
                } else if bytes[index] == b'}' {
                    depth -= 1;
                }
                index += 1;
            }
            if depth != 0 {
                break;
            }
            let elements = split_top_commas(&rewritten[body_start..index - 1]);
            let elem_ty = storage.replace("const ", "").replace("[]", "").trim().to_string();
            let name = format!("lm_lit_{counter}");
            counter += 1;
            fields.push((elem_ty, format!("{name}[{}]", elements.len())));
            let indent_len = line.len() - line.trim_start().len();
            let indent = &line[..indent_len];
            for (elem_index, element) in elements.iter().enumerate() {
                assigns.push(format!("{indent}lm_frame->{name}[{elem_index}] = {element};"));
            }
            let replacement = format!("lm_frame->{name}");
            rewritten = format!("{}{}{}", &rewritten[..start], replacement, &rewritten[index..]);
            search_from = start + replacement.len();
        }
        out.extend(assigns);
        out.push(rewritten);
    }
    out
}

fn rename_scoped(text: &str, names: &[(String, String)], shadowed: &[String]) -> String {
    let active: Vec<(String, String)> = names
        .iter()
        .filter(|(name, _)| !shadowed.iter().any(|item| item == name))
        .cloned()
        .collect();
    rename_locals(text, &active)
}

fn rename_body(lines: &[String], names: &[(String, String)], depth1: &[String]) -> Vec<String> {
    let mut out = Vec::new();
    let mut scopes: Vec<Vec<String>> = vec![Vec::new()];
    let mut depth = 0i32;
    for line in lines {
        let mut shadowed = Vec::new();
        for scope in &scopes {
            shadowed.extend(scope.iter().cloned());
        }
        if let Some((ty, local, init)) = declaration(line) {
            let indent_len = line.len() - line.trim_start().len();
            let indent = &line[..indent_len];
            let renamed_init = init.as_ref().map(|value| rename_scoped(value, names, &shadowed));
            if indent == "    " && depth1.iter().any(|name| name == &local) {
                if let Some(renamed_init) = renamed_init {
                    out.push(format!("    lm_frame->{local} = {renamed_init};"));
                }
            } else if let Some(renamed_init) = renamed_init {
                out.push(format!("{indent}{ty} {local} = {renamed_init};"));
                scopes.last_mut().unwrap().push(local);
            } else {
                out.push(format!("{indent}{ty} {local};"));
                scopes.last_mut().unwrap().push(local);
            }
        } else {
            out.push(rename_scoped(line, names, &shadowed));
        }
        depth += line.matches('{').count() as i32;
        depth -= line.matches('}').count() as i32;
        while (scopes.len() as i32) - 1 < depth {
            scopes.push(Vec::new());
        }
        while (scopes.len() as i32) - 1 > depth && scopes.len() > 1 {
            scopes.pop();
        }
    }
    out
}

fn maybe_split_function(block: &[String]) -> (Vec<String>, String) {
    if block.iter().filter(|line| !line.trim().is_empty()).count() <= 40 {
        return (block.to_vec(), String::new());
    }
    let signature = block[0].clone();
    let name = signature
        .split('(')
        .next()
        .unwrap_or("")
        .split_whitespace()
        .last()
        .unwrap_or("")
        .to_string();
    let prefix = hoist_prefix(&name);
    let frame_ty = format!("{prefix}_frame");
    let body = &block[1..block.len() - 1];
    let mut fields: Vec<(String, String)> = Vec::new();
    let mut part_names: Vec<(String, String)> = Vec::new();
    let mut caller_names: Vec<(String, String)> = Vec::new();
    let mut assigns = Vec::new();
    let params = signature_params(&signature);
    for (ty, local) in &params {
        fields.push((ty.clone(), local.clone()));
        part_names.push((local.clone(), format!("lm_frame->{local}")));
        assigns.push(format!("    lm_frame.{local} = {local};"));
    }
    let mut depth1: Vec<String> = Vec::new();
    for line in body {
        if let Some((ty, local, _init)) = declaration(line) {
            let indent_len = line.len() - line.trim_start().len();
            if &line[..indent_len] != "    " || depth1.iter().any(|name| name == &local) {
                continue;
            }
            fields.push((ty, local.clone()));
            depth1.push(local.clone());
            part_names.push((local.clone(), format!("lm_frame->{local}")));
            caller_names.push((local.clone(), format!("lm_frame.{local}")));
        }
    }
    let mut statements = top_statements(body);
    let mut ret = Vec::new();
    if statements
        .last()
        .and_then(|stmt| stmt.first())
        .is_some_and(|line| line.trim().starts_with("return "))
    {
        let last = statements.pop().unwrap_or_default();
        ret = last
            .iter()
            .map(|line| rename_scoped(line, &caller_names, &[]))
            .collect();
    }
    let kept: Vec<String> = statements.into_iter().flatten().collect();
    let kept = rename_body(&kept, &part_names, &depth1);
    let kept = hoist_slice_literals(&kept, &mut fields);
    let statements = top_statements(&kept);
    let mut parts: Vec<Vec<String>> = Vec::new();
    let mut current = Vec::new();
    let mut current_lines = 0usize;
    for stmt in statements {
        let stmt_lines = stmt.iter().filter(|line| !line.trim().is_empty()).count();
        if !current.is_empty() && current_lines + stmt_lines > 38 {
            parts.push(current);
            current = Vec::new();
            current_lines = 0;
        }
        current.extend(stmt);
        current_lines += stmt_lines;
    }
    if !current.is_empty() {
        parts.push(current);
    }
    let mut early = false;
    let mut rewritten_parts = Vec::new();
    for part in parts {
        let (rewritten_part, found) = rewrite_returns(&part);
        early = early || found;
        rewritten_parts.push(rewritten_part);
    }
    let parts = rewritten_parts;
    if early {
        fields.push((return_type(&signature), "ret".to_string()));
        fields.push(("bool".to_string(), "returned".to_string()));
    }
    let mut frame = String::from("typedef struct {\n");
    for (ty, local) in &fields {
        frame.push_str(&format!("    {ty} {local};\n"));
    }
    frame.push_str(&format!("}} {frame_ty};\n\n"));
    let mut rewritten = Vec::new();
    for part_index in 0..parts.len() {
        rewritten.push(format!(
            "static void {prefix}_part_{part_index}({frame_ty} *lm_frame);"
        ));
    }
    rewritten.push(String::new());
    for (part_index, part) in parts.iter().enumerate() {
        rewritten.push(format!(
            "static void {prefix}_part_{part_index}({frame_ty} *lm_frame) {{"
        ));
        rewritten.extend(part.iter().cloned());
        rewritten.push("}".to_string());
        rewritten.push(String::new());
    }
    rewritten.push(signature);
    rewritten.push(format!("    {frame_ty} lm_frame;"));
    rewritten.extend(assigns);
    if early {
        rewritten.push("    lm_frame.returned = false;".to_string());
    }
    for part_index in 0..parts.len() {
        rewritten.push(format!("    {prefix}_part_{part_index}(&lm_frame);"));
        if early {
            rewritten.push("    if (lm_frame.returned) {".to_string());
            rewritten.push("        return lm_frame.ret;".to_string());
            rewritten.push("    }".to_string());
        }
    }
    if early && ret.is_empty() {
        rewritten.push("    return lm_frame.ret;".to_string());
    }
    rewritten.extend(ret);
    rewritten.push("}".to_string());
    (rewritten, frame)
}

fn split_long_functions(text: &str) -> (String, String) {
    let lines: Vec<String> = text.lines().map(str::to_string).collect();
    let mut frames = String::new();
    let mut rewritten_funcs = Vec::new();
    let mut prefix = Vec::new();
    let mut index = 0;
    let mut seen_func = false;
    while index < lines.len() {
        let line = &lines[index];
        if line.ends_with(" {") && !line.starts_with(' ') && !line.starts_with('#') {
            seen_func = true;
            let mut end = index + 1;
            while end < lines.len() && lines[end] != "}" {
                end += 1;
            }
            let block = lines[index..=end].to_vec();
            let (rewritten, frame) = maybe_split_function(&block);
            frames.push_str(&frame);
            rewritten_funcs.extend(rewritten);
            index = end + 1;
            continue;
        }
        if seen_func {
            rewritten_funcs.push(line.clone());
        } else {
            prefix.push(line.clone());
        }
        index += 1;
    }
    let mut out = prefix;
    out.extend(rewritten_funcs);
    let mut joined = out.join("\n");
    joined.push('\n');
    (joined, frames)
}

fn emit_trap_exit(writer: &mut Writer) {
    writer.line("#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT && !defined(__wasi__)");
    writer.line("_exit(134);");
    writer.line("#else");
    writer.line("abort();");
    writer.line("#endif");
}

fn emit_trap(writer: &mut Writer) {
    writer.line("static void lm_trap(const char *msg) {");
    writer.level += 1;
    writer.line("fprintf(stderr, \"panic: %s\\n\", msg);");
    writer.line("fflush(stderr);");
    emit_trap_exit(writer);
    writer.level -= 1;
    writer.line("}");
    writer.line("");
}

fn emit_arith_helpers(writer: &mut Writer, used: &[&str]) {
    if used.contains(&"lm_add_i32") {
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_add_i32(int32_t a, int32_t b) {",
        );
        writer.level += 1;
        writer.line("int32_t r;");
        writer.line("if (__builtin_add_overflow(a, b, &r)) {");
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return r;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
    if used.contains(&"lm_sub_i32") {
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_sub_i32(int32_t a, int32_t b) {",
        );
        writer.level += 1;
        writer.line("int32_t r;");
        writer.line("if (__builtin_sub_overflow(a, b, &r)) {");
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return r;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
    if used.contains(&"lm_mul_i32") {
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_mul_i32(int32_t a, int32_t b) {",
        );
        writer.level += 1;
        writer.line("int32_t r;");
        writer.line("if (__builtin_mul_overflow(a, b, &r)) {");
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return r;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
    if used.contains(&"lm_neg_i32") {
        writer.line("static inline __attribute__((always_inline)) int32_t lm_neg_i32(int32_t x) {");
        writer.level += 1;
        writer.line("int32_t r;");
        writer.line("if (__builtin_sub_overflow(INT32_C(0), x, &r)) {");
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return r;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
    if used.contains(&"lm_div_i32") {
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_div_i32(int32_t a, int32_t b) {",
        );
        writer.level += 1;
        writer.line("if (b == 0) {");
        writer.level += 1;
        writer.line("lm_trap(\"division by zero\");");
        writer.level -= 1;
        writer.line("}");
        writer.line(&format!(
            "if (a == INT32_MIN && b == {}) {{",
            i32_lit(-1)
        ));
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return a / b;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
    if used.contains(&"lm_mod_i32") {
        writer.line(
            "static inline __attribute__((always_inline)) int32_t lm_mod_i32(int32_t a, int32_t b) {",
        );
        writer.level += 1;
        writer.line("if (b == 0) {");
        writer.level += 1;
        writer.line("lm_trap(\"modulo by zero\");");
        writer.level -= 1;
        writer.line("}");
        writer.line(&format!(
            "if (a == INT32_MIN && b == {}) {{",
            i32_lit(-1)
        ));
        writer.level += 1;
        writer.line("lm_trap(\"integer overflow\");");
        writer.level -= 1;
        writer.line("}");
        writer.line("return a % b;");
        writer.level -= 1;
        writer.line("}");
        writer.line("");
    }
}

fn emit_slice_typedef(writer: &mut Writer, slice_ty: &str) {
    let elem = slice_elem(slice_ty);
    let sname = slice_c_name(slice_ty);
    writer.line("typedef struct {");
    writer.level += 1;
    writer.line(&format!("{} *data;", slice_elem_storage(elem)));
    writer.line("int32_t len;");
    writer.level -= 1;
    writer.line(&format!("}} {sname};"));
    writer.line("");
}

fn emit_slice_def(writer: &mut Writer, slice_ty: &str) {
    let elem = slice_elem(slice_ty);
    let c_elem = c_type(elem);
    let sname = slice_c_name(slice_ty);
    let iname = slice_idx_name(slice_ty);
    writer.line(&format!(
        "static {c_elem} {iname}({sname} s, int32_t i) {{"
    ));
    writer.level += 1;
    writer.line("if (i < 0 || i >= s.len) {");
    writer.level += 1;
    writer.line(
        "fprintf(stderr, \"panic: slice index %\" PRId32 \" out of bounds (len %\" PRId32 \")\\n\", i, s.len);",
    );
    writer.line("fflush(stderr);");
    emit_trap_exit(writer);
    writer.level -= 1;
    writer.line("}");
    writer.line("return s.data[i];");
    writer.level -= 1;
    writer.line("}");
    writer.line("");
}

fn collect_slice_types(program: &Program, typed: &Typed, order: &[String]) -> Vec<String> {
    let mut seen = Vec::new();
    for name in order {
        let module = &program.pair(name).expect("module").source;
        for struct_decl in &module.structs {
            for field in &struct_decl.fields {
                add_slice(&mut seen, Some(&resolve_typeref(program, name, &field.ty)));
            }
        }
        for func in &module.funcs {
            for param in &func.params {
                add_slice(&mut seen, Some(&resolve_typeref(program, name, &param.ty)));
            }
            add_slice(&mut seen, Some(&resolve_typeref(program, name, &func.ret)));
            if let Some(decreases) = &func.decreases {
                walk_expr_slices(typed, decreases, &mut seen);
            }
            walk_stmt_slices(typed, func.body.as_deref().unwrap_or(&[]), &mut seen);
        }
    }
    seen
}

fn collect_option_types(program: &Program, typed: &Typed, order: &[String]) -> Vec<String> {
    let mut seen = Vec::new();
    for name in order {
        let module = &program.pair(name).expect("module").source;
        for func in &module.funcs {
            for param in &func.params {
                add_option(&mut seen, Some(&resolve_typeref(program, name, &param.ty)));
            }
            add_option(&mut seen, Some(&resolve_typeref(program, name, &func.ret)));
            walk_stmt_options(typed, func.body.as_deref().unwrap_or(&[]), &mut seen);
        }
    }
    seen
}

fn add_slice(seen: &mut Vec<String>, ty: Option<&str>) {
    if let Some(ty) = ty {
        if is_slice_type(ty) && !seen.iter().any(|item| item == ty) {
            seen.push(ty.to_string());
        }
    }
}

fn add_option(seen: &mut Vec<String>, ty: Option<&str>) {
    if let Some(ty) = ty {
        if is_option_type(ty) && !seen.iter().any(|item| item == ty) {
            seen.push(ty.to_string());
        }
    }
}

fn walk_expr_slices(typed: &Typed, expr: &Expr, seen: &mut Vec<String>) {
    let mut stack = vec![expr];
    while let Some(node) = stack.pop() {
        add_slice(seen, typed.expr_ty(node));
        push_expr_children(node, &mut stack);
    }
}

fn walk_expr_options(typed: &Typed, expr: &Expr, seen: &mut Vec<String>) {
    let mut stack = vec![expr];
    while let Some(node) = stack.pop() {
        add_option(seen, typed.expr_ty(node));
        push_expr_children(node, &mut stack);
    }
}

fn push_expr_children<'a>(node: &'a Expr, stack: &mut Vec<&'a Expr>) {
    match node {
        Expr::Unary { expr, .. } => stack.push(expr),
        Expr::Binary { left, right, .. } => {
            stack.push(right);
            stack.push(left);
        }
        Expr::Call { args, .. } => {
            for arg in args.iter().rev() {
                stack.push(arg);
            }
        }
        Expr::FieldAccess { target, .. } => stack.push(target),
        Expr::StructLit { fields, .. } => {
            for (_, value, _) in fields.iter().rev() {
                stack.push(value);
            }
        }
        Expr::SliceLit { elements, .. } => {
            for item in elements.iter().rev() {
                stack.push(item);
            }
        }
        Expr::Index { target, index, .. } => {
            stack.push(index);
            stack.push(target);
        }
        Expr::Range { start, end, .. } => {
            stack.push(end);
            stack.push(start);
        }
        Expr::Fold { domain, body, .. } => {
            stack.push(body);
            stack.push(domain);
        }
        Expr::NotationPrefix { expr, .. } => stack.push(expr),
        Expr::NotationInfix { left, right, .. } => {
            stack.push(right);
            stack.push(left);
        }
        _ => {}
    }
}

fn walk_stmt_slices(typed: &Typed, stmts: &[Stmt], seen: &mut Vec<String>) {
    let mut stack: Vec<&Stmt> = stmts.iter().rev().collect();
    while let Some(stmt) = stack.pop() {
        match stmt {
            Stmt::Let { init, .. } => {
                add_slice(seen, typed.let_ty(stmt));
                if let Some(init) = init {
                    walk_expr_slices(typed, init, seen);
                }
            }
            Stmt::Assign { expr, .. } | Stmt::Return { expr, .. } | Stmt::Expr { expr, .. } => {
                walk_expr_slices(typed, expr, seen);
            }
            Stmt::If {
                cond,
                then_body,
                else_body,
                ..
            } => {
                walk_expr_slices(typed, cond, seen);
                if let Some(else_body) = else_body {
                    stack.extend(else_body.iter().rev());
                }
                stack.extend(then_body.iter().rev());
            }
            Stmt::While { cond, body, .. } => {
                walk_expr_slices(typed, cond, seen);
                stack.extend(body.iter().rev());
            }
            Stmt::Forever { body, .. } | Stmt::Escape { body, .. } => {
                stack.extend(body.iter().rev());
            }
        }
    }
}

fn walk_stmt_options(typed: &Typed, stmts: &[Stmt], seen: &mut Vec<String>) {
    let mut stack: Vec<&Stmt> = stmts.iter().rev().collect();
    while let Some(stmt) = stack.pop() {
        match stmt {
            Stmt::Let { init, .. } => {
                add_option(seen, typed.let_ty(stmt));
                if let Some(init) = init {
                    walk_expr_options(typed, init, seen);
                }
            }
            Stmt::Assign { expr, .. } | Stmt::Return { expr, .. } | Stmt::Expr { expr, .. } => {
                walk_expr_options(typed, expr, seen);
            }
            Stmt::If {
                cond,
                then_body,
                else_body,
                ..
            } => {
                walk_expr_options(typed, cond, seen);
                if let Some(else_body) = else_body {
                    stack.extend(else_body.iter().rev());
                }
                stack.extend(then_body.iter().rev());
            }
            Stmt::While { cond, body, .. } => {
                walk_expr_options(typed, cond, seen);
                stack.extend(body.iter().rev());
            }
            Stmt::Forever { body, .. } | Stmt::Escape { body, .. } => {
                stack.extend(body.iter().rev());
            }
        }
    }
}

fn emit_option_def(writer: &mut Writer, opt_ty: &str) {
    let elem = option_elem(opt_ty);
    writer.line("typedef struct {");
    writer.level += 1;
    writer.line("bool some;");
    writer.line(&format!("{} value;", c_type(elem)));
    writer.level -= 1;
    writer.line(&format!("}} {};", option_c_name(opt_ty)));
    writer.line("");
}

fn resolve_typeref(program: &Program, current_mod: &str, type_ref: &TypeRef) -> String {
    let target_mod = type_ref.module.as_deref().unwrap_or(current_mod);
    let base = if type_ref.module.is_none() && matches!(type_ref.name.as_str(), "i32" | "bool" | "string")
    {
        type_ref.name.clone()
    } else {
        let module = &program.pair(target_mod).expect("module").source;
        if module.structs.iter().any(|item| item.name == type_ref.name) {
            format!("struct:{target_mod}:{}", type_ref.name)
        } else {
            format!("enum:{target_mod}:{}", type_ref.name)
        }
    };
    if type_ref.is_option {
        return format!("?{base}");
    }
    if type_ref.is_slice {
        format!("[]{base}")
    } else {
        base
    }
}

fn zero_value(ty: &str) -> String {
    if ty == "i32" {
        return "INT32_C(0)".to_string();
    }
    if ty == "bool" {
        return "false".to_string();
    }
    if ty == "string" {
        return "NULL".to_string();
    }
    if is_option_type(ty) {
        return format!(
            "({}){{ false, {} }}",
            c_type(ty),
            zero_value(option_elem(ty))
        );
    }
    "{0}".to_string()
}

fn c_type(ty: &str) -> String {
    match ty {
        "i32" => "int32_t".to_string(),
        "bool" => "bool".to_string(),
        "string" => "const char *".to_string(),
        _ if is_option_type(ty) => option_c_name(ty),
        _ if is_slice_type(ty) => slice_c_name(ty),
        _ if is_struct_type(ty) || is_enum_type(ty) => {
            let (module, name) = parse_named_type(ty);
            type_ident(module, name)
        }
        other => other.to_string(),
    }
}

fn mangle_type(ty: &str) -> String {
    match ty {
        "i32" | "bool" | "string" => ty.to_string(),
        _ if is_option_type(ty) => format!("opt_{}", mangle_type(option_elem(ty))),
        _ if is_slice_type(ty) => format!("slice_{}", mangle_type(slice_elem(ty))),
        _ if is_struct_type(ty) || is_enum_type(ty) => {
            let (module, name) = parse_named_type(ty);
            format!("{}_{}", c_ident(module), c_ident(name))
        }
        other => other.to_string(),
    }
}

fn slice_elem_storage(elem: &str) -> String {
    // string is already `const char *`; a second `const` is a C error.
    if elem == "string" {
        "const char *".to_string()
    } else {
        format!("const {}", c_type(elem))
    }
}

fn slice_c_name(slice_ty: &str) -> String {
    format!("lm_slice_{}", mangle_type(slice_elem(slice_ty)))
}

fn slice_idx_name(slice_ty: &str) -> String {
    format!("lm_idx_{}", mangle_type(slice_elem(slice_ty)))
}

fn option_c_name(opt_ty: &str) -> String {
    format!("lm_opt_{}", mangle_type(option_elem(opt_ty)))
}

pub fn c_ident(name: &str) -> String {
    let mut parts = String::new();
    for ch in name.chars() {
        if ch.is_ascii_alphanumeric() {
            parts.push(ch);
        } else {
            parts.push_str(&format!("_u{:x}_", ch as u32));
        }
    }
    parts
}

fn type_ident(module: &str, name: &str) -> String {
    format!("lm_t_{}_{}", c_ident(module), c_ident(name))
}

fn enum_variant(module: &str, enum_name: &str, variant: &str) -> String {
    format!(
        "lm_e_{}_{}_{}",
        c_ident(module),
        c_ident(enum_name),
        c_ident(variant)
    )
}

fn field_name(name: &str) -> String {
    format!("f_{}", c_ident(name))
}

fn order(program: &Program) -> Vec<String> {
    let mut seen = Vec::new();
    let mut stack = Vec::new();
    visit(program, &program.entry, &mut seen, &mut stack);
    seen
}

fn visit(program: &Program, name: &str, seen: &mut Vec<String>, stack: &mut Vec<String>) {
    if seen.iter().any(|item| item == name) {
        return;
    }
    if stack.iter().any(|item| item == name) {
        panic!("import cycle on {name}");
    }
    stack.push(name.to_string());
    if let Some(pair) = program.pair(name) {
        for (used, _) in &pair.source.uses {
            visit(program, used, seen, stack);
        }
    }
    stack.retain(|item| item != name);
    seen.push(name.to_string());
}

fn c_entry_name(entry_name: Option<&str>) -> &str {
    entry_name.unwrap_or("main")
}

fn prototype(program: &Program, module: &str, func: &Func, entry_name: Option<&str>) -> String {
    if module == program.entry && func.name == "main" {
        if entry_name.is_none() {
            return "int main(void)".to_string();
        }
        return format!("static int {}(void)", c_entry_name(entry_name));
    }
    let mut params = func
        .params
        .iter()
        .map(|param| {
            format!(
                "{} {}",
                c_type(&resolve_typeref(program, module, &param.ty)),
                var_name(&param.name)
            )
        })
        .collect::<Vec<_>>()
        .join(", ");
    if params.is_empty() {
        params = "void".to_string();
    }
    let ret_c = c_type(&resolve_typeref(program, module, &func.ret));
    format!(
        "static {ret_c} {}({params})",
        func_name(program, module, &func.name, entry_name)
    )
}

struct Emitter<'a> {
    writer: &'a mut Writer,
    program: &'a Program,
    typed: &'a Typed,
    module: String,
    entry_name: Option<&'a str>,
    temps: usize,
    func_name: String,
    measure_name: String,
    cycles: std::collections::HashMap<(String, String), usize>,
    ranges: HashMap<String, Option<Interval>>,
    fields: HashMap<(String, String), Option<Interval>>,
    assigned: HashSet<String>,
    range_cache: HashMap<usize, Option<Interval>>,
}

impl Emitter<'_> {
    fn fresh(&mut self, ty: &str) -> String {
        self.temps += 1;
        let name = format!("t_{}", self.temps);
        self.writer.line(&format!("{} {name};", c_type(ty)));
        name
    }

    fn ty_of(&self, expr: &Expr) -> String {
        self.typed
            .expr_ty(expr)
            .unwrap_or("error")
            .to_string()
    }

    fn emit_expr(&mut self, expr: &Expr) -> String {
        let mut values: Vec<String> = Vec::new();
        let mut stack: Vec<EmitItem<'_>> = vec![EmitItem::Enter(expr)];
        while let Some(item) = stack.pop() {
            match item {
                EmitItem::Enter(node) => {
                    if let Expr::Fold { .. } = node {
                        values.push(self.emit_fold(node));
                        continue;
                    }
                    if let Expr::NoneLit { .. } = node {
                        let ty = self.ty_of(node);
                        values.push(format!(
                            "({}){{ false, {} }}",
                            c_type(&ty),
                            zero_value(option_elem(&ty))
                        ));
                        continue;
                    }
                    if let Some(leaf) = emit_leaf(self.typed, node) {
                        values.push(leaf);
                        continue;
                    }
                    if let Some(folded) = folded_compare(node) {
                        values.push(folded.to_string());
                        continue;
                    }
                    if let Expr::Binary { op, left, .. } = node {
                        if matches!(op.as_str(), "&&" | "||" | "=>") {
                            stack.push(EmitItem::ScLeft(node));
                            stack.push(EmitItem::Enter(left));
                            continue;
                        }
                    }
                    stack.push(EmitItem::Combine(node));
                    for child in emit_children(node).into_iter().rev() {
                        stack.push(EmitItem::Enter(child));
                    }
                }
                EmitItem::ScLeft(node) => {
                    let Expr::Binary { op, right, .. } = node else {
                        panic!("short-circuit emit");
                    };
                    let left_val = values.pop().expect("left value");
                    let result = self.fresh("bool");
                    self.writer.line(&format!("{result} = {left_val};"));
                    if op == "&&" {
                        self.writer.line(&format!("if ({result}) {{"));
                    } else if op == "||" {
                        self.writer.line(&format!("if (!{result}) {{"));
                    } else {
                        self.writer.line(&format!("if (!{result}) {{"));
                        self.writer.level += 1;
                        self.writer.line(&format!("{result} = true;"));
                        self.writer.level -= 1;
                        self.writer.line("} else {");
                    }
                    self.writer.level += 1;
                    stack.push(EmitItem::ScRight(node, result));
                    stack.push(EmitItem::Enter(right));
                }
                EmitItem::ScRight(node, result) => {
                    let Expr::Binary { op, .. } = node else {
                        panic!("short-circuit emit");
                    };
                    let right_val = values.pop().expect("right value");
                    if op == "=>" {
                        self.writer.line(&format!("{result} = {right_val};"));
                        self.writer.level -= 1;
                        self.writer.line("}");
                    } else {
                        self.writer.line(&format!("{result} = {right_val};"));
                        self.writer.level -= 1;
                        self.writer.line("} else {");
                        self.writer.level += 1;
                        let fallback = if op == "&&" { "false" } else { "true" };
                        self.writer.line(&format!("{result} = {fallback};"));
                        self.writer.level -= 1;
                        self.writer.line("}");
                    }
                    values.push(result);
                }
                EmitItem::Combine(node) => {
                    let children = emit_children(node);
                    let mut rendered: Vec<String> =
                        children.iter().map(|_| values.pop().expect("child")).collect();
                    rendered.reverse();
                    if let Expr::Call { callee, .. } = node {
                        self.emit_call_measure(node, &rendered);
                        if matches!(callee, Callee::Name { name, .. } if name == "get") {
                            self.writer.line(&format!(
                                "if (!({}).some) {{ lm_trap(\"get of none\"); }}",
                                rendered[0]
                            ));
                        }
                    }
                    let module = self.module.clone();
                    let entry_name = self.entry_name;
                    let combined = combine_expr(
                        self.program,
                        self.typed,
                        &module,
                        node,
                        &rendered,
                        entry_name,
                        self,
                    );
                    let temp = self.fresh(&self.ty_of(node));
                    self.writer.line(&format!("{temp} = {combined};"));
                    values.push(temp);
                }
            }
        }
        values.pop().expect("expression emit")
    }

    fn emit_fold(&mut self, node: &Expr) -> String {
        let Expr::Fold {
            op,
            name,
            domain,
            body,
            ..
        } = node
        else {
            panic!("fold");
        };
        let ty = self.ty_of(node);
        let elem_ty = self
            .typed
            .fold_elem(node)
            .unwrap_or("error")
            .to_string();
        let result = self.fresh(&ty);
        self.writer.line("{");
        self.writer.level += 1;
        let (length_test, step, empty, bind) = if let Expr::Range { start, end, .. } = domain.as_ref()
        {
            let start_val = self.emit_expr(start);
            let end_val = self.emit_expr(end);
            let lo = self.fresh("i32");
            let hi = self.fresh("i32");
            self.writer.line(&format!("{lo} = {start_val};"));
            self.writer.line(&format!("{hi} = {end_val};"));
            self.writer
                .line(&format!("{} {} = {lo};", c_type(&elem_ty), var_name(name)));
            (
                format!("{} < {hi}", var_name(name)),
                range_step(name, end),
                format!("{hi} <= {lo}"),
                None,
            )
        } else {
            let idx = self.fresh("i32");
            self.writer.line(&format!("{idx} = INT32_C(0);"));
            let domain_val = self.emit_expr(domain);
            self.writer
                .line(&format!("{} {};", c_type(&elem_ty), var_name(name)));
            (
                format!("{idx} < ({domain_val}).len"),
                format!("{idx} = ({idx} + INT32_C(1));"),
                format!("({domain_val}).len == INT32_C(0)"),
                Some(format!(
                    "{} = lm_idx_{}({domain_val}, {idx});",
                    var_name(name),
                    mangle_type(&elem_ty)
                )),
            )
        };
        match op.as_str() {
            "sum" => self.writer.line(&format!("{result} = INT32_C(0);")),
            "prod" => self.writer.line(&format!("{result} = INT32_C(1);")),
            "forall" => self.writer.line(&format!("{result} = true;")),
            "exists" => self.writer.line(&format!("{result} = false;")),
            "max" | "min" => {
                self.writer
                    .line(&format!("if ({empty}) {{ lm_trap(\"empty max or min\"); }}"));
                self.writer.line(&format!("{result} = INT32_C(0);"));
            }
            "first" => self.writer.line(&format!(
                "{result} = ({}){{ false, {} }};",
                c_type(&ty),
                zero_value(option_elem(&ty))
            )),
            _ => {}
        }
        let started = if matches!(op.as_str(), "max" | "min") {
            let started = self.fresh("bool");
            self.writer.line(&format!("{started} = false;"));
            Some(started)
        } else {
            None
        };
        self.writer.line(&format!("for (; {length_test}; ) {{"));
        self.writer.level += 1;
        if let Some(bind) = bind {
            self.writer.line(&bind);
        }
        let saved_ranges = self.ranges.clone();
        if let Expr::Range { start, end, .. } = domain.as_ref() {
            self.ranges
                .insert(name.clone(), induction_range(start, end));
        }
        self.range_cache.clear();
        let body_val = self.emit_expr(body);
        self.ranges = saved_ranges;
        self.range_cache.clear();
        match op.as_str() {
            "sum" => self.writer.line(&format!(
                "if (__builtin_add_overflow({result}, {body_val}, &{result})) {{ lm_trap(\"integer overflow\"); }}"
            )),
            "prod" => self.writer.line(&format!(
                "if (__builtin_mul_overflow({result}, {body_val}, &{result})) {{ lm_trap(\"integer overflow\"); }}"
            )),
            "forall" => self
                .writer
                .line(&format!("if (!({body_val})) {{ {result} = false; }}")),
            "exists" => self
                .writer
                .line(&format!("if ({body_val}) {{ {result} = true; }}")),
            "max" => {
                let started = started.expect("started");
                self.writer.line(&format!(
                    "if (!{started}) {{ {result} = {body_val}; {started} = true; }}"
                ));
                self.writer.line(&format!(
                    "else if ({body_val} > {result}) {{ {result} = {body_val}; }}"
                ));
            }
            "min" => {
                let started = started.expect("started");
                self.writer.line(&format!(
                    "if (!{started}) {{ {result} = {body_val}; {started} = true; }}"
                ));
                self.writer.line(&format!(
                    "else if ({body_val} < {result}) {{ {result} = {body_val}; }}"
                ));
            }
            "first" => self.writer.line(&format!(
                "if ({body_val}) {{ {result} = ({}){{ true, {} }}; break; }}",
                c_type(&ty),
                var_name(name)
            )),
            _ => {}
        }
        self.writer.line(&step);
        self.writer.level -= 1;
        self.writer.line("}");
        self.writer.level -= 1;
        self.writer.line("}");
        result
    }

    fn emit_call_measure(&mut self, node: &Expr, rendered: &[String]) {
        let Expr::Call { callee, .. } = node else {
            return;
        };
        let target = match callee {
            Callee::Name { name, .. } => self
                .program
                .pair(&self.module)
                .and_then(|pair| pair.source.funcs.iter().find(|func| func.name == *name)),
            Callee::Select { module, name, .. } => self
                .program
                .pair(module)
                .and_then(|pair| pair.source.funcs.iter().find(|func| func.name == *name)),
        };
        let Some(target) = target else {
            return;
        };
        let Some(decreases) = &target.decreases else {
            return;
        };
        let measure = subst_params(decreases, target, rendered);
        self.writer.line(&format!(
            "if (({measure}) < INT32_C(0)) {{ lm_trap(\"decreases measure is negative\"); }}"
        ));
        let callee_key = match callee {
            Callee::Name { name, .. } => Some((self.module.clone(), name.clone())),
            Callee::Select { module, name, .. } => Some((module.clone(), name.clone())),
        };
        let caller = (self.module.clone(), self.func_name.clone());
        let same_cycle = callee_key.as_ref().is_some_and(|key| {
            self.cycles.contains_key(&caller)
                && self.cycles.contains_key(key)
                && self.cycles.get(&caller) == self.cycles.get(key)
        });
        if same_cycle && !self.measure_name.is_empty() {
            self.writer.line(&format!(
                "if (({measure}) >= {}) {{ lm_trap(\"decreases measure did not fall\"); }}",
                self.measure_name
            ));
        }
    }
}

enum EmitItem<'a> {
    Enter(&'a Expr),
    ScLeft(&'a Expr),
    Combine(&'a Expr),
    ScRight(&'a Expr, String),
}

fn subst_params(expr: &Expr, func: &Func, rendered: &[String]) -> String {
    let names: std::collections::HashMap<_, _> = func
        .params
        .iter()
        .enumerate()
        .filter(|(index, _)| *index < rendered.len())
        .map(|(index, param)| (param.name.clone(), rendered[index].clone()))
        .collect();
    subst_walk(expr, &names)
}

fn subst_walk(node: &Expr, names: &std::collections::HashMap<String, String>) -> String {
    match node {
        Expr::IntLit { value, .. } => i32_lit(value.parse().unwrap_or(0)),
        Expr::Name { name, .. } => names
            .get(name)
            .cloned()
            .unwrap_or_else(|| var_name(name)),
        Expr::Unary { op, expr, .. } if op == "-" => {
            if let Expr::IntLit { value, .. } = expr.as_ref() {
                i32_lit(-(value.parse::<i64>().unwrap_or(0)))
            } else {
                format!("({op}({}))", subst_walk(expr, names))
            }
        }
        Expr::Unary { op, expr, .. } => format!("({op}({}))", subst_walk(expr, names)),
        Expr::Binary {
            op, left, right, ..
        } => format!(
            "({} {op} {})",
            subst_walk(left, names),
            subst_walk(right, names)
        ),
        _ => panic!("decreases measure must be an integer expression"),
    }
}

fn emit_leaf(typed: &Typed, expr: &Expr) -> Option<String> {
    match expr {
        Expr::IntLit { value, .. } => Some(i32_lit(value.parse().unwrap_or(0))),
        Expr::BoolLit { value, .. } => Some(if *value { "true" } else { "false" }.to_string()),
        Expr::StringLit { value, .. } => Some(c_string(value)),
        Expr::Name { name, .. } => Some(var_name(name)),
        Expr::Unary { op, expr, .. } if op == "-" => {
            if let Expr::IntLit { value, .. } = expr.as_ref() {
                Some(i32_lit(-(value.parse::<i64>().unwrap_or(0))))
            } else {
                None
            }
        }
        Expr::FieldAccess { target, field, .. } => {
            if let Some((emod, ename, variant)) = typed.enum_variant(expr) {
                Some(enum_variant(emod, ename, variant))
            } else {
                emit_leaf(typed, target).map(|rendered| format!("({rendered}).{}", field_name(field)))
            }
        }
        Expr::SliceLit { elements, .. } if elements.is_empty() => {
            let ty = typed.expr_ty(expr).expect("slice type");
            Some(format!("({}){{ NULL, INT32_C(0) }}", slice_c_name(ty)))
        }
        _ => None,
    }
}

fn emit_children(expr: &Expr) -> Vec<&Expr> {
    match expr {
        Expr::Unary { expr, .. } => vec![expr],
        Expr::Binary { left, right, .. } => vec![left, right],
        Expr::Call { args, .. } => args.iter().collect(),
        Expr::FieldAccess { target, .. } => vec![target],
        Expr::StructLit { fields, .. } => fields.iter().map(|(_, value, _)| value).collect(),
        Expr::SliceLit { elements, .. } => elements.iter().collect(),
        Expr::Index { target, index, .. } => vec![target, index],
        _ => Vec::new(),
    }
}

fn combine_expr(
    program: &Program,
    typed: &Typed,
    module: &str,
    expr: &Expr,
    rendered: &[String],
    entry_name: Option<&str>,
    emitter: &mut Emitter<'_>,
) -> String {
    match expr {
        Expr::Unary { op, .. } => {
            if op == "-" {
                if op_fits(expr, emitter) {
                    format!("(-{})", rendered[0])
                } else {
                    format!("lm_neg_i32({})", rendered[0])
                }
            } else {
                format!("({op}({}))", rendered[0])
            }
        }
        Expr::Binary { op, .. } => {
            if let Some(folded) = folded_compare(expr) {
                folded.to_string()
            } else if op == "<=>" {
                format!("(({}) == ({}))", rendered[0], rendered[1])
            } else if op == "+" {
                if op_fits(expr, emitter) {
                    format!("({} + {})", rendered[0], rendered[1])
                } else {
                    format!("lm_add_i32({}, {})", rendered[0], rendered[1])
                }
            } else if op == "-" {
                if op_fits(expr, emitter) {
                    format!("({} - {})", rendered[0], rendered[1])
                } else {
                    format!("lm_sub_i32({}, {})", rendered[0], rendered[1])
                }
            } else if op == "*" {
                if op_fits(expr, emitter) {
                    format!("({} * {})", rendered[0], rendered[1])
                } else {
                    format!("lm_mul_i32({}, {})", rendered[0], rendered[1])
                }
            } else if op == "/" {
                if op_fits(expr, emitter) {
                    format!("({} / {})", rendered[0], rendered[1])
                } else {
                    format!("lm_div_i32({}, {})", rendered[0], rendered[1])
                }
            } else if op == "%" {
                if op_fits(expr, emitter) {
                    format!("({} % {})", rendered[0], rendered[1])
                } else {
                    format!("lm_mod_i32({}, {})", rendered[0], rendered[1])
                }
            } else {
                format!("({} {op} {})", rendered[0], rendered[1])
            }
        }
        Expr::Call { callee, .. } => {
            if matches!(callee, Callee::Name { name, .. } if name == "len") {
                return format!("({}).len", rendered[0]);
            }
            if matches!(callee, Callee::Name { name, .. } if name == "some") {
                let ty = typed.expr_ty(expr).expect("some type");
                return format!("({}){{ true, {} }}", c_type(ty), rendered[0]);
            }
            if matches!(callee, Callee::Name { name, .. } if name == "is_some") {
                return format!("({}).some", rendered[0]);
            }
            if matches!(callee, Callee::Name { name, .. } if name == "get") {
                return format!("({}).value", rendered[0]);
            }
            let args = rendered.join(", ");
            match callee {
                Callee::Name { name, .. } => {
                    format!("{}({args})", func_name(program, module, name, entry_name))
                }
                Callee::Select { module, name, .. } => {
                    format!("{}({args})", func_name(program, module, name, entry_name))
                }
            }
        }
        Expr::FieldAccess { field, .. } => {
            format!("({}).{}", rendered[0], field_name(field))
        }
        Expr::StructLit { fields, .. } => {
            let ty = typed.expr_ty(expr).expect("struct type");
            let (smod, sname) = parse_named_type(ty);
            let inits = fields
                .iter()
                .zip(rendered.iter())
                .map(|((fname, _, _), value)| format!(".{} = {value}", field_name(fname)))
                .collect::<Vec<_>>()
                .join(", ");
            format!("({}){{ {inits} }}", type_ident(smod, sname))
        }
        Expr::SliceLit { elements, .. } => {
            let ty = typed.expr_ty(expr).expect("slice type");
            let sname = slice_c_name(ty);
            let storage = slice_elem_storage(slice_elem(ty));
            let elems = rendered.join(", ");
            format!(
                "({sname}){{ ({storage}[]){{ {elems} }}, {} }}",
                i32_lit(elements.len() as i64)
            )
        }
        Expr::Index { target, .. } => {
            let ty = typed.expr_ty(target).expect("index target");
            format!(
                "{}({}, {})",
                slice_idx_name(ty),
                rendered[0],
                rendered[1]
            )
        }
        _ => panic!("combine"),
    }
}

fn emit_function(
    writer: &mut Writer,
    program: &Program,
    typed: &Typed,
    module: &str,
    func: &Func,
    entry_name: Option<&str>,
) {
    writer.line(&format!(
        "{} {{",
        prototype(program, module, func, entry_name)
    ));
    writer.level += 1;
    let mut emitter = Emitter {
        writer,
        program,
        typed,
        module: module.to_string(),
        entry_name,
        temps: 0,
        func_name: func.name.clone(),
        measure_name: String::new(),
        cycles: cyclic_functions(program),
        ranges: func
            .params
            .iter()
            .map(|param| (param.name.clone(), None))
            .collect(),
        fields: HashMap::new(),
        assigned: assigned_names(func.body.as_deref().unwrap_or(&[])),
        range_cache: HashMap::new(),
    };
    if let Some(decreases) = &func.decreases {
        emitter.measure_name = "lm_measure".to_string();
        let rendered = emitter.emit_expr(decreases);
        emitter.writer.line(&format!(
            "int32_t {} = {rendered};",
            emitter.measure_name
        ));
        emitter.writer.line(&format!(
            "if ({} < INT32_C(0)) {{ lm_trap(\"decreases measure is negative\"); }}",
            emitter.measure_name
        ));
    }
    for stmt in func.body.as_deref().unwrap_or(&[]) {
        emit_stmt(&mut emitter, func, stmt);
    }
    writer.level -= 1;
    writer.line("}");
}

fn emit_stmt(emitter: &mut Emitter<'_>, func: &Func, stmt: &Stmt) {
    match stmt {
        Stmt::Let { name, init, .. } => {
            let ty = emitter.typed.let_ty(stmt).expect("let type");
            let rendered = c_type(ty);
            let var = var_name(name);
            if let Some(init) = init {
                let value = emitter.emit_expr(init);
                emitter.writer.line(&format!("{rendered} {var} = {value};"));
                record_let(emitter, name, Some(init));
            } else {
                emitter.writer.line(&format!("{rendered} {var};"));
                record_let(emitter, name, None);
            }
        }
        Stmt::Assign { name, expr, .. } => {
            let value = emitter.emit_expr(expr);
            emitter
                .writer
                .line(&format!("{} = {value};", var_name(name)));
            emitter.ranges.insert(name.clone(), None);
            emitter.range_cache.clear();
            emitter.fields.retain(|(owner, _), _| owner != name);
        }
        Stmt::Return { expr, .. } => {
            let value = emitter.emit_expr(expr);
            if emitter.module == emitter.program.entry && func.name == "main" {
                emitter.writer.line(&format!("return (int)({value});"));
            } else {
                let ret_c = c_type(&resolve_typeref(
                    emitter.program,
                    &emitter.module,
                    &func.ret,
                ));
                emitter
                    .writer
                    .line(&format!("return ({ret_c})({value});"));
            }
        }
        Stmt::If {
            cond,
            then_body,
            else_body,
            ..
        } => {
            let cond_val = emitter.emit_expr(cond);
            emitter.writer.line(&format!("if ({cond_val}) {{"));
            emitter.writer.level += 1;
            for child in then_body {
                emit_stmt(emitter, func, child);
            }
            emitter.writer.level -= 1;
            if let Some(else_body) = else_body {
                emitter.writer.line("} else {");
                emitter.writer.level += 1;
                for child in else_body {
                    emit_stmt(emitter, func, child);
                }
                emitter.writer.level -= 1;
            }
            emitter.writer.line("}");
        }
        Stmt::Forever { body, .. } => {
            emitter.writer.line("while (true) {");
            emitter.writer.level += 1;
            for child in body {
                emit_stmt(emitter, func, child);
            }
            emitter.writer.level -= 1;
            emitter.writer.line("}");
        }
        Stmt::Escape { reason, body, .. } => {
            emitter.writer.line(&format!("/* escape: {reason} */"));
            for child in body {
                emit_stmt(emitter, func, child);
            }
        }
        Stmt::While { cond, body, .. } => {
            emitter.writer.line("while (true) {");
            emitter.writer.level += 1;
            let cond_val = emitter.emit_expr(cond);
            emitter.writer.line(&format!("if (!({cond_val})) {{"));
            emitter.writer.level += 1;
            emitter.writer.line("break;");
            emitter.writer.level -= 1;
            emitter.writer.line("}");
            for child in body {
                emit_stmt(emitter, func, child);
            }
            emitter.writer.level -= 1;
            emitter.writer.line("}");
        }
        Stmt::Expr { expr, .. } => {
            if let Expr::Call { callee, .. } = expr {
                if matches!(callee, Callee::Name { name, .. } if name == "print") {
                    emit_print(emitter, expr);
                    return;
                }
            }
            let value = emitter.emit_expr(expr);
            emitter.writer.line(&format!("{value};"));
        }
    }
}

fn emit_print(emitter: &mut Emitter<'_>, call: &Expr) {
    let Expr::Call { args, .. } = call else {
        return;
    };
    let arg = &args[0];
    let rendered = emitter.emit_expr(arg);
    match emitter.typed.expr_ty(arg) {
        Some("string") => emitter
            .writer
            .line(&format!("printf(\"%s\\n\", {rendered});")),
        Some("i32") => emitter
            .writer
            .line(&format!("printf(\"%\" PRId32 \"\\n\", {rendered});")),
        Some("bool") => emitter.writer.line(&format!(
            "printf(\"%s\\n\", ({rendered}) ? \"true\" : \"false\");"
        )),
        other => panic!("print type {other:?}"),
    }
}

fn i32_lit(value: i64) -> String {
    if value == 0 || value == 1 {
        return format!("INT32_C({value})");
    }
    remember_const(value);
    const_name(value)
}

fn c_string(value: &str) -> String {
    let mut pieces = String::from("\"");
    for ch in value.chars() {
        match ch {
            '\\' => pieces.push_str("\\\\"),
            '"' => pieces.push_str("\\\""),
            '\n' => pieces.push_str("\\n"),
            '\t' => pieces.push_str("\\t"),
            _ if (32..=126).contains(&(ch as u32)) => pieces.push(ch),
            _ => pieces.push_str(&format!("\\x{:02x}\" \"", ch as u32)),
        }
    }
    pieces.push('"');
    pieces
}

fn var_name(name: &str) -> String {
    format!("v_{}", c_ident(name))
}

fn func_name(program: &Program, module: &str, name: &str, entry_name: Option<&str>) -> String {
    if module == program.entry && name == "main" {
        return c_entry_name(entry_name).to_string();
    }
    format!("lm_{}_{}", c_ident(module), c_ident(name))
}

#[cfg(test)]
mod tests {
    use super::emit_c;
    use crate::check::verify;
    use crate::load::load_program;
    use std::fs;
    use std::path::PathBuf;

    fn corpus(name: &str) -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("bench")
            .join("corpus")
            .join(name)
    }

    fn golden(name: &str) -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("tests")
            .join("golden")
            .join("emit")
            .join(name)
    }

    #[test]
    fn corpus_c_matches_python_golden() {
        for (src, gold) in [
            ("hello.lm", "hello.c"),
            ("calc.lm", "calc.c"),
            ("shapes.lm", "shapes.c"),
            ("range_sum.lm", "range_sum.c"),
            ("mix_points.lm", "mix_points.c"),
            ("arith.lm", "arith.c"),
        ] {
            let path = corpus(src);
            let loaded = load_program(path.to_str().expect("utf-8 path"));
            let program = loaded.program.expect("program");
            let (diagnostics, typed) = verify(&program);
            assert!(diagnostics.is_empty(), "{src}: {diagnostics:?}");
            let emitted = emit_c(&program, &typed, None);
            let expected = fs::read_to_string(golden(gold)).expect("golden");
            assert_eq!(emitted, expected, "{src} C differed from golden");
        }
    }
}
