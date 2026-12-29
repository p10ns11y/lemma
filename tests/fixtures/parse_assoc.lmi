module parse_assoc

fn oplus(a: i32, b: i32) -> i32

notation "⊕" => oplus

axiom assoc: 1 ⊕ 2 ⊕ 3 == 6
