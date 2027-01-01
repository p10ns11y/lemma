module flow

domain State
domain Event may_be_empty

fn initial(s: State) -> Bool
fn final(s: State) -> Bool
fn edge(a: State, b: State) -> Bool
fn on(a: State, e: Event, b: State) -> Bool
fn unknown_target(s: State, e: Event) -> Bool
fn reach(a: State, b: State) -> Bool

invariant reachable: forall s: State. exists i: State. initial(i) && reach(i, s)
invariant outgoing: forall s: State. final(s) || exists t: State. edge(s, t)
invariant known_target: forall s: State. forall e: Event. !unknown_target(s, e)
invariant reaches_final: forall s: State. exists f: State. final(f) && reach(s, f)
