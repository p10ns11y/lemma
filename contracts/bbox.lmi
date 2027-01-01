module bbox

domain Element

fn x(e: Element) -> Nat
fn y(e: Element) -> Nat
fn w(e: Element) -> Nat
fn h(e: Element) -> Nat
fn parent(child: Element, ancestor: Element) -> Bool

invariant contained: forall c: Element. forall p: Element. !parent(c, p) || (x(c) >= x(p) && y(c) >= y(p) && x(c) + w(c) <= x(p) + w(p) && y(c) + h(c) <= y(p) + h(p))
invariant no_overlap: forall a: Element. forall b: Element. forall p: Element. a == b || !parent(a, p) || !parent(b, p) || w(a) == 0 || h(a) == 0 || w(b) == 0 || h(b) == 0 || x(a) + w(a) <= x(b) || x(b) + w(b) <= x(a) || y(a) + h(a) <= y(b) || y(b) + h(b) <= y(a)
