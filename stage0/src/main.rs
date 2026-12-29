mod dump;
mod escape;
mod lex;
mod printable;
mod token;

use std::env;
use std::fs;
use std::io::{self, Write};
use std::process;

use dump::{format_lex_error, format_token_dump};
use lex::lex;
use token::LexError;

fn main() {
    let mut args = env::args();
    let _program = args.next();
    let command = args.next();
    let file = args.next();
    match (command.as_deref(), file.as_deref(), args.next()) {
        (Some("tokens"), Some(path), None) => process::exit(dump_tokens(path)),
        _ => {
            let _ = writeln!(io::stderr(), "usage: lemma0 tokens <file>");
            process::exit(1);
        }
    }
}

fn dump_tokens(path: &str) -> i32 {
    let display = normalize(path);
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(_) => {
            let error = LexError {
                path: display.clone(),
                line: 1,
                column: 1,
                message: format!("cannot read {display}"),
            };
            let _ = writeln!(io::stderr(), "{}", format_lex_error(&error));
            return 1;
        }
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
