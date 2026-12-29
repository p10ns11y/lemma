module notation_adjacent

fn zero() -> i32
fn add(a: i32, b: i32) -> i32

notation "◇" => zero
notation "⊕" => add

axiom mix: ◇ ⊕ ◇ == 0
