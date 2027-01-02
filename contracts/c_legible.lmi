module c_legible

domain Func may_be_empty
domain Loop may_be_empty
domain Symbol
domain Lit may_be_empty
domain Section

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
fn stack(f: Func) -> Nat
fn chain(f: Func) -> Nat
fn indirect(f: Func) -> Bool

invariant short: forall f: Func. lines(f) <= 40
invariant shallow: forall f: Func. depth(f) <= 2
invariant no_recursion: forall f: Func. !reach(f, f)
invariant no_goto: forall f: Func. !has_goto(f)
invariant prefixed: forall s: Symbol. prefixed(s) || hosted(s)
invariant literals: forall n: Lit. literal_ok(n)
invariant layout: forall a: Section. forall b: Section. !before(a, b) || rank(a) <= rank(b)
invariant loops: forall loop: Loop. bounded(loop)
invariant stack: forall f: Func. stack(f) <= 2048
invariant chain: forall f: Func. chain(f) <= 4
invariant no_indirect: forall f: Func. !indirect(f)
