module notation_prefix_infix

fn succ(n: i32) -> i32
fn add(a: i32, b: i32) -> i32

notation "⋆" => succ
notation "⊕" => add

axiom mix: ⋆ 1 ⊕ 1 == 3
