module ebpf_style

domain Func may_be_empty
domain Loop may_be_empty
domain Helper may_be_empty

fn bounded(loop: Loop) -> Bool
fn stack(f: Func) -> Nat
fn chain(f: Func) -> Nat
fn indirect(f: Func) -> Bool
fn reach(a: Func, b: Func) -> Bool
fn allowed(h: Helper) -> Bool

invariant loops: forall loop: Loop. bounded(loop)
invariant stack: forall f: Func. stack(f) <= 2048
invariant chain: forall f: Func. chain(f) <= 4
invariant no_indirect: forall f: Func. !indirect(f)
invariant no_recursion: forall f: Func. !reach(f, f)
invariant helpers: forall h: Helper. allowed(h)
