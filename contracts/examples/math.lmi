module math

fn add(a: i32, b: i32) -> i32
fn sub(a: i32, b: i32) -> i32

invariant add_zero: forall n: i32. add(n, 0) == n
invariant add_comm: forall a: i32. forall b: i32. add(a, b) == add(b, a)
