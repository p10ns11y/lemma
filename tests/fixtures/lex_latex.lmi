module lex_latex

axiom latex_ops: \forall x: i32. (x \le x) \land \neg (x \ne 0) \lor (x \ge 0) \Rightarrow (x \to x) \iff (x \coloneqq x)
axiom implies_ok: \implies true
