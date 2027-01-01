//! Static checks for a parsed program.
//!
//! `verify` is the verification seam. The build calls it after parsing and
//! before any C is emitted.

use std::collections::{HashMap, HashSet};
use std::path::Path;

use crate::ast::{
    Callee, Diagnostic, EnumDecl, Expr, Func, Module, ModulePair, Program, Quantifier, Span,
    SpecDecl, SpecKind, Stmt, StructDecl, TypeRef,
};
use crate::lex::lex;
use crate::symbols::is_notation_symbol;
use crate::token::TokenKind;

const PRIMITIVES: [&str; 3] = ["i32", "bool", "string"];
pub const ERROR: &str = "error";
const I32_MIN: i64 = -2147483648;
const I32_MAX: i64 = 2147483647;

#[derive(Clone, Debug)]
pub struct Sig {
    pub params: Vec<(String, String)>,
    pub ret: String,
}

#[derive(Clone, Debug)]
pub struct StructInfo {
    pub module: String,
    pub name: String,
    pub fields: Vec<(String, String)>,
}

#[derive(Clone, Debug)]
pub struct EnumInfo {
    pub module: String,
    pub name: String,
    pub variants: Vec<String>,
}

#[derive(Clone, Debug)]
struct Frame {
    types: HashMap<String, String>,
    assigned: HashSet<String>,
}

#[derive(Clone, Debug, Default)]
pub struct Typed {
    pub expr_ty: HashMap<String, String>,
    pub fold_elem: HashMap<String, String>,
    pub enum_variant: HashMap<String, (String, String, String)>,
    pub let_ty: HashMap<String, String>,
}

impl Typed {
    pub fn expr_ty(&self, expr: &Expr) -> Option<&str> {
        self.expr_ty.get(&expr_key(expr)).map(String::as_str)
    }

    pub fn fold_elem(&self, expr: &Expr) -> Option<&str> {
        self.fold_elem.get(&expr_key(expr)).map(String::as_str)
    }

    pub fn enum_variant(&self, expr: &Expr) -> Option<&(String, String, String)> {
        self.enum_variant.get(&expr_key(expr))
    }

    pub fn let_ty(&self, stmt: &Stmt) -> Option<&str> {
        self.let_ty.get(&stmt_key(stmt)).map(String::as_str)
    }
}

pub fn expr_key(expr: &Expr) -> String {
    let span = expr.span();
    format!(
        "{}:{}:{}:{}",
        span.path,
        span.line,
        span.column,
        expr_tag(expr)
    )
}

pub fn stmt_key(stmt: &Stmt) -> String {
    let span = stmt.span();
    format!(
        "{}:{}:{}:{}",
        span.path,
        span.line,
        span.column,
        stmt_tag(stmt)
    )
}

fn expr_tag(expr: &Expr) -> &'static str {
    match expr {
        Expr::IntLit { .. } => "int",
        Expr::BoolLit { .. } => "bool",
        Expr::StringLit { .. } => "string",
        Expr::Name { .. } => "name",
        Expr::Unary { .. } => "unary",
        Expr::Binary { .. } => "binary",
        Expr::Call { .. } => "call",
        Expr::FieldAccess { .. } => "field",
        Expr::StructLit { .. } => "struct",
        Expr::SliceLit { .. } => "slice",
        Expr::Index { .. } => "index",
        Expr::NotationAtom { .. } => "natom",
        Expr::NotationPrefix { .. } => "nprefix",
        Expr::NotationInfix { .. } => "ninfix",
        Expr::Range { .. } => "range",
        Expr::Fold { .. } => "fold",
        Expr::NoneLit { .. } => "none",
    }
}

fn stmt_tag(stmt: &Stmt) -> &'static str {
    match stmt {
        Stmt::Let { .. } => "let",
        Stmt::Assign { .. } => "assign",
        Stmt::Return { .. } => "return",
        Stmt::If { .. } => "if",
        Stmt::While { .. } => "while",
        Stmt::Forever { .. } => "forever",
        Stmt::Escape { .. } => "escape",
        Stmt::Expr { .. } => "expr",
    }
}

pub fn is_slice_type(ty: &str) -> bool {
    ty.starts_with("[]")
}

pub fn slice_elem(ty: &str) -> &str {
    &ty[2..]
}

pub fn is_option_type(ty: &str) -> bool {
    ty.starts_with('?')
}

pub fn option_elem(ty: &str) -> &str {
    &ty[1..]
}

pub fn is_struct_type(ty: &str) -> bool {
    ty.starts_with("struct:")
}

pub fn is_enum_type(ty: &str) -> bool {
    ty.starts_with("enum:")
}

pub fn parse_named_type(ty: &str) -> (&str, &str) {
    let mut parts = ty.splitn(3, ':');
    let _kind = parts.next();
    let module = parts.next().unwrap_or("");
    let name = parts.next().unwrap_or("");
    (module, name)
}

pub fn format_type(ty: &str, current_module: &str) -> String {
    if is_option_type(ty) {
        return format!("?{}", format_type(option_elem(ty), current_module));
    }
    if is_slice_type(ty) {
        return format!("[]{}", format_type(slice_elem(ty), current_module));
    }
    if is_struct_type(ty) || is_enum_type(ty) {
        let (module, name) = parse_named_type(ty);
        return if module == current_module {
            name.to_string()
        } else {
            format!("{module}.{name}")
        };
    }
    ty.to_string()
}

pub fn verify(program: &Program) -> (Vec<Diagnostic>, Typed) {
    let mut checker = Checker::new(program);
    checker.check_structure();
    checker.check_bodies();
    checker.check_specs();
    (checker.diagnostics, checker.typed)
}

struct Checker<'a> {
    program: &'a Program,
    diagnostics: Vec<Diagnostic>,
    typed: Typed,
    source_sigs: HashMap<String, HashMap<String, Sig>>,
    interface_sigs: HashMap<String, HashMap<String, Sig>>,
    source_structs: HashMap<String, HashMap<String, StructInfo>>,
    interface_structs: HashMap<String, HashMap<String, StructInfo>>,
    source_enums: HashMap<String, HashMap<String, EnumInfo>>,
    interface_enums: HashMap<String, HashMap<String, EnumInfo>>,
    frames: Vec<Frame>,
    module_name: String,
    func_names: HashSet<String>,
    ret: String,
    in_spec: bool,
    in_interface_spec: bool,
    notations: HashMap<String, crate::ast::NotationDecl>,
    notation_arity: HashMap<String, usize>,
    recursive: HashSet<(String, String)>,
    current_func: String,
    in_forever: bool,
    in_escape: bool,
    allow_escape: bool,
}

impl<'a> Checker<'a> {
    fn new(program: &'a Program) -> Self {
        Self {
            program,
            diagnostics: Vec::new(),
            typed: Typed::default(),
            source_sigs: HashMap::new(),
            interface_sigs: HashMap::new(),
            source_structs: HashMap::new(),
            interface_structs: HashMap::new(),
            source_enums: HashMap::new(),
            interface_enums: HashMap::new(),
            frames: Vec::new(),
            module_name: String::new(),
            func_names: HashSet::new(),
            ret: ERROR.to_string(),
            in_spec: false,
            in_interface_spec: false,
            notations: HashMap::new(),
            notation_arity: HashMap::new(),
            recursive: HashSet::new(),
            current_func: String::new(),
            in_forever: false,
            in_escape: false,
            allow_escape: false,
        }
    }

    fn pair(&self, name: &str) -> &'a ModulePair {
        self.program.pair(name).expect("loaded module")
    }

    fn current_module(&self) -> &'a Module {
        let pair = self.pair(&self.module_name);
        if self.in_interface_spec {
            pair.interface.as_ref().unwrap_or(&pair.source)
        } else {
            &pair.source
        }
    }

    fn set_expr_ty(&mut self, expr: &Expr, ty: &str) {
        self.typed.expr_ty.insert(expr_key(expr), ty.to_string());
    }

    fn ty_of(&self, expr: &Expr) -> String {
        self.typed
            .expr_ty(expr)
            .unwrap_or(ERROR)
            .to_string()
    }

    fn check_structure(&mut self) {
        for (name, pair) in &self.program.modules {
            self.check_module_name(name, &pair.source);
            if let Some(interface) = &pair.interface {
                self.check_module_name(name, interface);
            }
            self.check_uses(&pair.source);
            let mut source_structs = HashMap::new();
            let mut source_enums = HashMap::new();
            self.register_types(name, &pair.source, &mut source_structs, &mut source_enums);
            self.source_structs.insert(name.clone(), source_structs);
            self.source_enums.insert(name.clone(), source_enums);
            let mut iface_structs = HashMap::new();
            let mut iface_enums = HashMap::new();
            if let Some(interface) = &pair.interface {
                self.register_types(name, interface, &mut iface_structs, &mut iface_enums);
            }
            self.interface_structs.insert(name.clone(), iface_structs);
            self.interface_enums.insert(name.clone(), iface_enums);
        }

        let names: Vec<String> = self
            .program
            .modules
            .iter()
            .map(|(name, _)| name.clone())
            .collect();
        for name in names {
            self.module_name = name.clone();
            self.in_interface_spec = false;
            let source_structs = self.pair(&name).source.structs.clone();
            self.resolve_struct_fields(&name, &source_structs, false);
            if self.pair(&name).interface.is_some() {
                self.in_interface_spec = true;
                let iface_structs = self
                    .pair(&name)
                    .interface
                    .as_ref()
                    .expect("interface")
                    .structs
                    .clone();
                self.resolve_struct_fields(&name, &iface_structs, true);
                self.match_interface_types(&name);
            }
            self.in_interface_spec = false;
            let func_names: Vec<String> = self
                .pair(&name)
                .source
                .funcs
                .iter()
                .map(|func| func.name.clone())
                .collect();
            let mut dest = HashMap::new();
            self.collect_funcs(&name, false, &func_names, &mut dest);
            self.source_sigs.insert(name.clone(), dest);
            let mut iface_dest = HashMap::new();
            if self.pair(&name).interface.is_some() {
                self.in_interface_spec = true;
                let iface_names: Vec<String> = self
                    .pair(&name)
                    .interface
                    .as_ref()
                    .expect("interface")
                    .funcs
                    .iter()
                    .map(|func| func.name.clone())
                    .collect();
                self.collect_funcs(&name, true, &iface_names, &mut iface_dest);
                self.match_interface(&name);
            }
            self.interface_sigs.insert(name.clone(), iface_dest);
            self.in_interface_spec = false;
            self.check_main(&name);
        }
    }

    fn check_bodies(&mut self) {
        self.in_spec = false;
        self.in_interface_spec = false;
        self.mark_recursive();
        let names: Vec<String> = self
            .program
            .modules
            .iter()
            .map(|(name, _)| name.clone())
            .collect();
        for name in names {
            self.module_name = name.clone();
            self.func_names = self
                .source_sigs
                .get(&name)
                .map(|sigs| sigs.keys().cloned().collect())
                .unwrap_or_default();
            self.allow_escape = self.pair(&name).source.allow_escape;
            self.check_forever_placement(&name);
            let func_names: Vec<String> = self
                .pair(&name)
                .source
                .funcs
                .iter()
                .map(|func| func.name.clone())
                .collect();
            for func_name in func_names {
                self.check_function(&func_name);
            }
            self.check_interface_escapes(&name);
        }
    }

    fn check_specs(&mut self) {
        self.in_spec = true;
        let names: Vec<String> = self
            .program
            .modules
            .iter()
            .map(|(name, _)| name.clone())
            .collect();
        for name in names {
            self.module_name = name.clone();
            if self.pair(&name).interface.is_some() {
                self.in_interface_spec = true;
                self.func_names = self
                    .interface_sigs
                    .get(&name)
                    .map(|sigs| sigs.keys().cloned().collect())
                    .unwrap_or_default();
                self.check_module_notations();
                let specs = self
                    .pair(&name)
                    .interface
                    .as_ref()
                    .expect("interface")
                    .specs
                    .clone();
                self.check_module_specs(&specs);
            }
            self.in_interface_spec = false;
            self.func_names = self
                .source_sigs
                .get(&name)
                .map(|sigs| sigs.keys().cloned().collect())
                .unwrap_or_default();
            self.notations.clear();
            self.notation_arity.clear();
            let specs = self.pair(&name).source.specs.clone();
            self.check_module_specs(&specs);
        }
        self.in_spec = false;
        self.in_interface_spec = false;
    }

    fn check_module_notations(&mut self) {
        self.notations.clear();
        self.notation_arity.clear();
        let sigs = self
            .interface_sigs
            .get(&self.module_name)
            .cloned()
            .unwrap_or_default();
        let notations = self.current_module().notations.clone();
        let path = self.current_module().path.clone();
        for decl in notations {
            if decl.symbol.is_empty() {
                self.report(&decl.span, "notation symbol is empty");
                continue;
            }
            if self.notations.contains_key(&decl.symbol) {
                self.report(
                    &decl.span,
                    &format!("notation {} is already defined", decl.symbol),
                );
                continue;
            }
            let tokens = match lex(&decl.symbol, &path) {
                Ok(tokens) => tokens
                    .into_iter()
                    .filter(|token| {
                        !matches!(
                            token.kind,
                            TokenKind::Newline
                                | TokenKind::Eof
                                | TokenKind::Indent
                                | TokenKind::Dedent
                        )
                    })
                    .collect::<Vec<_>>(),
                Err(_) => Vec::new(),
            };
            if tokens.len() != 1
                || tokens[0].kind != TokenKind::Symbol
                || tokens[0].lexeme != decl.symbol
            {
                self.report(
                    &decl.span,
                    &format!(
                        "notation symbol {} is not a single operator symbol",
                        decl.symbol
                    ),
                );
                continue;
            }
            if !is_notation_symbol(&decl.symbol) {
                self.report(
                    &decl.span,
                    &format!(
                        "notation symbol {} is not in the LaTeX allowlist",
                        decl.symbol
                    ),
                );
                continue;
            }
            let Some(sig) = sigs.get(&decl.target) else {
                self.report(
                    &decl.target_span,
                    &format!("unknown function {}", decl.target),
                );
                continue;
            };
            let arity = sig.params.len();
            if arity > 2 {
                self.report(
                    &decl.target_span,
                    &format!(
                        "notation {} needs a target with 0, 1, or 2 parameters, found {arity}",
                        decl.symbol
                    ),
                );
                continue;
            }
            self.notation_arity.insert(decl.symbol.clone(), arity);
            self.notations.insert(decl.symbol.clone(), decl);
        }
    }

    fn check_module_specs(&mut self, specs: &[SpecDecl]) {
        let mut seen = HashSet::new();
        for spec in specs {
            if !seen.insert(spec.name.clone()) {
                self.report(
                    &spec.span,
                    &format!("{} {} is already defined", spec.kind.as_str(), spec.name),
                );
            }
            let mut frame = Frame {
                types: HashMap::new(),
                assigned: HashSet::new(),
            };
            let mut param_seen = HashSet::new();
            for param in &spec.params {
                if !param_seen.insert(param.name.clone()) {
                    self.report(
                        &param.span,
                        &format!("parameter {} is repeated", param.name),
                    );
                    continue;
                }
                let ty = self.resolve_type(&param.ty, self.in_interface_spec);
                frame.types.insert(param.name.clone(), ty);
                frame.assigned.insert(param.name.clone());
            }
            self.frames = vec![frame];
            if spec.kind == SpecKind::Axiom
                && self.in_interface_spec
                && matches!(&spec.body, Expr::StringLit { .. })
            {
                if !spec.params.is_empty() || spec.quantifier != Quantifier::None {
                    self.report(&spec.span, "escape axiom cannot have parameters");
                }
                if let Expr::StringLit { value, span } = &spec.body {
                    if value.is_empty() {
                        self.report(span, "escape needs a reason string");
                    }
                    self.set_expr_ty(&spec.body, "string");
                }
                continue;
            }
            let body_ty = self.check_expr(&spec.body, None);
            self.expect_ty(&body_ty, "bool", spec.body.span());
        }
    }

    fn register_types(
        &mut self,
        module_name: &str,
        module: &Module,
        structs_dest: &mut HashMap<String, StructInfo>,
        enums_dest: &mut HashMap<String, EnumInfo>,
    ) {
        let mut seen = HashSet::new();
        for decl in &module.structs {
            if PRIMITIVES.contains(&decl.name.as_str()) || !seen.insert(decl.name.clone()) {
                self.report(
                    &decl.span,
                    &format!("type {} is already defined", decl.name),
                );
            } else {
                structs_dest.insert(
                    decl.name.clone(),
                    StructInfo {
                        module: module_name.to_string(),
                        name: decl.name.clone(),
                        fields: Vec::new(),
                    },
                );
            }
        }
        for decl in &module.enums {
            if PRIMITIVES.contains(&decl.name.as_str()) || !seen.insert(decl.name.clone()) {
                self.report(
                    &decl.span,
                    &format!("type {} is already defined", decl.name),
                );
            } else {
                let mut variants = Vec::new();
                let mut v_seen = HashSet::new();
                for variant in &decl.variants {
                    if !v_seen.insert(variant.name.clone()) {
                        self.report(
                            &variant.span,
                            &format!("variant {} is repeated", variant.name),
                        );
                    } else {
                        variants.push(variant.name.clone());
                    }
                }
                enums_dest.insert(
                    decl.name.clone(),
                    EnumInfo {
                        module: module_name.to_string(),
                        name: decl.name.clone(),
                        variants,
                    },
                );
            }
        }
    }

    fn resolve_struct_fields(
        &mut self,
        module_name: &str,
        decls: &[StructDecl],
        is_interface: bool,
    ) {
        for decl in decls {
            let exists = if is_interface {
                self.interface_structs
                    .get(module_name)
                    .is_some_and(|items| items.contains_key(&decl.name))
            } else {
                self.source_structs
                    .get(module_name)
                    .is_some_and(|items| items.contains_key(&decl.name))
            };
            if !exists {
                continue;
            }
            let mut fields = Vec::new();
            let mut seen = HashSet::new();
            for field in &decl.fields {
                if !seen.insert(field.name.clone()) {
                    self.report(&field.span, &format!("field {} is repeated", field.name));
                    continue;
                }
                let ty = self.resolve_type(&field.ty, is_interface);
                fields.push((field.name.clone(), ty));
            }
            if is_interface {
                if let Some(info) = self
                    .interface_structs
                    .get_mut(module_name)
                    .and_then(|items| items.get_mut(&decl.name))
                {
                    info.fields = fields;
                }
            } else if let Some(info) = self
                .source_structs
                .get_mut(module_name)
                .and_then(|items| items.get_mut(&decl.name))
            {
                info.fields = fields;
            }
        }
    }

    fn match_interface_types(&mut self, module_name: &str) {
        let iface_structs = self
            .pair(module_name)
            .interface
            .as_ref()
            .expect("interface")
            .structs
            .clone();
        for decl in iface_structs {
            let found = self
                .pair(module_name)
                .source
                .structs
                .iter()
                .find(|item| item.name == decl.name)
                .cloned();
            let Some(source_decl) = found else {
                self.report(
                    &decl.span,
                    &format!(
                        "{module_name}.lmi declares struct {} but {module_name}.lm does not define it",
                        decl.name
                    ),
                );
                continue;
            };
            if !same_struct(&source_decl, &decl) {
                self.report(
                    &source_decl.span,
                    &format!("struct {} does not match {module_name}.lmi", decl.name),
                );
            }
        }
        let iface_enums = self
            .pair(module_name)
            .interface
            .as_ref()
            .expect("interface")
            .enums
            .clone();
        for decl in iface_enums {
            let found = self
                .pair(module_name)
                .source
                .enums
                .iter()
                .find(|item| item.name == decl.name)
                .cloned();
            let Some(source_decl) = found else {
                self.report(
                    &decl.span,
                    &format!(
                        "{module_name}.lmi declares enum {} but {module_name}.lm does not define it",
                        decl.name
                    ),
                );
                continue;
            };
            if !same_enum(&source_decl, &decl) {
                self.report(
                    &source_decl.span,
                    &format!("enum {} does not match {module_name}.lmi", decl.name),
                );
            }
        }
    }

    fn check_module_name(&mut self, expected: &str, module: &Module) {
        let stem = Path::new(&module.path)
            .file_stem()
            .and_then(|stem| stem.to_str())
            .unwrap_or("");
        if module.name != stem || module.name != expected {
            self.report(
                &module.name_span,
                &format!(
                    "module name {} does not match the file name {stem}",
                    module.name
                ),
            );
        }
    }

    fn check_uses(&mut self, module: &Module) {
        let mut seen = HashSet::new();
        for (name, span) in &module.uses {
            if !seen.insert(name.clone()) {
                self.report(span, &format!("module {name} is already imported"));
            }
            if !self.program.contains(name) {
                self.report(span, &format!("unknown module {name}"));
            }
        }
    }

    fn collect_funcs(
        &mut self,
        module_name: &str,
        is_interface: bool,
        func_names: &[String],
        dest: &mut HashMap<String, Sig>,
    ) {
        let funcs = if is_interface {
            self.pair(module_name)
                .interface
                .as_ref()
                .expect("interface")
                .funcs
                .clone()
        } else {
            self.pair(module_name).source.funcs.clone()
        };
        let mut seen = HashSet::new();
        let names: HashSet<String> = func_names.iter().cloned().collect();
        for func in funcs {
            if !seen.insert(func.name.clone()) {
                self.report(
                    &func.span,
                    &format!("function {} is already defined", func.name),
                );
            }
            let sig = self.make_sig(&func, &names, is_interface);
            dest.entry(func.name.clone()).or_insert(sig);
        }
    }

    fn make_sig(&mut self, func: &Func, func_names: &HashSet<String>, is_interface: bool) -> Sig {
        let mut params = Vec::new();
        let mut seen = HashSet::new();
        for param in &func.params {
            if !seen.insert(param.name.clone()) {
                self.report(
                    &param.span,
                    &format!("parameter {} is repeated", param.name),
                );
            } else {
                if func_names.contains(&param.name) {
                    self.report(
                        &param.span,
                        &format!("{} is already a function", param.name),
                    );
                }
                params.push((
                    param.name.clone(),
                    self.resolve_type(&param.ty, is_interface),
                ));
            }
        }
        let mut ret = self.resolve_type(&func.ret, is_interface);
        if is_slice_type(&ret) {
            self.report(&func.ret.span, "cannot return a slice from a function");
            ret = ERROR.to_string();
        }
        if is_option_type(&ret) && is_slice_type(option_elem(&ret)) {
            self.report(&func.ret.span, "option of a slice is not allowed");
            ret = ERROR.to_string();
        }
        Sig { params, ret }
    }

    fn match_interface(&mut self, module_name: &str) {
        let source = self
            .source_sigs
            .get(module_name)
            .cloned()
            .unwrap_or_default();
        let funcs = self
            .pair(module_name)
            .interface
            .as_ref()
            .expect("interface")
            .funcs
            .clone();
        for func in funcs {
            if !source.contains_key(&func.name) {
                self.report(
                    &func.span,
                    &format!(
                        "{module_name}.lmi declares {} but {module_name}.lm does not define it",
                        func.name
                    ),
                );
                continue;
            }
            let source_func = self
                .pair(module_name)
                .source
                .funcs
                .iter()
                .find(|item| item.name == func.name)
                .cloned();
            if let Some(source_func) = source_func {
                if !same_written(&source_func, &func) {
                    self.report(
                        &source_func.span,
                        &format!(
                            "definition does not match {module_name}.lmi: expected {}, found {}",
                            format_func(&func),
                            format_func(&source_func)
                        ),
                    );
                }
            }
        }
    }

    fn check_main(&mut self, module_name: &str) {
        let module = &self.pair(module_name).source;
        let mains: Vec<&Func> = module
            .funcs
            .iter()
            .filter(|func| func.name == "main")
            .collect();
        if module_name != self.program.entry {
            if let Some(main) = mains.first() {
                self.report(&main.span, "only the entry module can define main");
            }
            return;
        }
        if mains.is_empty() {
            self.report(&module.span, "program needs fn main() -> i32");
            return;
        }
        let func = mains[0];
        let sig = self
            .source_sigs
            .get(module_name)
            .and_then(|sigs| sigs.get("main"));
        if sig.is_none_or(|sig| !sig.params.is_empty() || sig.ret != "i32") {
            self.report(&func.span, "main must be fn main() -> i32");
        }
    }

    fn check_function(&mut self, func_name: &str) {
        let Some(sig) = self
            .source_sigs
            .get(&self.module_name)
            .and_then(|sigs| sigs.get(func_name))
            .cloned()
        else {
            return;
        };
        let func = self
            .pair(&self.module_name)
            .source
            .funcs
            .iter()
            .find(|item| item.name == func_name)
            .expect("function")
            .clone();
        let mut frame = Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        };
        for (name, ty) in &sig.params {
            if frame.types.contains_key(name) {
                continue;
            }
            frame.types.insert(name.clone(), ty.clone());
            frame.assigned.insert(name.clone());
        }
        self.frames = vec![frame];
        self.ret = sig.ret.clone();
        self.current_func = func.name.clone();
        if self
            .recursive
            .contains(&(self.module_name.clone(), func.name.clone()))
            && func.decreases.is_none()
        {
            self.report(
                &func.span,
                &format!(
                    "recursive function {} needs a decreases measure",
                    func.name
                ),
            );
        }
        if let Some(decreases) = &func.decreases {
            let ty = self.check_expr(decreases, None);
            self.expect_ty(&ty, "i32", decreases.span());
            if let Some(bad) = unsupported_measure(decreases) {
                self.report(
                    bad.span(),
                    "decreases measure must be an integer expression",
                );
            }
        }
        let body = func.body.clone().unwrap_or_default();
        self.check_stmts(&body);
        if !block_returns(&body) {
            self.report(
                &func.span,
                &format!("function {} is missing a return", func.name),
            );
        }
    }

    fn check_stmts(&mut self, stmts: &[Stmt]) {
        let mut returned = false;
        for stmt in stmts {
            if returned {
                self.report(stmt.span(), "unreachable statement");
                return;
            }
            self.check_stmt(stmt);
            if stmt_returns(stmt) {
                returned = true;
            }
        }
    }

    fn check_stmt(&mut self, stmt: &Stmt) {
        match stmt {
            Stmt::Let { .. } => self.check_let(stmt),
            Stmt::Assign { .. } => self.check_assign(stmt),
            Stmt::Return { .. } => self.check_return(stmt),
            Stmt::If { .. } => self.check_if(stmt),
            Stmt::While { .. } => self.check_while(stmt),
            Stmt::Forever { .. } => self.check_forever(stmt),
            Stmt::Escape { .. } => self.check_escape(stmt),
            Stmt::Expr { .. } => self.check_expr_stmt(stmt),
        }
    }

    fn check_let(&mut self, stmt: &Stmt) {
        let Stmt::Let {
            name,
            ty,
            init,
            span,
        } = stmt
        else {
            return;
        };
        if self.func_names.contains(name) {
            self.report(span, &format!("{name} is already a function"));
        }
        let existing = self.lookup(name);
        if existing.is_some() {
            self.report(span, &format!("{name} is already declared"));
        }
        let declared = ty
            .as_ref()
            .map(|type_ref| self.resolve_type(type_ref, false));
        let init_ty = init
            .as_ref()
            .map(|expr| self.check_expr(expr, declared.as_deref()));
        let resolved = if declared.is_none() && init_ty.is_none() {
            self.report(span, "let needs a type or a value");
            ERROR.to_string()
        } else if declared.is_none() {
            init_ty.unwrap_or_else(|| ERROR.to_string())
        } else {
            let declared = declared.expect("declared type");
            if let (Some(init_ty), Some(init_expr)) = (init_ty.as_ref(), init.as_ref()) {
                self.expect_ty(init_ty, &declared, init_expr.span());
            }
            declared
        };
        if existing.is_none() && !self.func_names.contains(name) {
            if let Some(frame) = self.frames.last_mut() {
                frame.types.insert(name.clone(), resolved.clone());
                if init.is_some() {
                    frame.assigned.insert(name.clone());
                }
            }
        }
        self.typed.let_ty.insert(stmt_key(stmt), resolved);
    }

    fn check_assign(&mut self, stmt: &Stmt) {
        let Stmt::Assign { name, expr, span } = stmt else {
            return;
        };
        let found = self.lookup(name);
        let expected = found.as_ref().map(|(ty, _)| ty.clone());
        let ty = self.check_expr(expr, expected.as_deref());
        let Some((var_ty, frame_index)) = found else {
            self.report(span, &format!("{name} is not declared"));
            return;
        };
        self.expect_ty(&ty, &var_ty, expr.span());
        if let Some(frame) = self.frames.get_mut(frame_index) {
            frame.assigned.insert(name.clone());
        }
    }

    fn check_return(&mut self, stmt: &Stmt) {
        let Stmt::Return { expr, .. } = stmt else {
            return;
        };
        let expected = self.ret.clone();
        let ty = self.check_expr(expr, Some(&expected));
        self.expect_ty(&ty, &expected, expr.span());
    }

    fn check_if(&mut self, stmt: &Stmt) {
        let Stmt::If {
            cond,
            then_body,
            else_body,
            ..
        } = stmt
        else {
            return;
        };
        let cond_ty = self.check_expr(cond, None);
        self.expect_ty(&cond_ty, "bool", cond.span());
        let snap = self.snapshot();
        self.frames.push(Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        });
        self.check_stmts(then_body);
        let then_assigned = self.all_assigned();
        self.frames.pop();
        self.restore(&snap);
        let Some(else_body) = else_body else {
            return;
        };
        self.frames.push(Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        });
        self.check_stmts(else_body);
        let else_assigned = self.all_assigned();
        self.frames.pop();
        self.restore(&snap);
        for name in then_assigned.intersection(&else_assigned) {
            if let Some((_, index)) = self.lookup(name) {
                if let Some(frame) = self.frames.get_mut(index) {
                    frame.assigned.insert(name.clone());
                }
            }
        }
    }

    fn check_while(&mut self, stmt: &Stmt) {
        let Stmt::While { cond, body, span } = stmt else {
            return;
        };
        self.report(span, "while is not allowed; see docs/WHILE.md");
        let cond_ty = self.check_expr(cond, None);
        self.expect_ty(&cond_ty, "bool", cond.span());
        let snap = self.snapshot();
        self.frames.push(Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        });
        self.check_stmts(body);
        self.frames.pop();
        self.restore(&snap);
    }

    fn check_forever(&mut self, stmt: &Stmt) {
        let Stmt::Forever { body, span } = stmt else {
            return;
        };
        if self.in_forever {
            self.report(span, "forever cannot be nested");
        }
        if self.in_escape {
            self.report(span, "escape cannot wrap forever");
        }
        let prev = self.in_forever;
        self.in_forever = true;
        self.frames.push(Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        });
        self.check_stmts(body);
        self.frames.pop();
        self.in_forever = prev;
    }

    fn check_escape(&mut self, stmt: &Stmt) {
        let Stmt::Escape { reason, body, span } = stmt else {
            return;
        };
        if !self.allow_escape {
            self.report(
                span,
                "escape is rejected unless the module declares escapes",
            );
        }
        if reason.is_empty() {
            self.report(span, "escape needs a reason string");
        }
        if self.in_forever {
            self.report(span, "forever body must be total");
        }
        let prev = self.in_escape;
        self.in_escape = true;
        self.frames.push(Frame {
            types: HashMap::new(),
            assigned: HashSet::new(),
        });
        self.check_stmts(body);
        self.frames.pop();
        self.in_escape = prev;
    }

    fn check_expr_stmt(&mut self, stmt: &Stmt) {
        let Stmt::Expr { expr, span } = stmt else {
            return;
        };
        let Expr::Call { args, .. } = expr else {
            self.report(span, "expected a function call");
            return;
        };
        let expecteds = self.call_arg_expected(expr);
        let mut types = HashMap::new();
        for (index, arg) in args.iter().enumerate() {
            let expected = expecteds.get(index).and_then(|item| item.as_deref());
            types.insert(expr_key(arg), self.check_expr(arg, expected));
        }
        self.check_call(expr, false, Some(&types));
    }

    fn check_expr(&mut self, expr: &Expr, expected: Option<&str>) -> String {
        if matches!(expr, Expr::Fold { .. }) {
            return self.check_fold(expr);
        }
        match expr {
            Expr::Unary { expr: inner, .. } => {
                self.check_expr(inner, None);
            }
            Expr::Binary { left, right, .. } => {
                self.check_expr(left, None);
                self.check_expr(right, None);
            }
            Expr::Call { callee, args, .. } => {
                let skip_print = self.in_spec
                    && matches!(callee, Callee::Name { name, .. } if name == "print");
                if !skip_print {
                    let expecteds = self.call_arg_expected(expr);
                    for (index, arg) in args.iter().enumerate() {
                        let child_expected =
                            expecteds.get(index).and_then(|item| item.as_deref());
                        self.check_expr(arg, child_expected);
                    }
                }
            }
            Expr::FieldAccess { target, .. } => {
                if !self.enum_variant_access(expr) {
                    self.check_expr(target, None);
                }
            }
            Expr::StructLit {
                module,
                name,
                fields,
                ..
            } => {
                let info = self.struct_info_quiet(module.as_deref(), name);
                let field_tys: HashMap<String, String> = info
                    .map(|info| info.fields.into_iter().collect())
                    .unwrap_or_default();
                for (fname, value, _) in fields {
                    self.check_expr(value, field_tys.get(fname).map(String::as_str));
                }
            }
            Expr::SliceLit { elements, .. } => {
                let elem = expected.filter(|ty| is_slice_type(ty)).map(slice_elem);
                for item in elements {
                    self.check_expr(item, elem);
                }
            }
            Expr::Index { target, index, .. } => {
                self.check_expr(target, None);
                self.check_expr(index, None);
            }
            Expr::NotationPrefix { expr: inner, .. } => {
                let expecteds = self.notation_arg_expected(expr, 1);
                self.check_expr(inner, expecteds.first().and_then(|item| item.as_deref()));
            }
            Expr::NotationInfix { left, right, .. } => {
                let expecteds = self.notation_arg_expected(expr, 2);
                self.check_expr(left, expecteds.first().and_then(|item| item.as_deref()));
                self.check_expr(
                    right,
                    expecteds.get(1).and_then(|item| item.as_deref()),
                );
            }
            Expr::Range { start, end, .. } => {
                self.check_expr(start, Some("i32"));
                self.check_expr(end, Some("i32"));
            }
            Expr::IntLit { .. }
            | Expr::BoolLit { .. }
            | Expr::StringLit { .. }
            | Expr::Name { .. }
            | Expr::NotationAtom { .. }
            | Expr::NoneLit { .. }
            | Expr::Fold { .. } => {}
        }
        self.check_node(expr, expected)
    }

    fn check_node(&mut self, expr: &Expr, expected: Option<&str>) -> String {
        match expr {
            Expr::IntLit { .. } => self.check_int(expr),
            Expr::BoolLit { .. } => {
                self.set_expr_ty(expr, "bool");
                "bool".to_string()
            }
            Expr::StringLit { .. } => {
                self.set_expr_ty(expr, "string");
                "string".to_string()
            }
            Expr::Name { .. } => self.check_name(expr),
            Expr::Unary { .. } => self.check_unary(expr),
            Expr::Binary { .. } => self.check_binary(expr),
            Expr::Call { .. } => {
                let types = self.child_types(expr);
                self.check_call(expr, true, Some(&types))
            }
            Expr::FieldAccess { .. } => self.check_field_access(expr),
            Expr::StructLit { .. } => self.check_struct_lit(expr),
            Expr::SliceLit { .. } => self.check_slice_lit(expr, expected),
            Expr::Index { .. } => self.check_index(expr),
            Expr::NotationAtom { .. } => self.check_notation(expr, &[], 0),
            Expr::NotationPrefix { expr: inner, .. } => {
                self.check_notation(expr, &[inner.as_ref()], 1)
            }
            Expr::NotationInfix { left, right, .. } => {
                self.check_notation(expr, &[left.as_ref(), right.as_ref()], 2)
            }
            Expr::Range { start, end, .. } => {
                let ok = self.ty_of(start) == "i32" && self.ty_of(end) == "i32";
                let ty = if ok { "range" } else { ERROR };
                self.set_expr_ty(expr, ty);
                ty.to_string()
            }
            Expr::Fold { .. } => self.check_fold(expr),
            Expr::NoneLit { span } => {
                if expected.is_none_or(|ty| !is_option_type(ty)) {
                    self.report(span, "none needs an option type");
                    self.set_expr_ty(expr, ERROR);
                    return ERROR.to_string();
                }
                let ty = expected.expect("option type");
                self.set_expr_ty(expr, ty);
                ty.to_string()
            }
        }
    }

    fn child_types(&self, expr: &Expr) -> HashMap<String, String> {
        let mut types = HashMap::new();
        match expr {
            Expr::Unary { expr: inner, .. } => {
                types.insert(expr_key(inner), self.ty_of(inner));
            }
            Expr::Binary { left, right, .. } => {
                types.insert(expr_key(left), self.ty_of(left));
                types.insert(expr_key(right), self.ty_of(right));
            }
            Expr::Call { args, .. } => {
                for arg in args {
                    types.insert(expr_key(arg), self.ty_of(arg));
                }
            }
            Expr::FieldAccess { target, .. } => {
                types.insert(expr_key(target), self.ty_of(target));
            }
            Expr::StructLit { fields, .. } => {
                for (_, value, _) in fields {
                    types.insert(expr_key(value), self.ty_of(value));
                }
            }
            Expr::SliceLit { elements, .. } => {
                for item in elements {
                    types.insert(expr_key(item), self.ty_of(item));
                }
            }
            Expr::Index { target, index, .. } => {
                types.insert(expr_key(target), self.ty_of(target));
                types.insert(expr_key(index), self.ty_of(index));
            }
            Expr::NotationPrefix { expr: inner, .. } => {
                types.insert(expr_key(inner), self.ty_of(inner));
            }
            Expr::NotationInfix { left, right, .. } => {
                types.insert(expr_key(left), self.ty_of(left));
                types.insert(expr_key(right), self.ty_of(right));
            }
            _ => {}
        }
        types
    }

    fn check_int(&mut self, expr: &Expr) -> String {
        let Expr::IntLit { value, span } = expr else {
            return ERROR.to_string();
        };
        let parsed = value.parse::<i64>().unwrap_or(i64::MAX);
        if !(0..=2147483648).contains(&parsed) {
            self.report(span, "integer does not fit in i32");
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        self.set_expr_ty(expr, "i32");
        "i32".to_string()
    }

    fn check_name(&mut self, expr: &Expr) -> String {
        let Expr::Name { name, span } = expr else {
            return ERROR.to_string();
        };
        let Some((var_ty, frame_index)) = self.lookup(name) else {
            if self.func_names.contains(name) {
                self.report(span, &format!("{name} is a function, not a value"));
            } else {
                self.report(span, &format!("unknown name {name}"));
            }
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        let assigned = self
            .frames
            .get(frame_index)
            .is_some_and(|frame| frame.assigned.contains(name));
        if !assigned {
            self.report(span, &format!("{name} is used before it is initialised"));
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        self.set_expr_ty(expr, &var_ty);
        var_ty
    }

    fn check_unary(&mut self, expr: &Expr) -> String {
        let Expr::Unary {
            op,
            expr: inner,
            span,
        } = expr
        else {
            return ERROR.to_string();
        };
        if op == "-" {
            if let Expr::IntLit { value, .. } = inner.as_ref() {
                let parsed = value.parse::<i64>().unwrap_or(0);
                let negated = -parsed;
                if !(I32_MIN..=I32_MAX).contains(&negated) {
                    self.report(span, "integer does not fit in i32");
                    self.set_expr_ty(inner, ERROR);
                    self.set_expr_ty(expr, ERROR);
                    return ERROR.to_string();
                }
                self.set_expr_ty(inner, "i32");
                self.set_expr_ty(expr, "i32");
                return "i32".to_string();
            }
            let ty = self.expect_ty(&self.ty_of(inner), "i32", inner.span());
            self.set_expr_ty(expr, &ty);
            return ty;
        }
        if op == "!" {
            let ty = self.expect_ty(&self.ty_of(inner), "bool", inner.span());
            let result = if ty == "bool" { "bool" } else { ERROR };
            self.set_expr_ty(expr, result);
            return result.to_string();
        }
        ERROR.to_string()
    }

    fn check_binary(&mut self, expr: &Expr) -> String {
        let Expr::Binary {
            op, left, right, ..
        } = expr
        else {
            return ERROR.to_string();
        };
        let left_ty = self.ty_of(left);
        let right_ty = self.ty_of(right);
        if matches!(op.as_str(), "+" | "-" | "*" | "/" | "%") {
            return self.check_arith(expr, &left_ty, &right_ty);
        }
        if matches!(op.as_str(), "<" | ">" | "<=" | ">=") {
            let ok = self.expect_ty(&left_ty, "i32", left.span()) == "i32"
                && self.expect_ty(&right_ty, "i32", right.span()) == "i32";
            let result = if ok { "bool" } else { ERROR };
            self.set_expr_ty(expr, result);
            return result.to_string();
        }
        if matches!(op.as_str(), "==" | "!=") {
            return self.check_eq(expr, &left_ty, &right_ty);
        }
        if matches!(op.as_str(), "&&" | "||" | "=>" | "<=>") {
            let ok = self.expect_ty(&left_ty, "bool", left.span()) == "bool"
                && self.expect_ty(&right_ty, "bool", right.span()) == "bool";
            let result = if ok { "bool" } else { ERROR };
            self.set_expr_ty(expr, result);
            return result.to_string();
        }
        ERROR.to_string()
    }

    fn check_arith(&mut self, expr: &Expr, left: &str, right: &str) -> String {
        let Expr::Binary {
            op,
            left: left_expr,
            right: right_expr,
            ..
        } = expr
        else {
            return ERROR.to_string();
        };
        let ok = self.expect_ty(left, "i32", left_expr.span()) == "i32"
            && self.expect_ty(right, "i32", right_expr.span()) == "i32";
        if ok && matches!(op.as_str(), "/" | "%") && const_int(right_expr) == Some(0) {
            let message = if op == "/" {
                "division by zero"
            } else {
                "modulo by zero"
            };
            self.report(right_expr.span(), message);
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let result = if ok { "i32" } else { ERROR };
        self.set_expr_ty(expr, result);
        result.to_string()
    }

    fn check_eq(&mut self, expr: &Expr, left: &str, right: &str) -> String {
        let span = expr.span();
        if left == ERROR || right == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if left != right {
            self.report(
                span,
                &format!(
                    "expected {}, found {}",
                    format_type(left, &self.module_name),
                    format_type(right, &self.module_name)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if left != "i32"
            && left != "bool"
            && !is_enum_type(left)
            && !is_option_type(left)
        {
            if left == "string" {
                self.report(span, "cannot compare strings");
            } else {
                self.report(
                    span,
                    &format!("cannot compare {}", format_type(left, &self.module_name)),
                );
            }
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        self.set_expr_ty(expr, "bool");
        "bool".to_string()
    }

    fn check_field_access(&mut self, expr: &Expr) -> String {
        let Expr::FieldAccess { target, field, span } = expr else {
            return ERROR.to_string();
        };
        if let Expr::Name { name, .. } = target.as_ref() {
            if self.lookup(name).is_none() {
                let enum_map = if self.in_interface_spec {
                    self.interface_enums.get(&self.module_name)
                } else {
                    self.source_enums.get(&self.module_name)
                };
                if let Some(info) = enum_map.and_then(|items| items.get(name)).cloned() {
                    if !info.variants.iter().any(|variant| variant == field) {
                        self.report(
                            span,
                            &format!("enum {} has no variant {field}", info.name),
                        );
                        self.set_expr_ty(expr, ERROR);
                        return ERROR.to_string();
                    }
                    self.typed.enum_variant.insert(
                        expr_key(expr),
                        (info.module.clone(), info.name.clone(), field.clone()),
                    );
                    let ty = format!("enum:{}:{}", info.module, info.name);
                    self.set_expr_ty(expr, &ty);
                    return ty;
                }
            }
        }
        if let Expr::FieldAccess {
            target: inner_target,
            field: enum_name,
            span: inner_span,
        } = target.as_ref()
        {
            if let Expr::Name { name: mod_name, .. } = inner_target.as_ref() {
                if self.lookup(mod_name).is_none() {
                    let imported: HashSet<String> = self
                        .current_module()
                        .uses
                        .iter()
                        .map(|(name, _)| name.clone())
                        .collect();
                    if imported.contains(mod_name) {
                        let info = self
                            .interface_enums
                            .get(mod_name)
                            .and_then(|items| items.get(enum_name))
                            .cloned();
                        let Some(info) = info else {
                            self.report(
                                inner_span,
                                &format!("{mod_name}.lmi does not declare enum {enum_name}"),
                            );
                            self.set_expr_ty(expr, ERROR);
                            return ERROR.to_string();
                        };
                        if !info.variants.iter().any(|variant| variant == field) {
                            self.report(
                                span,
                                &format!(
                                    "enum {mod_name}.{} has no variant {field}",
                                    info.name
                                ),
                            );
                            self.set_expr_ty(expr, ERROR);
                            return ERROR.to_string();
                        }
                        self.typed.enum_variant.insert(
                            expr_key(expr),
                            (info.module.clone(), info.name.clone(), field.clone()),
                        );
                        let ty = format!("enum:{}:{}", info.module, info.name);
                        self.set_expr_ty(expr, &ty);
                        return ty;
                    }
                }
            }
        }
        let target_ty = self.ty_of(target);
        if target_ty == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if !is_struct_type(&target_ty) {
            self.report(
                span,
                &format!(
                    "cannot access field {field} on {}",
                    format_type(&target_ty, &self.module_name)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let (module, struct_name) = parse_named_type(&target_ty);
        let info = self
            .source_structs
            .get(module)
            .and_then(|items| items.get(struct_name))
            .cloned()
            .or_else(|| {
                self.interface_structs
                    .get(module)
                    .and_then(|items| items.get(struct_name))
                    .cloned()
            });
        let Some(info) = info else {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        for (fname, fty) in &info.fields {
            if fname == field {
                self.set_expr_ty(expr, fty);
                return fty.clone();
            }
        }
        self.report(
            span,
            &format!("struct {struct_name} has no field {field}"),
        );
        self.set_expr_ty(expr, ERROR);
        ERROR.to_string()
    }

    fn check_struct_lit(&mut self, expr: &Expr) -> String {
        let Expr::StructLit {
            module,
            name,
            fields,
            span,
        } = expr
        else {
            return ERROR.to_string();
        };
        let Some(info) = self.lookup_struct(module.as_deref(), name, span) else {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        let expected_fields: HashMap<String, String> = info.fields.iter().cloned().collect();
        let mut seen = HashSet::new();
        let mut ok = true;
        for (fname, val, fspan) in fields {
            if !seen.insert(fname.clone()) {
                self.report(fspan, &format!("field {fname} is repeated"));
                ok = false;
                continue;
            }
            let Some(wanted) = expected_fields.get(fname) else {
                self.report(
                    fspan,
                    &format!("struct {} has no field {fname}", info.name),
                );
                ok = false;
                continue;
            };
            if self.expect_ty(&self.ty_of(val), wanted, val.span()) == ERROR {
                ok = false;
            }
        }
        for (fname, _) in &info.fields {
            if !seen.contains(fname) {
                self.report(
                    span,
                    &format!("struct {} is missing field {fname}", info.name),
                );
                ok = false;
            }
        }
        let ty = if ok {
            format!("struct:{}:{}", info.module, info.name)
        } else {
            ERROR.to_string()
        };
        self.set_expr_ty(expr, &ty);
        ty
    }

    fn check_slice_lit(&mut self, expr: &Expr, expected: Option<&str>) -> String {
        let Expr::SliceLit { elements, span } = expr else {
            return ERROR.to_string();
        };
        let expected_elem = expected
            .filter(|ty| is_slice_type(ty))
            .map(|ty| slice_elem(ty).to_string());
        if elements.is_empty() {
            if let Some(wanted) = expected.filter(|ty| is_slice_type(ty)) {
                self.set_expr_ty(expr, wanted);
                return wanted.to_string();
            }
            self.report(span, "empty slice needs a type");
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let first_ty = self.ty_of(&elements[0]);
        let elem_ty = expected_elem.unwrap_or(first_ty.clone());
        let mut ok = self.expect_ty(&first_ty, &elem_ty, elements[0].span()) != ERROR;
        for elem in elements.iter().skip(1) {
            if self.expect_ty(&self.ty_of(elem), &elem_ty, elem.span()) == ERROR {
                ok = false;
            }
        }
        if !ok || elem_ty == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let ty = format!("[]{elem_ty}");
        self.set_expr_ty(expr, &ty);
        ty
    }

    fn check_index(&mut self, expr: &Expr) -> String {
        let Expr::Index { target, index, .. } = expr else {
            return ERROR.to_string();
        };
        let target_ty = self.ty_of(target);
        let idx_ok = self.expect_ty(&self.ty_of(index), "i32", index.span()) == "i32";
        if target_ty == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if !is_slice_type(&target_ty) {
            self.report(
                target.span(),
                &format!(
                    "cannot index {}",
                    format_type(&target_ty, &self.module_name)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if !idx_ok {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let ty = slice_elem(&target_ty).to_string();
        self.set_expr_ty(expr, &ty);
        ty
    }

    fn check_call(
        &mut self,
        expr: &Expr,
        need_value: bool,
        types: Option<&HashMap<String, String>>,
    ) -> String {
        let Expr::Call { callee, span, .. } = expr else {
            return ERROR.to_string();
        };
        if let Callee::Name { name, .. } = callee {
            if name == "print" {
                if self.in_spec {
                    self.report(span, "print cannot be used in a specification");
                    self.set_expr_ty(expr, ERROR);
                    return ERROR.to_string();
                }
                return self.check_print(expr, need_value, types);
            }
            if name == "len" {
                return self.check_len(expr, types);
            }
            if matches!(name.as_str(), "some" | "is_some" | "get") {
                return self.check_option_builtin(expr, name, types);
            }
            let sigs = if self.in_interface_spec {
                self.interface_sigs.get(&self.module_name)
            } else {
                self.source_sigs.get(&self.module_name)
            };
            let Some(sig) = sigs.and_then(|items| items.get(name)).cloned() else {
                if let Callee::Name { span: callee_span, .. } = callee {
                    self.report(callee_span, &format!("unknown function {name}"));
                }
                self.set_expr_ty(expr, ERROR);
                return ERROR.to_string();
            };
            return self.check_resolved(expr, &sig, name, types);
        }
        if let Callee::Select {
            module,
            name,
            span: select_span,
        } = callee
        {
            return self.check_select(expr, module, name, select_span, types);
        }
        ERROR.to_string()
    }

    fn check_len(&mut self, expr: &Expr, types: Option<&HashMap<String, String>>) -> String {
        let Expr::Call { args, span, .. } = expr else {
            return ERROR.to_string();
        };
        if args.len() != 1 {
            self.report(
                span,
                &format!("len expects {}, found {}", arguments(1), arguments(args.len())),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let ty = arg_ty(types, &args[0]);
        if ty == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if !is_slice_type(&ty) {
            self.report(
                args[0].span(),
                &format!(
                    "len expects a slice, found {}",
                    format_type(&ty, &self.module_name)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        self.set_expr_ty(expr, "i32");
        "i32".to_string()
    }

    fn check_print(
        &mut self,
        expr: &Expr,
        need_value: bool,
        types: Option<&HashMap<String, String>>,
    ) -> String {
        let Expr::Call { args, span, .. } = expr else {
            return ERROR.to_string();
        };
        if args.len() != 1 {
            self.report(
                span,
                &format!(
                    "print expects {}, found {}",
                    arguments(1),
                    arguments(args.len())
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let ty = arg_ty(types, &args[0]);
        if need_value {
            self.report(span, "print does not return a value");
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if ty == ERROR {
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        if !PRIMITIVES.contains(&ty.as_str()) {
            self.report(
                args[0].span(),
                &format!(
                    "print cannot take {}",
                    format_type(&ty, &self.module_name)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        self.set_expr_ty(expr, "unit");
        "unit".to_string()
    }

    fn check_select(
        &mut self,
        expr: &Expr,
        module: &str,
        name: &str,
        select_span: &Span,
        types: Option<&HashMap<String, String>>,
    ) -> String {
        let imported: HashSet<String> = self
            .current_module()
            .uses
            .iter()
            .map(|(item, _)| item.clone())
            .collect();
        if !imported.contains(module) {
            self.report(select_span, &format!("unknown module {module}"));
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let Some(sig) = self
            .interface_sigs
            .get(module)
            .and_then(|items| items.get(name))
            .cloned()
        else {
            self.report(
                select_span,
                &format!("{module}.lmi does not declare {name}"),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        self.check_resolved(expr, &sig, &format!("{module}.{name}"), types)
    }

    fn check_resolved(
        &mut self,
        expr: &Expr,
        sig: &Sig,
        label: &str,
        types: Option<&HashMap<String, String>>,
    ) -> String {
        let Expr::Call { args, span, .. } = expr else {
            return ERROR.to_string();
        };
        if args.len() != sig.params.len() {
            self.report(
                span,
                &format!(
                    "{label} expects {}, found {}",
                    arguments(sig.params.len()),
                    arguments(args.len())
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let mut ok = true;
        for (arg, (_, ty)) in args.iter().zip(sig.params.iter()) {
            if self.expect_ty(&arg_ty(types, arg), ty, arg.span()) == ERROR {
                ok = false;
            }
        }
        let ty = if ok && sig.ret != ERROR {
            sig.ret.clone()
        } else {
            ERROR.to_string()
        };
        self.set_expr_ty(expr, &ty);
        ty
    }

    fn check_notation(&mut self, expr: &Expr, args: &[&Expr], form_arity: usize) -> String {
        let (symbol, span) = match expr {
            Expr::NotationAtom { symbol, span }
            | Expr::NotationPrefix { symbol, span, .. }
            | Expr::NotationInfix { symbol, span, .. } => (symbol, span),
            _ => return ERROR.to_string(),
        };
        if !self.in_spec {
            self.report(span, "notation is only allowed in a specification");
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let Some(decl) = self.notations.get(symbol).cloned() else {
            self.report(span, &format!("unknown notation {symbol}"));
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        let wanted = *self.notation_arity.get(symbol).unwrap_or(&0);
        if form_arity != wanted {
            self.report(
                span,
                &format!(
                    "notation {symbol} expects {}, found {}",
                    parameters(wanted),
                    form_name(form_arity)
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let Some(sig) = self
            .interface_sigs
            .get(&self.module_name)
            .and_then(|items| items.get(&decl.target))
            .cloned()
        else {
            self.report(span, &format!("unknown function {}", decl.target));
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        };
        let mut types = HashMap::new();
        for arg in args {
            types.insert(expr_key(arg), self.ty_of(arg));
        }
        if args.len() != sig.params.len() {
            self.report(
                span,
                &format!(
                    "{} expects {}, found {}",
                    decl.target,
                    arguments(sig.params.len()),
                    arguments(args.len())
                ),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let mut ok = true;
        for (arg, (_, ty)) in args.iter().zip(sig.params.iter()) {
            if self.expect_ty(&arg_ty(Some(&types), arg), ty, arg.span()) == ERROR {
                ok = false;
            }
        }
        let ty = if ok && sig.ret != ERROR {
            sig.ret.clone()
        } else {
            ERROR.to_string()
        };
        self.set_expr_ty(expr, &ty);
        ty
    }

    fn call_arg_expected(&self, expr: &Expr) -> Vec<Option<String>> {
        let Expr::Call { callee, args, .. } = expr else {
            return Vec::new();
        };
        if let Callee::Name { name, .. } = callee {
            if matches!(name.as_str(), "print" | "len" | "some" | "is_some" | "get") {
                return vec![None; args.len()];
            }
            let sigs = if self.in_interface_spec {
                self.interface_sigs.get(&self.module_name)
            } else {
                self.source_sigs.get(&self.module_name)
            };
            if let Some(sig) = sigs.and_then(|items| items.get(name)) {
                if args.len() == sig.params.len() {
                    return sig.params.iter().map(|(_, ty)| Some(ty.clone())).collect();
                }
            }
            return vec![None; args.len()];
        }
        if let Callee::Select { module, name, .. } = callee {
            let imported: HashSet<String> = self
                .current_module()
                .uses
                .iter()
                .map(|(item, _)| item.clone())
                .collect();
            if imported.contains(module) {
                if let Some(sig) = self
                    .interface_sigs
                    .get(module)
                    .and_then(|items| items.get(name))
                {
                    if args.len() == sig.params.len() {
                        return sig.params.iter().map(|(_, ty)| Some(ty.clone())).collect();
                    }
                }
            }
        }
        vec![None; args.len()]
    }

    fn notation_arg_expected(&self, expr: &Expr, form_arity: usize) -> Vec<Option<String>> {
        if !self.in_spec {
            return vec![None; form_arity];
        }
        let symbol = match expr {
            Expr::NotationPrefix { symbol, .. } | Expr::NotationInfix { symbol, .. } => symbol,
            _ => return vec![None; form_arity],
        };
        let Some(decl) = self.notations.get(symbol) else {
            return vec![None; form_arity];
        };
        if self.notation_arity.get(symbol).copied() != Some(form_arity) {
            return vec![None; form_arity];
        }
        let Some(sig) = self
            .interface_sigs
            .get(&self.module_name)
            .and_then(|items| items.get(&decl.target))
        else {
            return vec![None; form_arity];
        };
        if sig.params.len() != form_arity {
            return vec![None; form_arity];
        }
        sig.params.iter().map(|(_, ty)| Some(ty.clone())).collect()
    }

    fn enum_variant_access(&self, expr: &Expr) -> bool {
        let Expr::FieldAccess { target, .. } = expr else {
            return false;
        };
        if let Expr::Name { name, .. } = target.as_ref() {
            if self.lookup(name).is_none() {
                let enum_map = if self.in_interface_spec {
                    self.interface_enums.get(&self.module_name)
                } else {
                    self.source_enums.get(&self.module_name)
                };
                return enum_map.is_some_and(|items| items.contains_key(name));
            }
        }
        if let Expr::FieldAccess {
            target: inner,
            ..
        } = target.as_ref()
        {
            if let Expr::Name { name, .. } = inner.as_ref() {
                if self.lookup(name).is_none() {
                    let imported: HashSet<String> = self
                        .current_module()
                        .uses
                        .iter()
                        .map(|(item, _)| item.clone())
                        .collect();
                    return imported.contains(name);
                }
            }
        }
        false
    }

    fn struct_info_quiet(&self, module: Option<&str>, name: &str) -> Option<StructInfo> {
        if module.is_none() {
            let struct_map = if self.in_interface_spec {
                self.interface_structs.get(&self.module_name)
            } else {
                self.source_structs.get(&self.module_name)
            };
            return struct_map.and_then(|items| items.get(name)).cloned();
        }
        let module = module.expect("module");
        let imported: HashSet<String> = self
            .current_module()
            .uses
            .iter()
            .map(|(item, _)| item.clone())
            .collect();
        if !imported.contains(module) {
            return None;
        }
        self.interface_structs
            .get(module)
            .and_then(|items| items.get(name))
            .cloned()
    }

    fn lookup_struct(&mut self, module: Option<&str>, name: &str, span: &Span) -> Option<StructInfo> {
        if module.is_none() {
            let struct_map = if self.in_interface_spec {
                self.interface_structs.get(&self.module_name)
            } else {
                self.source_structs.get(&self.module_name)
            };
            let info = struct_map.and_then(|items| items.get(name)).cloned();
            if info.is_none() {
                self.report(span, &format!("unknown struct {name}"));
            }
            return info;
        }
        let module = module.expect("module");
        let imported: HashSet<String> = self
            .current_module()
            .uses
            .iter()
            .map(|(item, _)| item.clone())
            .collect();
        if !imported.contains(module) {
            self.report(span, &format!("unknown module {module}"));
            return None;
        }
        let info = self
            .interface_structs
            .get(module)
            .and_then(|items| items.get(name))
            .cloned();
        if info.is_none() {
            self.report(
                span,
                &format!("{module}.lmi does not declare struct {name}"),
            );
        }
        info
    }

    fn resolve_type(&mut self, type_ref: &TypeRef, is_interface: bool) -> String {
        let base: String;
        if let Some(module) = &type_ref.module {
            let imported: HashSet<String> = self
                .current_module()
                .uses
                .iter()
                .map(|(item, _)| item.clone())
                .collect();
            if !imported.contains(module) {
                self.report(&type_ref.span, &format!("unknown module {module}"));
                return ERROR.to_string();
            }
            if self
                .interface_structs
                .get(module)
                .is_some_and(|items| items.contains_key(&type_ref.name))
            {
                base = format!("struct:{module}:{}", type_ref.name);
            } else if self
                .interface_enums
                .get(module)
                .is_some_and(|items| items.contains_key(&type_ref.name))
            {
                base = format!("enum:{module}:{}", type_ref.name);
            } else {
                self.report(
                    &type_ref.span,
                    &format!("{module}.lmi does not declare type {}", type_ref.name),
                );
                return ERROR.to_string();
            }
        } else if PRIMITIVES.contains(&type_ref.name.as_str()) {
            base = type_ref.name.clone();
        } else if type_ref.name == "Nat" && type_ref.module.is_none() {
            if !self.in_spec {
                self.report(&type_ref.span, "Nat is only a specification type");
                return ERROR.to_string();
            }
            base = "i32".to_string();
        } else {
            let structs = if is_interface {
                self.interface_structs.get(&self.module_name)
            } else {
                self.source_structs.get(&self.module_name)
            };
            let enums = if is_interface {
                self.interface_enums.get(&self.module_name)
            } else {
                self.source_enums.get(&self.module_name)
            };
            if structs.is_some_and(|items| items.contains_key(&type_ref.name)) {
                base = format!("struct:{}:{}", self.module_name, type_ref.name);
            } else if enums.is_some_and(|items| items.contains_key(&type_ref.name)) {
                base = format!("enum:{}:{}", self.module_name, type_ref.name);
            } else {
                self.report(
                    &type_ref.span,
                    &format!("unknown type {}", type_ref.display()),
                );
                return ERROR.to_string();
            }
        }
        if type_ref.is_option {
            if type_ref.is_slice {
                self.report(&type_ref.span, "option of a slice is not allowed");
                return ERROR.to_string();
            }
            return format!("?{base}");
        }
        if type_ref.is_slice {
            format!("[]{base}")
        } else {
            base
        }
    }

    fn expect_ty(&mut self, found: &str, wanted: &str, span: &Span) -> String {
        if found == ERROR || wanted == ERROR {
            return ERROR.to_string();
        }
        if found != wanted {
            self.report(
                span,
                &format!(
                    "expected {}, found {}",
                    format_type(wanted, &self.module_name),
                    format_type(found, &self.module_name)
                ),
            );
            return ERROR.to_string();
        }
        wanted.to_string()
    }

    fn lookup(&self, name: &str) -> Option<(String, usize)> {
        for (index, frame) in self.frames.iter().enumerate().rev() {
            if let Some(ty) = frame.types.get(name) {
                return Some((ty.clone(), index));
            }
        }
        None
    }

    fn snapshot(&self) -> Vec<HashSet<String>> {
        self.frames
            .iter()
            .map(|frame| frame.assigned.clone())
            .collect()
    }

    fn restore(&mut self, snap: &[HashSet<String>]) {
        for (frame, assigned) in self.frames.iter_mut().zip(snap.iter()) {
            frame.assigned = assigned.clone();
        }
    }

    fn all_assigned(&self) -> HashSet<String> {
        let mut names = HashSet::new();
        for frame in &self.frames {
            names.extend(frame.assigned.iter().cloned());
        }
        names
    }

    fn check_fold(&mut self, expr: &Expr) -> String {
        let Expr::Fold {
            op,
            name,
            domain,
            body,
            span,
            ..
        } = expr
        else {
            return ERROR.to_string();
        };
        if self.in_escape && op == "first" {
            self.report(span, "escape cannot wrap first");
        }
        let domain_ty = self.check_expr(domain, None);
        let mut elem = ERROR.to_string();
        if matches!(domain.as_ref(), Expr::Range { .. }) {
            elem = if domain_ty == "range" {
                "i32".to_string()
            } else {
                ERROR.to_string()
            };
        } else if is_slice_type(&domain_ty) {
            elem = slice_elem(&domain_ty).to_string();
        } else if domain_ty != ERROR {
            self.report(domain.span(), "fold domain must be a range or a slice");
        }
        self.typed
            .fold_elem
            .insert(expr_key(expr), elem.clone());
        self.frames.push(Frame {
            types: HashMap::from([(name.clone(), elem.clone())]),
            assigned: HashSet::from([name.clone()]),
        });
        let body_ty = self.check_expr(body, None);
        self.frames.pop();
        if matches!(op.as_str(), "sum" | "prod" | "max" | "min") {
            self.expect_ty(&body_ty, "i32", body.span());
            let ty = if body_ty == "i32" && elem != ERROR {
                "i32"
            } else {
                ERROR
            };
            self.set_expr_ty(expr, ty);
            return ty.to_string();
        }
        if matches!(op.as_str(), "forall" | "exists") {
            self.expect_ty(&body_ty, "bool", body.span());
            let ty = if body_ty == "bool" && elem != ERROR {
                "bool"
            } else {
                ERROR
            };
            self.set_expr_ty(expr, ty);
            return ty.to_string();
        }
        if op == "first" {
            self.expect_ty(&body_ty, "bool", body.span());
            if elem == ERROR || body_ty != "bool" || is_slice_type(&elem) || is_option_type(&elem)
            {
                self.set_expr_ty(expr, ERROR);
                return ERROR.to_string();
            }
            let ty = format!("?{elem}");
            self.set_expr_ty(expr, &ty);
            return ty;
        }
        ERROR.to_string()
    }

    fn check_option_builtin(
        &mut self,
        expr: &Expr,
        name: &str,
        types: Option<&HashMap<String, String>>,
    ) -> String {
        let Expr::Call { args, span, .. } = expr else {
            return ERROR.to_string();
        };
        if args.len() != 1 {
            self.report(
                span,
                &format!("{name} expects 1 argument, found {} arguments", args.len()),
            );
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let ty = arg_ty(types, &args[0]);
        if name == "some" {
            if ty == ERROR || is_slice_type(&ty) || is_option_type(&ty) {
                self.report(args[0].span(), "some expects a non-option value");
                self.set_expr_ty(expr, ERROR);
                return ERROR.to_string();
            }
            let result = format!("?{ty}");
            self.set_expr_ty(expr, &result);
            return result;
        }
        if !is_option_type(&ty) {
            self.report(args[0].span(), &format!("{name} expects an option"));
            self.set_expr_ty(expr, ERROR);
            return ERROR.to_string();
        }
        let result = if name == "is_some" {
            "bool".to_string()
        } else {
            option_elem(&ty).to_string()
        };
        self.set_expr_ty(expr, &result);
        result
    }

    fn check_interface_escapes(&mut self, name: &str) {
        let Some(interface) = self.pair(name).interface.as_ref() else {
            return;
        };
        let mut unused = interface_escape_reasons(interface);
        self.module_name = name.to_string();
        self.in_interface_spec = false;
        let source = &self.pair(name).source;
        for stmt in source_escapes(source) {
            if let Some(index) = unused.iter().position(|reason| reason == &stmt.0) {
                unused.remove(index);
            } else {
                self.report(&stmt.1, "escape needs a matching axiom in the interface");
            }
        }
    }

    fn mark_recursive(&mut self) {
        self.recursive = cyclic_functions(self.program).into_keys().collect();
    }

    fn check_forever_placement(&mut self, module_name: &str) {
        let module = &self.pair(module_name).source;
        let mut found = Vec::new();
        for func in &module.funcs {
            found.extend(forever_nodes(func.body.as_deref().unwrap_or(&[])));
        }
        if found.is_empty() {
            return;
        }
        let entry = module_name == self.program.entry;
        let has_main = module.funcs.iter().any(|func| func.name == "main");
        for node in found {
            if !entry || !has_main {
                self.report(
                    &node,
                    "forever is only allowed in the program entry point",
                );
                continue;
            }
            let owner = module.funcs.iter().find(|func| {
                forever_nodes(func.body.as_deref().unwrap_or(&[]))
                    .iter()
                    .any(|span| span == &node)
            });
            if owner.is_none_or(|func| func.name != "main") {
                self.report(
                    &node,
                    "forever is only allowed in the program entry point",
                );
            }
        }
    }

    fn report(&mut self, span: &Span, message: &str) {
        self.diagnostics.push(Diagnostic {
            path: span.path.clone(),
            line: span.line,
            column: span.column,
            message: message.to_string(),
        });
    }
}

fn arg_ty(types: Option<&HashMap<String, String>>, arg: &Expr) -> String {
    types
        .and_then(|items| items.get(&expr_key(arg)).cloned())
        .unwrap_or_else(|| ERROR.to_string())
}

fn arguments(count: usize) -> String {
    let noun = if count == 1 { "argument" } else { "arguments" };
    format!("{count} {noun}")
}

fn parameters(count: usize) -> String {
    let noun = if count == 1 {
        "parameter"
    } else {
        "parameters"
    };
    format!("{count} {noun}")
}

fn form_name(arity: usize) -> &'static str {
    match arity {
        0 => "an atom",
        1 => "a prefix form",
        2 => "an infix form",
        _ => "a form",
    }
}

fn same_written(source: &Func, interface: &Func) -> bool {
    if source.ret.display() != interface.ret.display() {
        return false;
    }
    if source.params.len() != interface.params.len() {
        return false;
    }
    source
        .params
        .iter()
        .zip(interface.params.iter())
        .all(|(left, right)| left.name == right.name && left.ty.display() == right.ty.display())
}

fn same_struct(source: &StructDecl, interface: &StructDecl) -> bool {
    source.fields.len() == interface.fields.len()
        && source.fields.iter().zip(interface.fields.iter()).all(|(left, right)| {
            left.name == right.name && left.ty.display() == right.ty.display()
        })
}

fn same_enum(source: &EnumDecl, interface: &EnumDecl) -> bool {
    source.variants.len() == interface.variants.len()
        && source
            .variants
            .iter()
            .zip(interface.variants.iter())
            .all(|(left, right)| left.name == right.name)
}

fn format_func(func: &Func) -> String {
    let params = func
        .params
        .iter()
        .map(|param| format!("{}: {}", param.name, param.ty.display()))
        .collect::<Vec<_>>()
        .join(", ");
    format!("fn {}({params}) -> {}", func.name, func.ret.display())
}

fn const_int(expr: &Expr) -> Option<i64> {
    match expr {
        Expr::IntLit { value, .. } => value.parse().ok(),
        Expr::Unary { op, expr, .. } if op == "-" => {
            if let Expr::IntLit { value, .. } = expr.as_ref() {
                value.parse::<i64>().ok().map(|parsed| -parsed)
            } else {
                None
            }
        }
        _ => None,
    }
}

fn stmt_returns(stmt: &Stmt) -> bool {
    match stmt {
        Stmt::Return { .. } | Stmt::Forever { .. } => true,
        Stmt::If {
            then_body,
            else_body: Some(else_body),
            ..
        } => block_returns(then_body) && block_returns(else_body),
        Stmt::Escape { body, .. } => block_returns(body),
        _ => false,
    }
}

fn block_returns(stmts: &[Stmt]) -> bool {
    stmts.iter().any(stmt_returns)
}

fn walk_stmts(stmts: &[Stmt]) -> Vec<&Stmt> {
    let mut out = Vec::new();
    let mut stack: Vec<&Stmt> = stmts.iter().rev().collect();
    while let Some(stmt) = stack.pop() {
        out.push(stmt);
        match stmt {
            Stmt::If {
                then_body,
                else_body,
                ..
            } => {
                if let Some(else_body) = else_body {
                    stack.extend(else_body.iter().rev());
                }
                stack.extend(then_body.iter().rev());
            }
            Stmt::While { body, .. } | Stmt::Forever { body, .. } | Stmt::Escape { body, .. } => {
                stack.extend(body.iter().rev());
            }
            _ => {}
        }
    }
    out
}

fn forever_nodes(stmts: &[Stmt]) -> Vec<Span> {
    walk_stmts(stmts)
        .into_iter()
        .filter_map(|stmt| match stmt {
            Stmt::Forever { span, .. } => Some(span.clone()),
            _ => None,
        })
        .collect()
}

fn source_escapes(module: &Module) -> Vec<(String, Span)> {
    let mut found = Vec::new();
    for func in &module.funcs {
        for stmt in walk_stmts(func.body.as_deref().unwrap_or(&[])) {
            if let Stmt::Escape { reason, span, .. } = stmt {
                found.push((reason.clone(), span.clone()));
            }
        }
    }
    found
}

fn interface_escape_reasons(module: &Module) -> Vec<String> {
    module
        .specs
        .iter()
        .filter_map(|spec| {
            if spec.kind == SpecKind::Axiom {
                if let Expr::StringLit { value, .. } = &spec.body {
                    return Some(value.clone());
                }
            }
            None
        })
        .collect()
}

fn unsupported_measure(expr: &Expr) -> Option<&Expr> {
    let mut stack = vec![expr];
    while let Some(node) = stack.pop() {
        match node {
            Expr::IntLit { .. } | Expr::Name { .. } => {}
            Expr::Unary { expr, .. } => stack.push(expr),
            Expr::Binary { left, right, .. } => {
                stack.push(right);
                stack.push(left);
            }
            _ => return Some(node),
        }
    }
    None
}

pub fn cyclic_functions(program: &Program) -> HashMap<(String, String), usize> {
    let mut graph: HashMap<(String, String), HashSet<(String, String)>> = HashMap::new();
    for (mod_name, pair) in &program.modules {
        for func in &pair.source.funcs {
            graph.insert((mod_name.clone(), func.name.clone()), called_keys(mod_name, func));
        }
    }
    let mut scc = Scc {
        graph,
        index: 0,
        stack: Vec::new(),
        on_stack: HashSet::new(),
        indices: HashMap::new(),
        low: HashMap::new(),
        cyclic: HashMap::new(),
        component_id: 0,
    };
    let nodes: Vec<(String, String)> = scc.graph.keys().cloned().collect();
    for node in nodes {
        if !scc.indices.contains_key(&node) {
            scc.strong(node);
        }
    }
    scc.cyclic
}

struct Scc {
    graph: HashMap<(String, String), HashSet<(String, String)>>,
    index: usize,
    stack: Vec<(String, String)>,
    on_stack: HashSet<(String, String)>,
    indices: HashMap<(String, String), usize>,
    low: HashMap<(String, String), usize>,
    cyclic: HashMap<(String, String), usize>,
    component_id: usize,
}

impl Scc {
    fn strong(&mut self, node: (String, String)) {
        self.indices.insert(node.clone(), self.index);
        self.low.insert(node.clone(), self.index);
        self.index += 1;
        self.stack.push(node.clone());
        self.on_stack.insert(node.clone());
        if let Some(nexts) = self.graph.get(&node).cloned() {
            for nxt in nexts {
                if !self.graph.contains_key(&nxt) {
                    continue;
                }
                if !self.indices.contains_key(&nxt) {
                    self.strong(nxt.clone());
                    let low_node = *self.low.get(&node).unwrap_or(&0);
                    let low_nxt = *self.low.get(&nxt).unwrap_or(&0);
                    self.low.insert(node.clone(), low_node.min(low_nxt));
                } else if self.on_stack.contains(&nxt) {
                    let low_node = *self.low.get(&node).unwrap_or(&0);
                    let idx_nxt = *self.indices.get(&nxt).unwrap_or(&0);
                    self.low.insert(node.clone(), low_node.min(idx_nxt));
                }
            }
        }
        if self.low.get(&node) != self.indices.get(&node) {
            return;
        }
        let mut component = Vec::new();
        loop {
            let item = self.stack.pop().expect("component");
            self.on_stack.remove(&item);
            component.push(item.clone());
            if item == node {
                break;
            }
        }
        let self_loop = component.len() == 1
            && self
                .graph
                .get(&component[0])
                .is_some_and(|edges| edges.contains(&component[0]));
        if component.len() > 1 || self_loop {
            for item in component {
                self.cyclic.insert(item, self.component_id);
            }
            self.component_id += 1;
        }
    }
}

fn called_keys(module_name: &str, func: &Func) -> HashSet<(String, String)> {
    let mut keys = HashSet::new();
    let mut exprs: Vec<&Expr> = Vec::new();
    if let Some(decreases) = &func.decreases {
        exprs.push(decreases);
    }
    for stmt in walk_stmts(func.body.as_deref().unwrap_or(&[])) {
        match stmt {
            Stmt::Let { init: Some(init), .. } => exprs.push(init),
            Stmt::Assign { expr, .. } | Stmt::Return { expr, .. } | Stmt::Expr { expr, .. } => {
                exprs.push(expr);
            }
            Stmt::If { cond, .. } | Stmt::While { cond, .. } => exprs.push(cond),
            _ => {}
        }
    }
    while let Some(expr) = exprs.pop() {
        match expr {
            Expr::Call { callee, args, .. } => {
                match callee {
                    Callee::Name { name, .. } => {
                        keys.insert((module_name.to_string(), name.clone()));
                    }
                    Callee::Select { module, name, .. } => {
                        keys.insert((module.clone(), name.clone()));
                    }
                }
                exprs.extend(args.iter());
            }
            Expr::Unary { expr, .. } => exprs.push(expr),
            Expr::Binary { left, right, .. } => {
                exprs.push(left);
                exprs.push(right);
            }
            Expr::FieldAccess { target, .. } => exprs.push(target),
            Expr::StructLit { fields, .. } => {
                exprs.extend(fields.iter().map(|(_, value, _)| value));
            }
            Expr::SliceLit { elements, .. } => exprs.extend(elements.iter()),
            Expr::Index { target, index, .. } => {
                exprs.push(target);
                exprs.push(index);
            }
            Expr::Range { start, end, .. } => {
                exprs.push(start);
                exprs.push(end);
            }
            Expr::Fold { domain, body, .. } => {
                exprs.push(domain);
                exprs.push(body);
            }
            Expr::NotationPrefix { expr, .. } => exprs.push(expr),
            Expr::NotationInfix { left, right, .. } => {
                exprs.push(left);
                exprs.push(right);
            }
            _ => {}
        }
    }
    keys
}

#[cfg(test)]
mod tests {
    use super::verify;
    use crate::load::load_program;
    use std::path::PathBuf;

    fn corpus(name: &str) -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("bench")
            .join("corpus")
            .join(name)
    }

    #[test]
    fn corpus_programs_typecheck() {
        for name in [
            "hello.lm",
            "calc.lm",
            "shapes.lm",
            "range_sum.lm",
            "mix_points.lm",
            "slice_strings.lm",
        ] {
            let path = corpus(name);
            let loaded = load_program(path.to_str().expect("utf-8 path"));
            assert!(
                loaded.diagnostics.is_empty(),
                "{name} load: {:?}",
                loaded.diagnostics
            );
            let program = loaded.program.expect("program");
            let (diagnostics, _) = verify(&program);
            assert!(diagnostics.is_empty(), "{name} verify: {diagnostics:?}");
        }
    }

    #[test]
    fn hello_missing_main_is_rejected() {
        let path = corpus("math.lm");
        let loaded = load_program(path.to_str().expect("utf-8 path"));
        let program = loaded.program.expect("program");
        let (diagnostics, _) = verify(&program);
        assert!(
            diagnostics
                .iter()
                .any(|item| item.message.contains("program needs fn main() -> i32")),
            "{diagnostics:?}"
        );
    }
}
