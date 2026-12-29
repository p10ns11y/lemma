# Migrating `while`

`while` is no longer part of the language. `verify` rejects every `while` and points here.

Use one of these two forms instead.

## Bounded fold

When the iteration is a finite range or a slice, write a big operator:

```
return ∑ i ∈ 0..n, body
return ∑ x ∈ xs, body
```

`∏`, `∀`, `∃`, `max`, `min`, and `first` use the same shape. Each one is a left fold in a fixed order.

## Measured recursion

When the loop carries state that is not a fold, write a recursive function with a `decreases` measure:

```
fn count(n: i32, acc: i32) -> i32
    decreases n
    if n <= 0
        return acc
    return count(n - 1, acc + 1)
```

`verify` requires `decreases` on every recursive function. The C backend checks that the measure is non-negative and strictly smaller on every call inside a recursive cycle.

`forever` is not a replacement for `while`. It is allowed only in `main` of the entry module.
