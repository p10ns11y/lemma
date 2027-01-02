module quality

domain Func may_be_empty
domain Run

fn crap(f: Func) -> Nat
fn crap_limit(f: Func) -> Nat
fn mutation_score(r: Run) -> Nat
fn mutation_min(r: Run) -> Nat

invariant crap: forall f: Func. crap(f) <= crap_limit(f)
invariant mutation: forall r: Run. mutation_score(r) >= mutation_min(r)
