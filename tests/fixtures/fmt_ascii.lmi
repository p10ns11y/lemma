module fmt_ascii

fn add(a: i32, b: i32) -> i32

axiom same: forall n: Nat. (n <= n) && !(n != 0) || (n >= 0) => (n == n)
