module lines

domain Fn

fn lines(f: Fn) -> Nat
fn calls(a: Fn, b: Fn) -> Bool

invariant nonnegative: forall f: Fn. lines(f) >= 0
invariant linked: exists a: Fn. exists b: Fn. calls(a, b)
invariant covered: forall f: Fn. lines(f) >= 1 || exists g: Fn. calls(g, f)
