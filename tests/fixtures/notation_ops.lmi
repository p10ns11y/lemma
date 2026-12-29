module notation_ops

fn times(a: i32, b: i32) -> i32

notation "⊗" => times

axiom scaled: 2 ⊗ 3 == 6
