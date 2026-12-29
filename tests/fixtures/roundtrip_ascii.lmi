module roundtrip

fn add(a: i32, b: i32) -> i32
fn succ(n: i32) -> i32

notation "⊕" => add
notation "⋆" => succ

axiom plus_succ: forall n: Nat. (⋆ n ⊕ n) == add(succ(n), n)
invariant has_pred: exists n: Nat. succ(n) == 1
