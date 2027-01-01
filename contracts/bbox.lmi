module bbox

domain Element

fn x(e: Element) -> Nat
fn y(e: Element) -> Nat
fn w(e: Element) -> Nat
fn h(e: Element) -> Nat
fn parent(child: Element, up: Element) -> Bool
fn ancestor(child: Element, up: Element) -> Bool

invariant contained: forall c: Element. forall p: Element. !parent(c, p) || (x(c) >= x(p) && y(c) >= y(p) && x(c) + w(c) <= x(p) + w(p) && y(c) + h(c) <= y(p) + h(p))
invariant no_overlap: forall a: Element. forall b: Element. forall p: Element. a == b || !parent(a, p) || !parent(b, p) || w(a) == 0 || h(a) == 0 || w(b) == 0 || h(b) == 0 || x(a) + w(a) <= x(b) || x(b) + w(b) <= x(a) || y(a) + h(a) <= y(b) || y(b) + h(b) <= y(a)
invariant one_parent: forall c: Element. forall p: Element. forall q: Element. !parent(c, p) || !parent(c, q) || p == q
invariant no_self_parent: forall e: Element. !parent(e, e)
invariant no_cycle: forall e: Element. !ancestor(e, e)
