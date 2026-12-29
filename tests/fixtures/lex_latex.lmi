module lex_latex

axiom latex_ops: \forall x: \Nat. (\exists y: \Nat. x \le y) \land \neg (x \ne 0) \lor (x \ge 0) \Rightarrow (x \to x) \iff (x \coloneqq x)
axiom implies_nat: \implies \mathbb{N}
