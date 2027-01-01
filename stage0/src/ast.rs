//! Parsed programs and source locations.

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Span {
    pub path: String,
    pub line: usize,
    pub column: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ParseError {
    pub path: String,
    pub line: usize,
    pub column: usize,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TypeRef {
    pub name: String,
    pub span: Span,
    pub is_slice: bool,
    pub module: Option<String>,
    pub is_option: bool,
}

impl TypeRef {
    pub fn display(&self) -> String {
        let base = match &self.module {
            Some(module) => format!("{module}.{}", self.name),
            None => self.name.clone(),
        };
        if self.is_slice {
            format!("[]{base}")
        } else if self.is_option {
            format!("?{base}")
        } else {
            base
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Param {
    pub name: String,
    pub ty: TypeRef,
    pub span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Field {
    pub name: String,
    pub ty: TypeRef,
    pub span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StructDecl {
    pub name: String,
    pub fields: Vec<Field>,
    pub span: Span,
    pub name_span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EnumVariant {
    pub name: String,
    pub span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EnumDecl {
    pub name: String,
    pub variants: Vec<EnumVariant>,
    pub span: Span,
    pub name_span: Span,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SpecKind {
    Axiom,
    Invariant,
}

impl SpecKind {
    pub fn as_str(self) -> &'static str {
        match self {
            SpecKind::Axiom => "axiom",
            SpecKind::Invariant => "invariant",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Quantifier {
    None,
    Forall,
    Exists,
}

impl Quantifier {
    pub fn as_str(self) -> Option<&'static str> {
        match self {
            Quantifier::None => Option::None,
            Quantifier::Forall => Some("forall"),
            Quantifier::Exists => Some("exists"),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SpecDecl {
    pub kind: SpecKind,
    pub name: String,
    pub params: Vec<Param>,
    pub body: Expr,
    pub span: Span,
    pub name_span: Span,
    pub quantifier: Quantifier,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NotationDecl {
    pub symbol: String,
    pub target: String,
    pub span: Span,
    pub target_span: Span,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Callee {
    Name { name: String, span: Span },
    Select {
        module: String,
        name: String,
        span: Span,
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Expr {
    IntLit {
        value: String,
        span: Span,
    },
    BoolLit {
        value: bool,
        span: Span,
    },
    StringLit {
        value: String,
        span: Span,
    },
    Name {
        name: String,
        span: Span,
    },
    Unary {
        op: String,
        expr: Box<Expr>,
        span: Span,
    },
    Binary {
        op: String,
        left: Box<Expr>,
        right: Box<Expr>,
        span: Span,
    },
    Call {
        callee: Callee,
        args: Vec<Expr>,
        span: Span,
    },
    FieldAccess {
        target: Box<Expr>,
        field: String,
        span: Span,
    },
    StructLit {
        module: Option<String>,
        name: String,
        fields: Vec<(String, Expr, Span)>,
        span: Span,
    },
    SliceLit {
        elements: Vec<Expr>,
        span: Span,
    },
    Index {
        target: Box<Expr>,
        index: Box<Expr>,
        span: Span,
    },
    NotationAtom {
        symbol: String,
        span: Span,
    },
    NotationPrefix {
        symbol: String,
        expr: Box<Expr>,
        span: Span,
    },
    NotationInfix {
        symbol: String,
        left: Box<Expr>,
        right: Box<Expr>,
        span: Span,
    },
    Range {
        start: Box<Expr>,
        end: Box<Expr>,
        span: Span,
    },
    Fold {
        op: String,
        name: String,
        domain: Box<Expr>,
        body: Box<Expr>,
        span: Span,
        name_span: Span,
    },
    NoneLit {
        span: Span,
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Stmt {
    Let {
        name: String,
        ty: Option<TypeRef>,
        init: Option<Expr>,
        span: Span,
    },
    Assign {
        name: String,
        expr: Expr,
        span: Span,
    },
    Return {
        expr: Expr,
        span: Span,
    },
    If {
        cond: Expr,
        then_body: Vec<Stmt>,
        else_body: Option<Vec<Stmt>>,
        span: Span,
    },
    While {
        cond: Expr,
        body: Vec<Stmt>,
        span: Span,
    },
    Forever {
        body: Vec<Stmt>,
        span: Span,
    },
    Escape {
        reason: String,
        body: Vec<Stmt>,
        span: Span,
    },
    Expr {
        expr: Expr,
        span: Span,
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Func {
    pub name: String,
    pub params: Vec<Param>,
    pub ret: TypeRef,
    pub body: Option<Vec<Stmt>>,
    pub span: Span,
    pub name_span: Span,
    pub decreases: Option<Expr>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Module {
    pub name: String,
    pub name_span: Span,
    pub uses: Vec<(String, Span)>,
    pub funcs: Vec<Func>,
    pub span: Span,
    pub path: String,
    pub structs: Vec<StructDecl>,
    pub enums: Vec<EnumDecl>,
    pub specs: Vec<SpecDecl>,
    pub notations: Vec<NotationDecl>,
    pub allow_escape: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Diagnostic {
    pub path: String,
    pub line: usize,
    pub column: usize,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ModulePair {
    pub source: Module,
    pub interface: Option<Module>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Program {
    pub entry: String,
    pub modules: Vec<(String, ModulePair)>,
}

impl Program {
    pub fn pair(&self, name: &str) -> Option<&ModulePair> {
        self.modules
            .iter()
            .find(|(module_name, _)| module_name == name)
            .map(|(_, pair)| pair)
    }

    pub fn contains(&self, name: &str) -> bool {
        self.pair(name).is_some()
    }
}

impl Expr {
    pub fn span(&self) -> &Span {
        match self {
            Expr::IntLit { span, .. }
            | Expr::BoolLit { span, .. }
            | Expr::StringLit { span, .. }
            | Expr::Name { span, .. }
            | Expr::Unary { span, .. }
            | Expr::Binary { span, .. }
            | Expr::Call { span, .. }
            | Expr::FieldAccess { span, .. }
            | Expr::StructLit { span, .. }
            | Expr::SliceLit { span, .. }
            | Expr::Index { span, .. }
            | Expr::NotationAtom { span, .. }
            | Expr::NotationPrefix { span, .. }
            | Expr::NotationInfix { span, .. }
            | Expr::Range { span, .. }
            | Expr::Fold { span, .. }
            | Expr::NoneLit { span } => span,
        }
    }
}

impl Stmt {
    pub fn span(&self) -> &Span {
        match self {
            Stmt::Let { span, .. }
            | Stmt::Assign { span, .. }
            | Stmt::Return { span, .. }
            | Stmt::If { span, .. }
            | Stmt::While { span, .. }
            | Stmt::Forever { span, .. }
            | Stmt::Escape { span, .. }
            | Stmt::Expr { span, .. } => span,
        }
    }
}

pub fn format_diagnostic(diagnostic: &Diagnostic, sources: &[(String, String)]) -> String {
    let header = format!(
        "{}:{}:{}: error: {}",
        diagnostic.path, diagnostic.line, diagnostic.column, diagnostic.message
    );
    let Some((_, text)) = sources.iter().find(|(path, _)| path == &diagnostic.path) else {
        return header;
    };
    let lines: Vec<&str> = text.lines().collect();
    if diagnostic.line < 1 || diagnostic.line > lines.len() {
        return header;
    }
    let source = lines[diagnostic.line - 1];
    let column = if diagnostic.column > 0 {
        diagnostic.column
    } else {
        1
    };
    let caret = format!("{}{}", " ".repeat(column - 1), "^");
    format!("{header}\n{source}\n{caret}")
}
