module parse_infix

fn add(a: i32, b: i32) -> i32

notation "⊕" => add

axiom bad: ⊕ 1 == 1
