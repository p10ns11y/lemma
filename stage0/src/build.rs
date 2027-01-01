//! Build command: check a program, then emit C and compile it.

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::ast::format_diagnostic;
use crate::check::verify;
use crate::emit::emit_c;
use crate::load::load_program;

pub const C_FLAGS: [&str; 7] = [
    "-std=c11",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-Wno-unused-function",
    "-Wno-unused-variable",
    "-Wno-unused-parameter",
];

pub fn build_program(entry: &str, output: &str, emit_c_path: Option<&str>) -> i32 {
    let loaded = load_program(entry);
    let mut diagnostics = loaded.diagnostics;
    let mut typed = None;
    if loaded.program.is_some() && diagnostics.is_empty() {
        let program = loaded.program.as_ref().expect("program");
        let (checked, types) = verify(program);
        diagnostics.extend(checked);
        typed = Some(types);
    }
    if !diagnostics.is_empty() {
        for diagnostic in &diagnostics {
            eprintln!("{}", format_diagnostic(diagnostic, &loaded.sources));
        }
        return 1;
    }
    let Some(program) = loaded.program.as_ref() else {
        return 1;
    };
    let Some(typed) = typed.as_ref() else {
        return 1;
    };
    let source = emit_c(program, typed, None);
    if let Some(path) = emit_c_path {
        if let Some(parent) = Path::new(path).parent() {
            if !parent.as_os_str().is_empty() && fs::create_dir_all(parent).is_err() {
                eprintln!("error: cannot write C to {path}");
                return 1;
            }
        }
        if fs::write(path, &source).is_err() {
            eprintln!("error: cannot write C to {path}");
            return 1;
        }
    }
    compile_c(&source, Path::new(output))
}

pub fn compile_c(source: &str, output: &Path) -> i32 {
    let compiler = which("cc").or_else(|| which("gcc"));
    let Some(compiler) = compiler else {
        eprintln!("error: C compiler not found");
        return 1;
    };
    let tool = Path::new(&compiler)
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("cc");
    if let Some(parent) = output.parent() {
        if !parent.as_os_str().is_empty() && fs::create_dir_all(parent).is_err() {
            eprintln!("error: cannot write {}", output.display());
            return 1;
        }
    }
    let tmp_dir = env::temp_dir().join(format!("lemma0-{}", std::process::id()));
    if fs::create_dir_all(&tmp_dir).is_err() {
        eprintln!("error: cannot write temporary C");
        return 1;
    }
    let c_path = tmp_dir.join("program.c");
    if fs::write(&c_path, source).is_err() {
        let _ = fs::remove_dir_all(&tmp_dir);
        eprintln!("error: cannot write temporary C");
        return 1;
    }
    let tmp_bin = output.with_file_name(format!(
        ".{}-{}",
        output
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("out"),
        std::process::id()
    ));
    let status = Command::new(&compiler)
        .args(C_FLAGS)
        .arg("-o")
        .arg(&tmp_bin)
        .arg(&c_path)
        .output();
    let _ = fs::remove_dir_all(&tmp_dir);
    match status {
        Ok(proc) if proc.status.success() => {
            if fs::rename(&tmp_bin, output).is_err() {
                let _ = fs::remove_file(&tmp_bin);
                eprintln!("error: cannot write {}", output.display());
                return 1;
            }
            0
        }
        Ok(proc) => {
            let _ = fs::remove_file(&tmp_bin);
            eprintln!("error: {tool} failed");
            let err = String::from_utf8_lossy(&proc.stderr)
                .replace(&c_path.to_string_lossy().to_string(), "<generated.c>");
            let err = err.trim();
            if !err.is_empty() {
                eprintln!("{err}");
            }
            1
        }
        Err(_) => {
            let _ = fs::remove_file(&tmp_bin);
            eprintln!("error: {tool} failed");
            1
        }
    }
}

fn which(name: &str) -> Option<String> {
    let path = env::var_os("PATH")?;
    for dir in env::split_paths(&path) {
        let candidate: PathBuf = dir.join(name);
        if candidate.is_file() {
            return Some(candidate.to_string_lossy().to_string());
        }
    }
    None
}
