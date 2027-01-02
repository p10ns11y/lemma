# Lemma

This is attempt one of Lemma, a general-purpose verified language, first applied to the kingsparrow stack.

The North Star intent is [visualizer issue 113](https://github.com/p10ns11y/visualizer/issues/113). This repository is the first small slice of that intent.

Source files use `.lm`. Interface files use `.lmi`. An interface lists the public signatures of a module. The matching source file defines them. A source file may also define helpers that the interface does not list.

## Syntax

A newline ends a statement. An indent starts a block. Built-in types are `i32`, `bool`, `string`, bounds-checked slices `[]T`, and options `?T`, plus user-defined `struct` and `enum` types. Control flow includes `if`/`else`, bounded big operators, `first`, `forever` at the entry point, `escape`, and measured recursion. `while` is a `verify` error; see [WHILE.md](WHILE.md). `print` writes one value and a newline; `len` returns a slice's `i32` length. A comparison of two identical pure operands is emitted as `true` or `false`. Call arguments and struct fields are evaluated left to right. This order is defined since #9; before #9 it depended on the C compiler.

## Big operators, `first`, `forever`, `escape`, and recursion

A big operator is `∑ i ∈ 0..n, body` or `∑ x ∈ xs, body`. The same shape works for `∏`, `∀`, `∃`, `max`, `min`, and `first`. ASCII words are `sum`, `prod`, `forall`, `exists`, `max`, `min`, and `in`. LaTeX escapes are `\sum`, `\prod`, `\forall`, `\exists`, `\max`, `\min`, and `\in`. Every operator becomes one left-fold node. Integer `∑` and `∏` use `i32` and trap on overflow. The check is never dropped. Ordinary signed `+`, `-`, `*`, and unary `-` trap on overflow unless range analysis proves the result fits in `i32`.

A spec quantifier stays `∀ x: T. formula`. A runtime fold is `∀ i ∈ s, body`. The parser tells them apart by `:` versus `∈`.

`first i ∈ s, p` returns `?T`. `none`, `some(x)`, `is_some(o)`, and `get(o)` are the option forms. `first` is the only early exit.

`forever` is allowed only in `main` of the entry module. It cannot nest, and its body cannot contain `escape`.

`escape "reason"` needs a non-empty reason with no `*/` and no control character. The module must declare `escapes` on the line after `module`. `escape` cannot wrap `forever` or `first`. When the module has a `.lmi`, each escape needs a matching axiom there that carries the same reason, written as `axiom name: "reason"`. `lemma escapes` lists source escapes and checks that interface. `lemma latex` prints those axioms.

A recursive function needs `decreases expr`. The C backend checks that the measure is non-negative and strictly smaller on every call inside a recursive cycle.

A reserved Unicode operator is its own token at the start of a token. `∃ℕ` lexes as two tokens, `exists` then `Nat`. Identifier continuation still uses alphanumeric characters, so `xℕ` is one identifier. `∃` is not alphanumeric, so it cannot continue an identifier, and it cannot be a runtime name. Identifier classification uses the runtime's Unicode data, and stored tables are a later step.

Interface files (`.lmi`) may also declare [`AppGenMathPhyLang`](https://github.com/thecuriousts/ensembly/blob/1fc8ced18a2c2db5d9c4e88810ab99f45d2bd43a/prototype/arch-design/formal_problem_definition.AppGenMathPhyLang.md)-inspired `axiom` and `invariant` specifications using ASCII (`forall`, `exists`, `&&`, `||`, `!`, `=>`, `<=>`, `<=`, `>=`, `!=`, `->`, `:=`), Unicode math operators (`∀`, `∃`, `∧`, `∨`, `¬`, `⇒`, `⇔`, `≤`, `≥`, `≠`, `→`, `≔`), or the matching LaTeX-style input escapes. Specification parameters may use the type `Nat` (`ℕ`, `\Nat`, `\mathbb{N}`). Specifications are typechecked by `verify` and erased before C emission. See [issue #2](https://github.com/p10ns11y/lemma/issues/2) for the staged compiler roadmap.

Today `Nat` is only a specification type. `verify` treats `Nat` as `i32`. Negative integers are allowed. `Nat` is not a runtime type in `.lm` files.

## check-contract

`lemma check-contract <spec.lmi> --facts <facts.json>` evaluates every `invariant` over finite facts. `lemma check-contract <spec.lmi> --program <module.lm>` checks invariants about program functions. The Python front end accepts these interface extensions, which Stage-0 does not yet parse:

- `domain Name` declares a finite domain type. The name is an identifier, not a reserved word. `domain Name may_be_empty` allows that domain to have no members in the facts file.
- An interface `fn` may take domain parameters and return `Nat` or `Bool`. `Bool` is the specification spelling of `bool`.
- A specification body may nest `forall x: T. formula` and `exists x: T. formula`. The leading spec form stays `∀ x: T. formula`. A runtime fold stays `∀ i ∈ s, body`.

The facts file is a JSON object:

```json
{
  "domains": { "Fn": ["main", "helper"] },
  "facts": {
    "lines": [{ "args": ["main"], "value": 12 }],
    "calls": [{ "args": ["main", "helper"], "value": true }]
  }
}
```

`domains` maps each domain type to its member strings. `facts` maps each fact function to rows of argument lists and values. `Nat` values are JSON integers that are zero or greater. `Bool` values are JSON `true` or `false`. Every used fact needs a row for every combination of domain members. An empty domain is a facts error unless the interface declares `domain Name may_be_empty`. Over an allowed empty domain, `forall` holds and `exists` fails.

Exit 0 prints `holds over facts`. Exit 1 prints one line per failed invariant: the name and the `forall` binding, or `no witness exists in the domain` for `exists`. Exit 2 reports a missing fact, a value outside its domain, a negative `Nat` value, or an empty domain that is not declared `may_be_empty`. Those cases are errors. `lemma flow-facts` extracts facts from an XState v5 machine. `lemma c-facts` extracts C legibility facts from the Python emitter. A later change adds the same facts from lemma0. Helper allowlist facts come from `check-bin` imports on the linked binary.

### Program functions

`lemma check-contract <spec.lmi> --program <module.lm>` reads optional `--config PATH` and otherwise uses `contracts/check-contract.json`. Quantifiers may range over `i32`, `Nat`, or `Bool`. Program-mode `Nat` is `0..2147483647`. `i32` is `-2147483648..2147483647`.

The MiniZinc step translates the negation of a supported invariant. A function is supported when its body is pure arithmetic and boolean code: `let`, assignment, `if`, `return`, and calls to other supported functions. Loops, folds, slices, and other calls are unsupported. The solver is the pinned MiniZinc 2.11.1 release with the bundled OR Tools CP-SAT backend. `scripts/install_minizinc.sh` checks the SHA-256 digest in `third_party/minizinc/2.11.1-linux-x86_64.sha256`. UNSAT prints `proven (bounded domain, MiniZinc 2.11.1)`. SAT prints `counterexample` and the values, then exits 1. A timeout, a missing solver, or an unsupported construct falls back to bounded testing.

`proven` means the invariant holds over the modelled domain and the modelled semantics only. It is not a proof of the emitted machine code.

Ordinary `+`, `-`, `*`, and unary `-` trap on signed overflow in the emitted C, except where range analysis proves the result fits in `i32`. A proven site is emitted as plain C arithmetic. Every other site still calls `lm_add_i32`, `lm_sub_i32`, `lm_mul_i32`, or `lm_neg_i32`. Those helpers are `static inline` with `__attribute__((always_inline))`. They call `lm_trap` when `__builtin_add_overflow`, `__builtin_sub_overflow`, or `__builtin_mul_overflow` reports overflow. Elision happens only when overflow is impossible, so the traps model is unchanged: an elided site cannot trap, and a site that can overflow still traps. An overflowing input is not a counterexample of the invariant. MiniZinc excludes those trapping inputs the same way it excludes `/` and `%` traps. `/` and `%` trap on a zero divisor and on `-2147483648 / -1` or `-2147483648 % -1`. Fold `sum` and `prod` still trap on overflow in the emitted C; a body that uses a fold is unsupported for MiniZinc and is tested only in bounded mode.

Bounded mode compiles the emitted C and runs every input in `-bounded_range..bounded_range` (and `0..bounded_range` for `Nat`), then `bounded_count` seeded random inputs. A failure prints `counterexample` and a shrunk binding. Success prints `tested (bounded)`, never `proven`.

## Breaking changes

`exists`, `Nat`, `ℕ`, `∃`, and `notation` are reserved. On `main`, pull request #6 still lexed `exists`, `Nat`, and `ℕ` as identifiers. Those names can no longer be used as function names, parameter names, or other identifiers. Rename them. `∃` is reserved as the exists operator. `notation` is reserved for notation declarations.

### Input escapes

Both lexers share one escape table. Each escape lexes to the same canonical kind as the matching Unicode operator or ASCII word. The token dump prints that canonical kind. The lexeme is the source text as written, so `\forall` dumps as kind `forall` with lexeme `\forall`, `∀` dumps as kind `forall` with lexeme `∀`, and `forall` dumps as kind `forall` with lexeme `forall`.

| Escape | Also | Unicode | ASCII | Kind |
| --- | --- | --- | --- | --- |
| `\forall` | | `∀` | `forall` | `forall` |
| `\exists` | | `∃` | `exists` | `exists` |
| `\Nat` | `\mathbb{N}` | `ℕ` | `Nat` | `Nat` |
| `\land` | | `∧` | `&&` | `&&` |
| `\lor` | | `∨` | `\|\|` | `\|\|` |
| `\neg` | | `¬` | `!` | `!` |
| `\Rightarrow` | `\implies` | `⇒` | `=>` | `=>` |
| `\iff` | | `⇔` | `<=>` | `<=>` |
| `\le` | | `≤` | `<=` | `<=` |
| `\ge` | | `≥` | `>=` | `>=` |
| `\ne` | | `≠` | `!=` | `!=` |
| `\to` | | `→` | `->` | `->` |
| `\coloneqq` | | `≔` | `:=` | `:=` |
| `\sum` | | `∑` | `sum` | `sum` |
| `\prod` | | `∏` | `prod` | `prod` |
| `\max` | | | `max` | `max` |
| `\min` | | | `min` | `min` |
| `\in` | | `∈` | `in` | `in` |

An escape name runs over all identifier characters after the backslash. `\forall2`, `\forall_x`, and `\forallé` are each one unknown escape, not `forall` followed by another token. An unknown escape is a lexer error. Both lexers write the same message and the same `line:col`, and both exit with status 1. In that message, a control or invisible character is written as `U+XXXX`, with uppercase hex and at least four digits.

Source keeps escapes and ASCII words as written. Unicode is the stored syntax. `./lemma fmt <file>` rewrites escapes and ASCII words to that Unicode form. It leaves strings, comments, and the parsed tree unchanged. It keeps CRLF line endings. Running `fmt` twice gives the same text as running it once.

```
module hello

fn main() -> i32
    print("hello")
    return 0
```

An interface is only signatures. `examples/math.lmi` begins:

```
module math

fn add(a: i32, b: i32) -> i32
```

`examples/calc.lm` imports `math` and does a little arithmetic. `examples/math.lmi` declares `add`, `sub`, and `both_positive`. `examples/math.lm` defines them, plus a helper that stays out of the interface. The surface syntax has no manual memory management.

## Notation

An interface file may declare a notation:

```
notation "⊕" => add
notation "⋆" => succ
```

The left side is a string. That string must lex as one operator symbol: a printable character that is not a letter, digit, ASCII operator, or reserved Unicode operator. The symbol must be one entry in the LaTeX allowlist below. Any other symbol, including `↯`, `😀`, `$`, and the merged symbol `⊕⋆`, is a located `verify` error. The right side is a function name in the same interface.

The target's parameter count chooses the form:

- 0 parameters: an atom, written as the symbol alone
- 1 parameter: a prefix operator, written `⋆ n`
- 2 parameters: an infix operator, written `n ⊕ m`

An infix notation is left-associative and binds at the same level as `*`, `/`, and `%`. A prefix notation binds like unary `-`. An atom is the symbol alone, so `◇ ⊕ 1` is the infix `⊕` applied to the atom `◇` and `1`.

`verify` checks each notation. The target must resolve to a function in that interface. The parameter count must be 0, 1, or 2. A use of the symbol must match that form. A symbol outside the LaTeX allowlist is a located error. Each of those failures is a located error.

The LaTeX allowlist is the only notation table. Each symbol has one command, and each command reads back as that one symbol:

| Symbol | Command |
| --- | --- |
| `⊕` | `\oplus` |
| `⋆` | `\star` |
| `◇` | `\diamond` |
| `⊗` | `\otimes` |
| `⊙` | `\odot` |
| `⊖` | `\ominus` |
| `⊘` | `\oslash` |
| `∘` | `\circ` |
| `•` | `\bullet` |
| `⊎` | `\uplus` |
| `⊓` | `\sqcap` |
| `⊔` | `\sqcup` |
| `△` | `\triangle` |
| `†` | `\dagger` |
| `‡` | `\ddagger` |
| `⊛` | `\circledast` |

The parser uses the declared arity to choose atom, prefix, or infix. `◇ ⊕ 1` is the infix `⊕` applied to the atom `◇` and `1`. `⋆ 1 ⊕ 1` is the infix `⊕` applied to the prefix `⋆ 1` and `1`.

## LaTeX output

`./lemma latex <file.lmi>` parses the interface, runs `verify`, and prints the same tree as KaTeX-ready text. That text is the subset `lemma load` reads. Unicode, ASCII, and escape spellings of one formula print the same text.

`./lemma latex --json <file.lmi>` prints the same formulas as a JSON list of strings, one formula for each printed block, without the surrounding `$` delimiters.

One rule per node:

- module `M`: `\begin{definition}` `\label{module}` `$\mathrm{module}\;\mathtt{M}$`
- `struct S` with fields: `\begin{definition}` `\label{S}` with `\mathrm{struct}`
- `enum E` with variants: `\begin{definition}` `\label{E}` with `\mathrm{enum}`
- `fn f(a: T, b: U) -> R`: `\begin{definition}` `\label{f}` `$\mathit{f}(\mathit{a}: T,\;\mathit{b}: U) \to R$`
- `notation "⊕" => add`: `\begin{definition}` `\label{notation:⊕}` `$\mathbin{\oplus} \mapsto \mathit{add}$`
- `axiom`: `\begin{axiom}` with `\label` and the formula in `$...$`
- `invariant`: `\begin{lemma}` with `\label` and the formula in `$...$`
- `forall` / `exists`: `\forall` / `\exists`, then `\mathit{name} : type`, then `.\;`
- `Nat`: `\mathbb{N}`
- `i32`, `bool`, `string`: `\mathtt{i32}`, `\mathtt{bool}`, `\mathtt{string}`
- slice `[]T`: `[T]`
- identifiers: `\mathit{sum\_manhattan}`, escaping `_`, `{`, `}`, `\`, `$`, `%`, `&`, `#`, `^`, and `~`
- calls: `\mathit{name}(args)`
- `&&`, `||`, `!`, `=>`, `<=>`, `<=`, `>=`, `!=`: `\land`, `\lor`, `\neg`, `\Rightarrow`, `\iff`, `\le`, `\ge`, `\ne`
- `==`: `=`
- `*`: `\cdot`
- `%`: `\bmod`
- notation infix: `\mathbin{\oplus}` for `⊕`
- notation prefix: `\mathop{\star}` for `⋆`
- notation atom: `\mathord{\diamond}` for `◇`
- other allowlisted symbols: the same arity tag around that symbol's command, so `⊗` prints as `\mathbin{\otimes}`
- `\label{...}`: the node name, with `$`, `^`, `~`, and the other LaTeX special characters escaped; `_` stays as written
- string literals: `\text{...}` with the same special-character escapes as identifiers, including `\^{}` and `\textasciitilde{}`

KaTeX in strict mode rejects the raw characters `⋆` and `◇`, so the printer writes `\star` and `\diamond` inside the arity tag. `⊕` is accepted as Unicode, and the printer still writes `\oplus` so each allowlisted symbol has one command spelling.

A program may use a non-ASCII name such as `漢字`. `lemma latex` prints a name only when every character renders in KaTeX 0.19.4 strict mode inside both `\mathit` and `\mathtt`. `α` and `ℕ` are in that set. `漢字` and `é` are not. A name KaTeX cannot render is a located error that names the character as `U+XXXX`, with the line and column of that character. A string prints through `\text{...}` only when every character renders there after the special-character escapes. `漢字` and `é` can appear in a string. `α`, `😀`, and a combining mark cannot. Those characters are the same kind of located error.

`lemma latex` reads the checked-in table in `src/lemma/latex_chars.py` and does not call Node. Regenerate that table from the pinned KaTeX with:

```
npm ci --ignore-scripts --prefix tests
node tests/gen_latex_chars.mjs
```

`./lemma latex examples/math.lmi` prints:

```
\begin{definition}
\label{module}
$\mathrm{module}\;\mathtt{math}$
\end{definition}
\begin{definition}
\label{add}
$\mathit{add}(\mathit{a}: \mathtt{i32},\;\mathit{b}: \mathtt{i32}) \to \mathtt{i32}$
\end{definition}
\begin{definition}
\label{sub}
$\mathit{sub}(\mathit{a}: \mathtt{i32},\;\mathit{b}: \mathtt{i32}) \to \mathtt{i32}$
\end{definition}
\begin{definition}
\label{both_positive}
$\mathit{both\_positive}(\mathit{a}: \mathtt{i32},\;\mathit{b}: \mathtt{i32}) \to \mathtt{bool}$
\end{definition}
```

`./lemma latex examples/geom.lmi` prints:

```
\begin{definition}
\label{module}
$\mathrm{module}\;\mathtt{geom}$
\end{definition}
\begin{definition}
\label{Point}
$\mathrm{struct}\;\mathit{Point}\;(\mathit{x}: \mathtt{i32},\;\mathit{y}: \mathtt{i32})$
\end{definition}
\begin{definition}
\label{Quadrant}
$\mathrm{enum}\;\mathit{Quadrant}\;(\mathit{Origin},\;\mathit{First},\;\mathit{Other})$
\end{definition}
\begin{definition}
\label{manhattan}
$\mathit{manhattan}(\mathit{p}: \mathit{Point}) \to \mathtt{i32}$
\end{definition}
\begin{definition}
\label{classify}
$\mathit{classify}(\mathit{p}: \mathit{Point}) \to \mathit{Quadrant}$
\end{definition}
\begin{definition}
\label{sum_manhattan}
$\mathit{sum\_manhattan}(\mathit{pts}: [\mathit{Point}]) \to \mathtt{i32}$
\end{definition}
\begin{axiom}
\label{manhattan_nonneg}
$\forall \mathit{p} : \mathit{Point}.\; \mathit{manhattan}(\mathit{p}) \ge 0$
\end{axiom}
\begin{lemma}
\label{first_quadrant}
$\forall \mathit{p} : \mathit{Point}.\; \mathit{classify}(\mathit{p}) = \mathit{Quadrant}.\mathit{First} \iff \mathit{p}.\mathit{x} > 0 \land \mathit{p}.\mathit{y} > 0$
\end{lemma}
```

## LaTeX input

`./lemma load <file.tex>` reads a `.tex` file and builds the same interface tree as a native `.lmi` file. Unicode stays the stored form. A `.tex` file is an input format only. On success the command writes nothing and exits with status 0. On failure it writes a located error and exits with status 1.

The importer reads `$...$`, `\[...\]`, and these environments, each with an optional `\label{...}`:

- `\begin{definition}...\end{definition}` becomes a module, `struct`, `enum`, `fn`, or `notation` declaration
- `\begin{axiom}...\end{axiom}` becomes an `axiom`
- `\begin{lemma}...\end{lemma}` and `\begin{theorem}...\end{theorem}` become the same proof obligation, an `invariant`

An `axiom`, `lemma`, or `theorem` takes its name from `\label`. The importer unescapes `\_` in that label. A spec label must be the same kind of identifier a native spec allows: it starts with a letter or `_`, continues with letters, digits, or `_`, and is not a reserved word. An empty label, or a label such as `a{b`, `a$b`, or `a%b`, is a located error. A definition label, when present, must match the declaration name, or `notation:` plus the symbol. `\mathit{...}` followed by `(` is a call. The same form without `(` is a name. Notation symbols come from the `SYMBOL_LATEX` table in `symbols.py`. `\mathbin`, `\mathop`, and `\mathord` give the arity. Inline math ends at an unescaped `$`. An escaped `\$` stays inside the formula. Name and string escapes decode to the same characters the printer writes. An unescaped `%` starts a comment that runs to the end of the line and is ignored everywhere, including outside environments, inside math, and inside `\text{...}`. A declaration after `%` is never imported. An escaped `\%` stays a literal percent in a name, a label, or `\text{...}`. Inside `\text{...}`, a `%` comment also drops its newline and the next line's leading spaces, as TeX does, so those spaces do not enter the string. Text outside math and these environments is ignored when it contains no command. The importer first finds every `definition`, `axiom`, `lemma`, and `theorem` environment. Inline `$...$` and display `\[...\]` math is treated as prose only in the segments between those environments. Matched prose math is ignored, so a paper can keep its surrounding formulas. Macros inside ignored prose math are discarded; they are never expanded or read. Only the four environments are parsed strictly. Unmatched prose math, prose math that would cross an environment boundary, and prose math that contains `\begin{...}` or `\end{...}` of those four environments are located errors. Only math inside those four environments becomes a Lemma declaration. Display math ends at `\]` outside `\text{...}`. A `]` inside `\text{...}` does not close display math. A raw `\]` inside `\text{...}` is a located error, because `\` starts an escape. Write a backslash as `\textbackslash{}`, so `\text{end \textbackslash{}] here}` keeps the `]` inside the string and display math still ends at the later `\]`. A definition that is not one of the forms above is a located error.

The accepted subset is one grammar. It is exactly what `lemma latex` prints, plus the input escapes from the table above, plus the spacing and sizing commands listed in the grammar:

```
file        ::= item*
item        ::= environment | ignored
ignored     ::= comment | prose-math | any text that contains no command
prose-math  ::= "$" prose-formula "$" | "\[" prose-formula "\]"
comment     ::= "%" then any text up to the end of the line
environment ::= "\begin{" env "}" label? math "\end{" env "}"
env         ::= "definition" | "axiom" | "lemma" | "theorem"
label       ::= "\label{" label-text "}"
math        ::= "$" formula "$" | "\[" formula "\]"
formula     ::= module | struct | enum | func | notation | spec
module      ::= "\mathrm{module}" spacing "\mathtt{" name "}"
struct      ::= "\mathrm{struct}" spacing "\mathit{" name "}" spacing "(" fields ")"
enum        ::= "\mathrm{enum}" spacing "\mathit{" name "}" spacing "(" variants ")"
func        ::= "\mathit{" name "}" "(" params? ")" spacing "\to" type
notation    ::= arity-symbol spacing "\mapsto" spacing "\mathit{" name "}"
spec        ::= quant? expr
quant       ::= ("\forall" | "\exists") spacing params-q "." spacing
params-q    ::= q-param ("," spacing q-param)*
q-param     ::= "\mathit{" name "}" spacing ":" type
params      ::= param ("," spacing param)*
param       ::= "\mathit{" name "}" spacing ":" type
fields      ::= field ("," spacing field)*
field       ::= "\mathit{" name "}" spacing ":" type
variants    ::= "\mathit{" name "}" ("," spacing "\mathit{" name "}")*
type        ::= base-type | "[" base-type "]"
base-type   ::= "\mathtt{i32}" | "\mathtt{bool}" | "\mathtt{string}"
              | "\mathbb{N}" | "\Nat" | "\mathit{" name "}"
              | "\mathit{" name "}." "\mathit{" name "}"
expr        ::= iff
iff         ::= implies ("\iff" implies)*
implies     ::= or (("\Rightarrow" | "\implies") or)*
or          ::= and ("\lor" and)*
and         ::= cmp ("\land" cmp)*
cmp         ::= add (("=" | "\ne" | "<" | ">" | "\le" | "\ge") add)*
add         ::= mul (("+" | "-") mul)*
mul         ::= unary (("\cdot" | "/" | "\bmod" | infix) unary)*
infix       ::= "\mathbin{" symbol "}"
unary       ::= ("\neg" | "-") unary | prefix | postfix
prefix      ::= "\mathop{" symbol "}" spacing unary
postfix     ::= primary ("." "\mathit{" name "}" | "\{" lit-fields "\}" | "[" expr "]")*
primary     ::= ascii-digits | "\mathrm{true}" | "\mathrm{false}" | call | "\mathit{" name "}"
              | "\text{" text "}" | "(" expr ")" | "\left(" expr "\right)"
              | "[" elements? "]" | "\mathord{" symbol "}"
call        ::= "\mathit{" name "}" "(" args? ")"
              | "\mathit{" name "}." "\mathit{" name "}" "(" args? ")"
args        ::= expr ("," spacing expr)*
elements    ::= expr ("," spacing expr)*
lit-fields  ::= lit-field ("," spacing lit-field)*
lit-field   ::= "\mathit{" name "}" spacing ":" expr
arity-symbol ::= ("\mathbin" | "\mathop" | "\mathord") "{" symbol "}"
symbol      ::= one command from the SYMBOL_LATEX table
name        ::= identifier characters, with the printer escapes for
                "\", "{", "}", "$", "%", "&", "#", "_", "^", and "~"
spacing     ::= (" " | tab | newline | "~" | "\," | "\;" | "\quad")*
```

`\,`, `\;`, `\quad`, and `~` are dropped as whitespace. `\left(` and `\right)` parse as plain parentheses. `\implies` is the same operator as `\Rightarrow`. `\Nat` is the same type as `\mathbb{N}`. A slice type takes one pair of brackets, as `lemma latex` prints and the native parser reads. `[[\mathtt{i32}]]` is a located error. Slice-type brackets count toward the shared 256 nesting limit. Integer literals use ASCII digits `0` to `9` only. A digit such as `²` or `١` is a located error. `\mathit{f} (x)`, with a space before `(`, is still a call. Juxtaposition such as `f x`, `2x`, or `ab` is a located error. The importer does not treat it as application or multiplication.

Any other macro, or an unbalanced delimiter, is a located error at `file:line:col` in the `.tex` source. That includes an unsupported macro, `\def`, `\newcommand`, an unknown environment, and ambiguous juxtaposition. Inside a declaration, the importer never drops a command, a delimiter, or a formula silently. Outside the four environments, macros are not declaration syntax: a command in ordinary prose is still a located error, while every macro inside ignored prose math is discarded and never expanded.

The importer uses the same limits as the native parser. An integer literal whose value is outside the `i32` range reports `integer does not fit in i32` at the literal. The literal `2147483648` is in range only when a unary minus directly precedes it; whitespace between the minus and the literal is allowed. `-(2147483648)` is out of range. Nesting deeper than 256 reports `program is nested too deeply` at the construct that crossed the limit. Nesting counts parentheses, slice literals, calls, index brackets, struct literals, unary operators, quantifiers, and notation prefix forms. A flat chain of operators is parsed in a loop and does not add nesting.

```
./lemma load path/to/file.tex
```

## Build and run

The compiler needs Python 3 and a C compiler named `cc` or `gcc`.

```
./lemma build examples/hello.lm -o hello
./hello

./lemma build examples/calc.lm -o calc
./calc

./lemma latex examples/math.lmi
./lemma latex --json examples/math.lmi
./lemma load path/to/file.tex
./lemma fmt path/to/file.lmi
./lemma escapes path/to/file.lm
```

`./lemma build examples/bad.lm -o bad` stops with an error and writes no binary. `examples/bad.lm` assigns a boolean to an `i32`.

Run the tests with `python3 tests/test_lemma.py`. When Node is available, that suite also renders every example's `lemma latex --json` output, and every LaTeX fixture that `lemma latex` accepts, with KaTeX 0.19.4 in strict mode (`throwOnError: true`, `strict: 'error'`). The renderer reads the JSON list and renders each formula separately. Install KaTeX with `npm ci --ignore-scripts` in `tests/`. CI regenerates `src/lemma/latex_chars.py` with `node tests/gen_latex_chars.mjs` and fails if the file changes, then renders every table entry with the same strict KaTeX settings.

## Token dump

`./lemma tokens <file>` and `stage0/target/release/lemma0 tokens <file>` write one token per line to stdout. Each line has three tab-separated fields: kind, `line:col`, and lexeme. Line and column are 1-based. The kind is the canonical ASCII name (`&&`, `forall`, `->`, and so on). The lexeme is the source text as written: a Unicode operator keeps its original spelling, so `∀` dumps as kind `forall` with lexeme `∀`, and `\forall` dumps as kind `forall` with lexeme `\forall`. Empty lexemes stay empty. In a lexeme, `\`, tab, newline, and carriage return are written as `\\`, `\t`, `\n`, and `\r`.

Only ASCII space is whitespace. A trailing non-breaking space is a lexer error. Integer literals use ASCII digits `0`-`9`. A non-ASCII Unicode digit is a lexer error. A letter numeral such as `Ⅳ` is a lexer error at the start of a token. An unexpected character is reported with Python `repr` spelling, including invisible characters such as zero-width space. A path that cannot be read is reported as `cannot read <path>` after the same path normalisation in both commands.

A lexer error writes one line to stderr and exits with status 1:

```
<path>:<line>:<column>: error: <message>
```

`tests/diff_tokens.sh` checks that the two commands write byte-identical stdout and stderr for every `examples/*.lm`, `examples/*.lmi`, and `tests/fixtures/*` file, and for missing files addressed as `a//b/missing.lm`, `missing/`, `a/./missing.lm`, and `a\b\missing.lm`.

## Tree dump

`./lemma parse <file>` and `stage0/target/release/lemma0 parse <file>` write a stable tree dump to stdout. A `.lmi` file is parsed as an interface. Any other suffix is parsed as a source file. The two commands write byte-identical stdout and stderr.

Each dump line is `<depth><tab><text>`. Depth starts at 0 and rises by 1 for each child. The format uses no indent padding, so a flat chain stays linear in size. A source location is written `@<line>:<column>`. The path is the same relative normalised path the token dump uses. The first line is `0<tab>module <name> <path> @<line>:<column> name @<line>:<column>`. After that the dump lists, in this order:

- `use <name> @<line>:<column>` for each import
- `domain <name> @<line>:<column> name @<line>:<column>` for each finite domain, or `domain <name> may_be_empty @<line>:<column> name @<line>:<column>` when the declaration allows an empty domain
- `struct <name> @<line>:<column> name @<line>:<column>` with `field <name> <type> @<line>:<column> type @<line>:<column>` children
- `enum <name> @<line>:<column> name @<line>:<column>` with `variant <name> @<line>:<column>` children
- `fn <name> @<line>:<column> name @<line>:<column>` with `param <name> <type> @<line>:<column> type @<line>:<column>` children, then `ret <type> @<line>:<column>`, then `body` and the statements when the function has a body
- `notation <symbol> <target> @<line>:<column> target @<line>:<column>`
- `axiom <name> @<line>:<column> name @<line>:<column>` or `invariant <name> @<line>:<column> name @<line>:<column>`, then `quantifier forall` or `quantifier exists` when the spec has one, then `param` children, then `body` and the formula

A type is written as `i32`, `[]T`, `Mod.T`, `[]Mod.T`, or `Nat`. Checking later fills `ty` and `enum_variant`; those fields are omitted.

Statements end with the statement location:

- `let <name> @<line>:<column>` with optional `type <type> @<line>:<column>` and `init` plus the initialiser
- `assign <name> @<line>:<column>` with the expression
- `return @<line>:<column>` with the expression
- `if @<line>:<column>` with `cond`, `then`, and optional `else`
- `while @<line>:<column>` with `cond` and `body`
- `forever @<line>:<column>` with `body`
- `escape "reason" @<line>:<column>` with `body`
- `expr @<line>:<column>` with the expression

Expressions end with the node location:

- `int <n> @<line>:<column>`, with leading zeros removed
- `bool true @<line>:<column>` or `bool false @<line>:<column>`
- `string "..." @<line>:<column>` using the token-dump escapes, and `\"` for a quote
- `name <ident> @<line>:<column>`
- `unary <op> @<line>:<column>` with the operand, where `<op>` is `!` or `-`
- `binary <op> @<line>:<column>` with `left` and `right`, where `<op>` is the canonical ASCII operator
- `call <name> @<line>:<column>` or `call <module>.<name> @<line>:<column>` with `arg` children
- `field <name> @<line>:<column>` with the target as a child
- `structlit <name> @<line>:<column>` or `structlit <module>.<name> @<line>:<column>` with `field <name> @<line>:<column>` children
- `slicelit @<line>:<column>` with `elem` children
- `index @<line>:<column>` with `target` and `index` children
- `notation-atom <symbol> @<line>:<column>`
- `notation-prefix <symbol> @<line>:<column>` with the operand
- `notation-infix <symbol> @<line>:<column>` with `left` and `right`
- `fold <op> <name> @<line>:<column> name @<line>:<column>` with `domain` and `body`
- `range @<line>:<column>` with `start` and `end`
- `none @<line>:<column>`

The parser reads declared notation arities before it parses spec bodies. A 0-parameter target is an atom, 1 is prefix, and 2 is infix. The arity prescan walks the token list once. An integer literal whose value is outside the `i32` range reports `integer does not fit in i32` at the literal. The literal `2147483648` is in range only when a unary minus token directly precedes it; whitespace between the minus and the literal is allowed. `-(2147483648)` is out of range, because the parentheses sit between the minus and the literal. Nesting deeper than 256 reports `program is nested too deeply` at the token that crossed the limit. Nesting counts parentheses, slice literals, calls, index brackets, blocks, struct literals, unary operators, quantifiers, and notation prefix forms. A flat chain of operators is parsed in a loop and does not add nesting.

A lexer, parse, or notation error writes one line to stderr and exits with status 1:

```
<path>:<line>:<column>: error: <message>
```

For an interface file, after a successful parse, notation declarations are checked. An unsupported symbol reports `notation symbol <symbol> is not in the LaTeX allowlist` at the `notation` keyword. A target whose parameter count is not 0, 1, or 2 reports `notation <symbol> needs a target with 0, 1, or 2 parameters, found <n>` at the target name. Those messages, lines, and columns match `verify`.

`./lemma parse examples/hello.lm` prints:

```
0	module hello examples/hello.lm @1:1 name @1:8
1	fn main @3:1 name @3:4
2	ret i32 @3:14
2	body
3	expr @4:5
4	call print @4:5
5	arg
6	string "hello" @4:11
3	return @5:5
4	int 0 @5:12
```

`tests/diff_parse.sh` checks that the two parse commands write byte-identical stdout and stderr for every `examples/*.lm`, `examples/*.lmi`, and `tests/fixtures/*` file, including notation, `exists` and `Nat`, every ordered pair of builtin binary operators, associativity, nesting at the limit, `i32` bounds, and parse-error fixtures, plus generated 10,000-term chains in `.lm` and `.lmi` files, 5,000-digit literals, and 16,000 unclosed `fn a(` lines, and for the same missing-file paths as the token differential.

## Stage-0 status

The Rust Stage-0 compiler in `stage0/` has lexer and parser parity with the Python prototype. `lemma0 tokens` matches `lemma tokens`. `lemma0 parse` matches `lemma parse`. `lemma0 build` typechecks and emits C for the bench corpus. `python3 tests/test_lemma.py` checks that the Rust `SYMBOL_LATEX` table equals the Python table, both symbols and commands. `tests/ddc.sh` is the Diverse Double-Compiling check against the Python compiler.

```
cd stage0
cargo build --release
./target/release/lemma0 tokens ../examples/hello.lm
./target/release/lemma0 parse ../examples/hello.lm
```

## Implementation

The prototype compiler is written in Python. It parses the program, runs static checks, emits C, and calls the system C compiler. A Python frontend that emits C is the fastest way to a working compiler. Python keeps the parser and the checks easy to change. The C compiler produces the machine code. The Stage-0 seed is a separate Rust lexer and parser; see Stage-0 status above.

Parsing, checking, and lowering are separate. `src/lemma/check.py` defines `verify`. `verify` takes the parsed program and returns a list of errors. It typechecks the program, checks that each name is initialised before use, and checks that every `.lm` definition matches its `.lmi` signature. If `verify` returns any error, the build stops before it emits C and before it writes a binary. Each error names the file and the line. A later proof pass can sit beside `verify` and follow the same rule.

The C emitter encodes every Lemma name that is not made only of ASCII letters and digits. Each other character, including `_`, becomes `_u{hex}_` with lowercase hex. `α` becomes `_u3b1_`. The ASCII name `_u3b1_` becomes `_u5f_u3b1_u5f_`, so the two names cannot collide. `tests/fixtures/unicode_name.lm` uses both names.

## Open / future work

- `⋃`, which waits for set types
- Dropping an overflow check once a bound is proved
- Accumulator tuples beyond what `first` needs
- Linear types
- A CI escape-count check with signed approval
- A Rust `.tex` importer
- Formal proofs (Lean-style)
- Multi-chip targeting (CPU/GPU/TPU/peripherals)
- The security-by-default mandate for small communicating devices
- On-the-fly compilation
- Prompt-level interface
