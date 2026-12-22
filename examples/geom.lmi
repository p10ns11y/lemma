module geom

struct Point
    x: i32
    y: i32

enum Quadrant
    Origin
    First
    Other

fn manhattan(p: Point) → i32
fn classify(p: Point) → Quadrant
fn sum_manhattan(pts: []Point) → i32

axiom manhattan_nonneg ≔ ∀ p: Point. manhattan(p) ≥ 0
invariant first_quadrant: ∀ p: Point. (classify(p) == Quadrant.First) ⇔ (p.x > 0 ∧ p.y > 0)
