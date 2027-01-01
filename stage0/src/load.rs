//! Load a .lm file, its .lmi file, and the modules it imports.

use std::fs;
use std::path::{Path, PathBuf};

use crate::ast::{Diagnostic, ModulePair, Program, Span};
use crate::parse::parse;

pub struct LoadResult {
    pub program: Option<Program>,
    pub diagnostics: Vec<Diagnostic>,
    pub sources: Vec<(String, String)>,
}

pub fn load_program(entry: &str) -> LoadResult {
    let mut loader = Loader::new();
    loader.load_file(Path::new(entry), false, None);
    if !loader.diagnostics.is_empty() {
        return LoadResult {
            program: None,
            diagnostics: loader.diagnostics,
            sources: loader.sources,
        };
    }
    let stem = Path::new(entry)
        .file_stem()
        .and_then(|stem| stem.to_str())
        .unwrap_or("")
        .to_string();
    LoadResult {
        program: Some(Program {
            entry: stem,
            modules: loader.modules,
        }),
        diagnostics: Vec::new(),
        sources: loader.sources,
    }
}

struct Loader {
    diagnostics: Vec<Diagnostic>,
    sources: Vec<(String, String)>,
    modules: Vec<(String, ModulePair)>,
    stack: Vec<String>,
}

impl Loader {
    fn new() -> Self {
        Self {
            diagnostics: Vec::new(),
            sources: Vec::new(),
            modules: Vec::new(),
            stack: Vec::new(),
        }
    }

    fn load_file(&mut self, path: &Path, need_interface: bool, use_span: Option<&Span>) {
        let display = normalize(path);
        let stem = path
            .file_stem()
            .and_then(|stem| stem.to_str())
            .unwrap_or("")
            .to_string();
        if self.stack.iter().any(|name| name == &stem) {
            self.fail(use_span, &display, &format!("import cycle on module {stem}"));
            return;
        }
        if self.modules.iter().any(|(name, _)| name == &stem) {
            return;
        }
        if path.extension().and_then(|ext| ext.to_str()) != Some("lm") {
            self.fail(use_span, &display, "expected a .lm source file");
            return;
        }
        let Some(text) = self.read(path, &display, use_span) else {
            return;
        };
        let source = match parse(&text, &display, false) {
            Ok(module) => module,
            Err(error) => {
                self.diagnostics.push(Diagnostic {
                    path: error.path,
                    line: error.line,
                    column: error.column,
                    message: error.message,
                });
                return;
            }
        };
        let interface_path = path.with_extension("lmi");
        let interface_display = normalize(&interface_path);
        let interface = if interface_path.is_file() {
            let Some(interface_text) = self.read(&interface_path, &interface_display, None) else {
                return;
            };
            match parse(&interface_text, &interface_display, true) {
                Ok(module) => Some(module),
                Err(error) => {
                    self.diagnostics.push(Diagnostic {
                        path: error.path,
                        line: error.line,
                        column: error.column,
                        message: error.message,
                    });
                    return;
                }
            }
        } else if need_interface {
            self.fail(
                use_span,
                &display,
                &format!("module {stem} needs an interface file {interface_display}"),
            );
            return;
        } else {
            None
        };
        self.stack.push(stem.clone());
        let mut loaded = Vec::new();
        let parent = path.parent().unwrap_or_else(|| Path::new(""));
        for (used, span) in &source.uses {
            if loaded.iter().any(|name| name == used) {
                continue;
            }
            loaded.push(used.clone());
            let child = if parent.as_os_str().is_empty() {
                PathBuf::from(format!("{used}.lm"))
            } else {
                parent.join(format!("{used}.lm"))
            };
            self.load_file(&child, true, Some(span));
        }
        self.stack.pop();
        self.modules.push((stem, ModulePair { source, interface }));
    }

    fn read(&mut self, path: &Path, display: &str, use_span: Option<&Span>) -> Option<String> {
        match fs::read_to_string(path) {
            Ok(text) => {
                self.sources.push((display.to_string(), text.clone()));
                Some(text)
            }
            Err(_) => {
                self.fail(use_span, display, &format!("cannot read {display}"));
                None
            }
        }
    }

    fn fail(&mut self, span: Option<&Span>, display: &str, message: &str) {
        if let Some(span) = span {
            self.diagnostics.push(Diagnostic {
                path: span.path.clone(),
                line: span.line,
                column: span.column,
                message: message.to_string(),
            });
            return;
        }
        self.diagnostics.push(Diagnostic {
            path: display.to_string(),
            line: 1,
            column: 1,
            message: message.to_string(),
        });
    }
}

pub fn normalize(path: &Path) -> String {
    let text = path.to_string_lossy().replace('\\', "/");
    if let Some(stripped) = text.strip_prefix("./") {
        stripped.to_string()
    } else {
        text
    }
}
