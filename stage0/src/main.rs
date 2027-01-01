mod ast;
mod build;
mod check;
mod dump;
mod emit;
mod escape;
mod lex;
mod load;
mod notation;
mod parse;
mod printable;
mod symbols;
mod token;
mod tree;

use std::env;
use std::fs;
use std::io::{self, Write};
use std::process;
use std::thread;

use build::build_program;
use dump::{format_lex_error, format_parse_error, format_token_dump};
use lex::lex;
use notation::check_parse_notations;
use parse::parse;
use token::LexError;
use tree::format_tree_dump;

fn main() {
    let handle = thread::Builder::new()
        .stack_size(16 * 1024 * 1024)
        .spawn(run)
        .unwrap_or_else(|_| process::exit(1));
    match handle.join() {
        Ok(code) => process::exit(code),
        Err(_) => process::exit(1),
    }
}

fn run() -> i32 {
    let mut args = env::args();
    let _program = args.next();
    let command = args.next();
    let file = args.next();
    match command.as_deref() {
        Some("tokens") => match (file.as_deref(), args.next()) {
            (Some(path), None) => dump_tokens(path),
            _ => usage(),
        },
        Some("parse") => match (file.as_deref(), args.next()) {
            (Some(path), None) => dump_parse(path),
            _ => usage(),
        },
        Some("build") => build_from_args(file, args),
        _ => usage(),
    }
}

fn usage() -> i32 {
    let _ = writeln!(
        io::stderr(),
        "usage: lemma0 tokens <file> | lemma0 parse <file> | lemma0 build <file> -o <output> [--emit-c PATH]"
    );
    1
}

fn build_from_args(file: Option<String>, mut args: impl Iterator<Item = String>) -> i32 {
    let Some(path) = file else {
        return usage();
    };
    let mut output = None;
    let mut emit_c_path = None;
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "-o" | "--output" => {
                let Some(value) = args.next() else {
                    return usage();
                };
                output = Some(value);
            }
            "--emit-c" => {
                let Some(value) = args.next() else {
                    return usage();
                };
                emit_c_path = Some(value);
            }
            _ => return usage(),
        }
    }
    let Some(output) = output else {
        return usage();
    };
    build_program(&path, &output, emit_c_path.as_deref())
}

fn dump_tokens(path: &str) -> i32 {
    let display = normalize(path);
    let text = match read_source(path, &display) {
        Ok(text) => text,
        Err(code) => return code,
    };
    match lex(&text, &display) {
        Ok(tokens) => {
            let dump = format_token_dump(&tokens);
            if io::stdout().write_all(dump.as_bytes()).is_err() {
                return 1;
            }
            0
        }
        Err(error) => {
            let _ = writeln!(io::stderr(), "{}", format_lex_error(&error));
            1
        }
    }
}

fn dump_parse(path: &str) -> i32 {
    let display = normalize(path);
    let text = match read_source(path, &display) {
        Ok(text) => text,
        Err(code) => return code,
    };
    let interface = path.ends_with(".lmi");
    match parse(&text, &display, interface) {
        Ok(module) => {
            if interface {
                if let Some(error) = check_parse_notations(&module) {
                    let _ = writeln!(io::stderr(), "{}", format_parse_error(&error));
                    return 1;
                }
            }
            let dump = format_tree_dump(&module);
            if io::stdout().write_all(dump.as_bytes()).is_err() {
                return 1;
            }
            0
        }
        Err(error) => {
            let _ = writeln!(io::stderr(), "{}", format_parse_error(&error));
            1
        }
    }
}

fn read_source(path: &str, display: &str) -> Result<String, i32> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(text),
        Err(_) => {
            let error = LexError {
                path: display.to_string(),
                line: 1,
                column: 1,
                message: format!("cannot read {display}"),
            };
            let _ = writeln!(io::stderr(), "{}", format_lex_error(&error));
            Err(1)
        }
    }
}

fn normalize(path: &str) -> String {
    let replaced = if cfg!(windows) {
        path.replace('\\', "/")
    } else {
        path.to_string()
    };
    let absolute = replaced.starts_with('/');
    let preserve_double_root = replaced.starts_with("//") && !replaced.starts_with("///");
    let mut parts: Vec<&str> = Vec::new();
    for part in replaced.split('/') {
        if part.is_empty() || part == "." {
            continue;
        }
        parts.push(part);
    }
    let joined = parts.join("/");
    if preserve_double_root {
        if joined.is_empty() {
            "//".to_string()
        } else {
            format!("//{joined}")
        }
    } else if absolute {
        if joined.is_empty() {
            "/".to_string()
        } else {
            format!("/{joined}")
        }
    } else if joined.is_empty() {
        ".".to_string()
    } else {
        joined
    }
}
