//! Lower a checked program to C.

use crate::ast::{Callee, Expr, Func, Program, Stmt, TypeRef};
use crate::check::{
    cyclic_functions, is_enum_type, is_option_type, is_slice_type, is_struct_type, option_elem,
    parse_named_type, slice_elem, Typed,
};

const I32_MIN: i64 = -2147483648;

thread_local! {
    static OVERFLOW_LABEL: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

fn next_overflow_label() -> String {
    OVERFLOW_LABEL.with(|label| {
        let next = label.get() + 1;
        label.set(next);
        format!("lm_ok_{next}")
    })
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

pub fn emit_c(program: &Program, typed: &Typed, entry_name: Option<&str>) -> String {
    OVERFLOW_LABEL.with(|label| label.set(0));
    let mut writer = Writer::new();
    writer.line("#include <stdbool.h>");
    writer.line("#include <stdint.h>");
    writer.line("#include <inttypes.h>");
    writer.line("#include <stdio.h>");
    writer.line("#include <stdlib.h>");
    writer.line("");
    writer.line("static void lm_trap(const char *msg) {");
    writer.level += 1;
    writer.line("fprintf(stderr, \"panic: %s\\n\", msg);");
    writer.line("abort();");
    writer.level -= 1;
    writer.line("}");
    writer.line("");
    writer.line("static __attribute__((used, noinline)) void lm_trap_overflow(void) {");
    writer.level += 1;
    writer.line("lm_trap(\"integer overflow\");");
    writer.level -= 1;
    writer.line("}");
    writer.line("");

    let order = order(program);
    let slice_types = collect_slice_types(program, typed, &order);
    let option_types = collect_option_types(program, typed, &order);

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for enum_decl in &module.enums {
            writer.line("typedef enum {");
            writer.level += 1;
            for (idx, variant) in enum_decl.variants.iter().enumerate() {
                let comma = if idx + 1 < enum_decl.variants.len() {
                    ","
                } else {
                    ""
                };
                writer.line(&format!(
                    "{}{comma}",
                    enum_variant(name, &enum_decl.name, &variant.name)
                ));
            }
            writer.level -= 1;
            writer.line(&format!("}} {};", type_ident(name, &enum_decl.name)));
            writer.line("");
        }
    }

    let non_struct_slices: Vec<&String> = slice_types
        .iter()
        .filter(|ty| !is_struct_type(slice_elem(ty)))
        .collect();
    for st in non_struct_slices {
        emit_slice_def(&mut writer, st);
    }

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for struct_decl in &module.structs {
            writer.line("typedef struct {");
            writer.level += 1;
            for field in &struct_decl.fields {
                let ty = resolve_typeref(program, name, &field.ty);
                writer.line(&format!("{} {};", c_type(&ty), field_name(&field.name)));
            }
            writer.level -= 1;
            writer.line(&format!("}} {};", type_ident(name, &struct_decl.name)));
            writer.line("");
        }
    }

    let struct_slices: Vec<&String> = slice_types
        .iter()
        .filter(|ty| is_struct_type(slice_elem(ty)))
        .collect();
    for st in struct_slices {
        emit_slice_def(&mut writer, st);
    }

    for ot in &option_types {
        emit_option_def(&mut writer, ot);
    }

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for func in &module.funcs {
            writer.line(&format!(
                "{};",
                prototype(program, name, func, entry_name)
            ));
        }
    }
    writer.line("");

    for name in &order {
        let module = &program.pair(name).expect("module").source;
        for func in &module.funcs {
            emit_function(&mut writer, program, typed, name, func, entry_name);
            writer.line("");
        }
    }

    writer.text()
}

fn emit_slice_def(writer: &mut Writer, slice_ty: &str) {
    let elem = slice_elem(slice_ty);
    let c_elem = c_type(elem);
    let sname = slice_c_name(slice_ty);
    let iname = slice_idx_name(slice_ty);
    writer.line("typedef struct {");
    writer.level += 1;
    writer.line(&format!("{} *data;", slice_elem_storage(elem)));
    writer.line("int32_t len;");
    writer.level -= 1;
    writer.line(&format!("}} {sname};"));
    writer.line("");
    writer.line(&format!(
        "static {c_elem} {iname}({sname} s, int32_t i) {{"
    ));
    writer.level += 1;
    writer.line("if (i < 0 || i >= s.len) {");
    writer.level += 1;
    writer.line(
        "fprintf(stderr, \"panic: slice index %\" PRId32 \" out of bounds (len %\" PRId32 \")\\n\", i, s.len);",
    );
    writer.line("abort();");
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
                    let temp = self.fresh(&self.ty_of(node));
                    if let Some(check) = overflow_check(node, &rendered, &temp) {
                        for line in check {
                            self.writer.line(&line);
                        }
                    } else {
                        let combined = combine_expr(
                            self.program,
                            self.typed,
                            &self.module,
                            node,
                            &rendered,
                            self.entry_name,
                        );
                        self.writer.line(&format!("{temp} = {combined};"));
                    }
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
                overflow_inplace("+", &var_name(name), "INT32_C(1)"),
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
                overflow_inplace("+", &idx, "INT32_C(1)"),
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
        let body_val = self.emit_expr(body);
        match op.as_str() {
            "sum" => {
                for line in overflow_inplace("+", &result, &body_val) {
                    self.writer.line(&line);
                }
            }
            "prod" => {
                for line in overflow_inplace("*", &result, &body_val) {
                    self.writer.line(&line);
                }
            }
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
        for line in &step {
            self.writer.line(line);
        }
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

fn overflow_check(expr: &Expr, rendered: &[String], dest: &str) -> Option<Vec<String>> {
    match expr {
        Expr::Unary { op, .. } if op == "-" => {
            Some(overflow_lines("neg", &rendered[0], None, dest, true))
        }
        Expr::Binary { op, .. } if matches!(op.as_str(), "+" | "-" | "*") => Some(overflow_lines(
            op,
            &rendered[0],
            Some(rendered[1].as_str()),
            dest,
            true,
        )),
        _ => None,
    }
}

fn overflow_inplace(op: &str, dest: &str, right: &str) -> Vec<String> {
    overflow_lines(op, dest, Some(right), dest, false)
}

fn overflow_lines(
    op: &str,
    left: &str,
    right: Option<&str>,
    dest: &str,
    assign_left: bool,
) -> Vec<String> {
    let (builtin, insn, asm_inputs) = if op == "neg" {
        (
            format!("__builtin_sub_overflow(INT32_C(0), {left}, &{dest})"),
            "negl %[lm_dst]".to_string(),
            " :".to_string(),
        )
    } else {
        let right = right.expect("overflow right operand");
        let builtin_name = match op {
            "+" => "__builtin_add_overflow",
            "-" => "__builtin_sub_overflow",
            "*" => "__builtin_mul_overflow",
            _ => unreachable!("overflow op"),
        };
        let mnemonic = match op {
            "+" => "addl",
            "-" => "subl",
            "*" => "imull",
            _ => unreachable!("overflow op"),
        };
        (
            format!("{builtin_name}({left}, {right}, &{dest})"),
            format!("{mnemonic} %[lm_rhs], %[lm_dst]"),
            format!(" : [lm_rhs] \"g\" ({right})"),
        )
    };
    let mut lines = vec![
        "#if defined(__OPTIMIZE__) || !defined(__x86_64__)".to_string(),
        format!("if ({builtin}) {{ lm_trap(\"integer overflow\"); }}"),
        "#else".to_string(),
    ];
    if assign_left {
        lines.push(format!("{dest} = ({left});"));
    }
    let label = next_overflow_label();
    lines.push(format!(
        "__asm__ volatile goto (\"{insn}\\n\\t\" \"jno %l[{label}]\" : [lm_dst] \"+r\" ({dest}){asm_inputs} : \"cc\" : {label});"
    ));
    lines.push("lm_trap_overflow();".to_string());
    lines.push(format!("{label}:;"));
    lines.push("#endif".to_string());
    lines
}

fn combine_expr(
    program: &Program,
    typed: &Typed,
    module: &str,
    expr: &Expr,
    rendered: &[String],
    entry_name: Option<&str>,
) -> String {
    match expr {
        Expr::Unary { op, .. } => {
            format!("({op}({}))", rendered[0])
        }
        Expr::Binary { op, .. } => {
            if op == "<=>" {
                format!("(({}) == ({}))", rendered[0], rendered[1])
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
                "({sname}){{ ({storage}[]){{ {elems} }}, INT32_C({}) }}",
                elements.len()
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
            } else {
                emitter.writer.line(&format!("{rendered} {var};"));
            }
        }
        Stmt::Assign { name, expr, .. } => {
            let value = emitter.emit_expr(expr);
            emitter
                .writer
                .line(&format!("{} = {value};", var_name(name)));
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
    if value == I32_MIN {
        "(-2147483647 - 1)".to_string()
    } else {
        format!("INT32_C({value})")
    }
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
