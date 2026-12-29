module notation_encoded

fn add(a: i32, b: i32) -> i32
fn pair(a: i32, b: i32) -> i32

notation "↯" => add
notation "⊕⋆" => pair

axiom encoded: 1 ↯ 2 == 0 && 1 ⊕⋆ 2 == 0
