module legible

domain Func may_be_empty
domain Loop may_be_empty
domain Symbol
domain Lit may_be_empty
domain Section
domain Switch may_be_empty
domain Macro may_be_empty
domain Header may_be_empty
domain Call may_be_empty
domain Type may_be_empty
domain Union may_be_empty
domain Decl may_be_empty
domain Expr may_be_empty
domain Ptr may_be_empty

fn lines(f: Func) -> Nat
fn depth(f: Func) -> Nat
fn has_goto(f: Func) -> Bool
fn calls(a: Func, b: Func) -> Bool
fn reach(a: Func, b: Func) -> Bool
fn prefixed(s: Symbol) -> Bool
fn hosted(s: Symbol) -> Bool
fn literal_ok(n: Lit) -> Bool
fn rank(s: Section) -> Nat
fn before(a: Section, b: Section) -> Bool
fn bounded(loop: Loop) -> Bool
fn params(f: Func) -> Nat
fn loop_lines(loop: Loop) -> Nat
fn complexity(f: Func) -> Nat
fn no_func_static(f: Func) -> Bool
fn switch_ok(s: Switch) -> Bool
fn deref_ok(e: Expr) -> Bool
fn fnptr_ok(e: Expr) -> Bool
fn fixed_width(t: Type) -> Bool
fn const_ptr(p: Ptr) -> Bool
fn union_tagged(u: Union) -> Bool
fn initialized(d: Decl) -> Bool
fn no_assign_cond(e: Expr) -> Bool
fn no_nested_ternary(e: Expr) -> Bool
fn macro_ok(m: Macro) -> Bool
fn header_ok(h: Header) -> Bool
fn status_checked(c: Call) -> Bool

invariant short: forall f: Func. lines(f) <= 40
invariant shallow: forall f: Func. depth(f) <= 2
invariant no_recursion: forall f: Func. !reach(f, f)
invariant no_goto: forall f: Func. !has_goto(f)
invariant prefixed: forall s: Symbol. prefixed(s) || hosted(s)
invariant literals: forall n: Lit. literal_ok(n)
invariant layout: forall a: Section. forall b: Section. !before(a, b) || rank(a) <= rank(b)
invariant loops: forall loop: Loop. bounded(loop)
invariant params: forall f: Func. params(f) <= 4
invariant loop_body: forall loop: Loop. loop_lines(loop) <= 10
invariant complexity: forall f: Func. complexity(f) <= 15
invariant no_func_static: forall f: Func. no_func_static(f)
invariant switches: forall s: Switch. switch_ok(s)
invariant deref: forall e: Expr. deref_ok(e)
invariant fnptr: forall e: Expr. fnptr_ok(e)
invariant fixed_width: forall t: Type. fixed_width(t)
invariant const_ptr: forall p: Ptr. const_ptr(p)
invariant union_tag: forall u: Union. union_tagged(u)
invariant initialized: forall d: Decl. initialized(d)
invariant no_assign_cond: forall e: Expr. no_assign_cond(e)
invariant no_nested_ternary: forall e: Expr. no_nested_ternary(e)
invariant macros: forall m: Macro. macro_ok(m)
invariant headers: forall h: Header. header_ok(h)
invariant status_checked: forall c: Call. status_checked(c)
