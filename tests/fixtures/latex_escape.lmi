module latex_escape

fn sum_x() -> i32
fn tag(s: string) -> bool
fn dollar() -> i32
fn caret() -> i32

notation "$" => dollar
notation "^" => caret

axiom tagged: tag("a^b~c")
axiom atoms: $ == $ && ^ == ^
