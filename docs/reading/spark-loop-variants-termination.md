# SPARK loop variants, decreases, and termination

Excerpted from the SPARK User's Guide.

- User's Guide: https://docs.adacore.com/spark2014-docs/html/ug/
- Loop variants: https://docs.adacore.com/spark2014-docs/html/ug/en/source/assertion_pragmas.html
- Termination and subprogram variants: https://docs.adacore.com/spark2014-docs/html/ug/en/source/subprogram_contracts.html
- License: GNU Free Documentation License, Version 1.1 or later
- License page: https://docs.adacore.com/spark2014-docs/html/ug/gfdl.html

Copyright (C) 2011-2026, AdaCore and Capgemini Engineering

Permission is granted to copy, distribute and/or modify this document under the terms of the GNU Free Documentation License, Version 1.1 or any later version published by the Free Software Foundation; with no Invariant Sections, with no Front-Cover Texts, and with no Back-Cover Texts. A copy of the license is included in the section entitled 'GNU Free Documentation License'.

These sections are the loop-variant, decreases, and termination material that informs Lemma issue 13.

## 5.6.4. Loop Variants

Specific to SPARK

Pragma `Loop_Variant` is a special kind of assertion used in loops. GNATprove checks that the given value progresses in some sense at each iteration of the loop. The value is associated to a direction, which can be either `Increases` or `Decreases` for numeric variants, or `Structural` for structural variants.

Numeric variants can take a discrete value or, in the case of the direction `Decreases`, a big natural (see `SPARK.Big_Integers`). At each iteration, a check is generated to ensure that the value progresses (decreases or increases) with respect to its value at the beginning of the loop. Because a discrete value is always bounded by its type in Ada, and a big natural is never negative, it cannot decrease (or increase) at each iteration an infinite number of times, thus one of two outcomes is possible:

1. the loop exits, or
2. a run-time error occurs.

Therefore, it is possible to prove the termination of loops in SPARK programs by proving both a loop variant for each plain-loop or while-loop (for-loops always terminate in Ada) and the absence of run-time errors.

For example, the while-loops in procedure `Terminating_Loops` compute the value of `X - X mod 3` (or equivalently `X / 3 * 3`) in variable `Y`:

```
 1procedure Terminating_Loops (X : Natural) with
 2  SPARK_Mode
 3is
 4   Y : Natural;
 5begin
 6   Y := 0;
 7   while X - Y >= 3 loop
 8      Y := Y + 3;
 9      pragma Loop_Variant (Increases => Y);
10   end loop;
11
12   Y := 0;
13   while X - Y >= 3 loop
14      Y := Y + 3;
15      pragma Loop_Variant (Decreases => X - Y);
16   end loop;
17end Terminating_Loops;

```

GNATprove is able to prove both loop variants, as well as absence of run-time errors in the subprogram, hence that loops terminate:

```
 info: initialization of "Y" proved
--> terminating_loops.adb:4:04

 info: overflow check proved
--> terminating_loops.adb:7:12

 info: overflow check proved
--> terminating_loops.adb:8:14

 info: loop variant proved
--> terminating_loops.adb:9:28

 info: overflow check proved
--> terminating_loops.adb:13:12

 info: overflow check proved
--> terminating_loops.adb:14:14

 info: loop variant proved
--> terminating_loops.adb:15:28

 info: overflow check proved
--> terminating_loops.adb:15:43

```

A numeric loop variant may be more complex than a single decreasing (or increasing) value, and be given instead by a list of either decreasing or increasing values (possibly a mix of both). In that case, the order of the list defines the lexicographic order of progress. See SPARK RM 5.5.3 for details.

The expression of a structural loop variant can be either a local borrower or a local observer (see Observing and Borrowing). A check is generated to ensure that, during each iteration of the loop, the object denoted by the variant is updated to designate a strict subcomponent of the structure it used to designate. Since, due to the Memory Ownership Policy of SPARK, the structure cannot contain cycles, it is enough to ensure that the loop cannot be executed an infinite number of times.

In the following example, we can verify that the `while` loop in the `Set_All_To_Zero` procedure terminates by stating that the local borrower `X` used to traverse the linked list structurally decreases at each iteration:

```
 1package Terminating_Loops with
 2  SPARK_Mode
 3is
 4   type Cell;
 5   type List is access Cell;
 6   type Cell is record
 7      Value : Integer;
 8      Next  : List;
 9   end record;
10
11   procedure Set_All_To_Zero (L : List);
12
13end Terminating_Loops;

```

```
 1package body Terminating_Loops with
 2  SPARK_Mode
 3is
 4
 5   procedure Set_All_To_Zero (L : List) is
 6      X : access Cell := L;
 7   begin
 8      while X /= null loop
 9	 pragma Loop_Variant (Structural => X);
10	 X.Value := 0;
11	 X := X.Next;
12      end loop;
13   end Set_All_To_Zero;
14
15end Terminating_Loops;

```

Structural variants are subject to a number of restrictions. They cannot be combined with other variants, and are checked according to a mostly syntactic criterion. When these restrictions cannot be followed, structural variants can be systematically replaced by a decreasing numeric variant providing the depth (or size) of the data structure, like function `Length` in Subprogram Variant. Strictly speaking, structural variants are only required to define the function returning that metric.

The fact that, at each iteration, the variable `X` is updated to designate a strict subcomponent of the structure it used to designate can be verified by GNATprove:

```
 info: loop variant proved
--> terminating_loops.adb:9:10

 info: pointer dereference check proved
--> terminating_loops.adb:10:11

 info: pointer dereference check proved
--> terminating_loops.adb:11:16

```

Pragma `Loop_Variant` may appear anywhere a loop invariant appears. It is also possible to use multiple loop variants, which should be grouped together with loop invariants.

## 5.2.10. Contracts for Termination

Specific to SPARK

By default, GNATprove verifies termination of all functions and automatically instantiated lemmas (procedures annotated with `Automatic_Instantiation`). For procedures or entries, GNATprove does not attempt to verify termination and is only concerned with their partial correctness. This means that GNATprove only verifies that the contract of each procedure or entry holds whenever it terminates (i.e., returns or raises an exception). It is still possible that the subprogram does not terminate in some or all cases (it can for example loop forever or exit the whole program using `GNAT.OS_Lib.OS_Exit`).

The `Always_Terminates` GNAT specific aspect allows users to request that GNATprove also verifies that a procedure or entry terminates. It is the case for example of the procedures `OK_Terminating` and `Bad_Terminating` below. The aspect can also be used to provide a boolean condition like for the `Conditionally_Loop` procedure. If this condition is present, then the proof of termination is only attempted when the condition evaluates to True on subprogram entry. As an example, the procedure `Conditionally_Loop` might not terminate if its `Cond` parameter evaluates to True, and `Loop_Forever` never needs to terminate (but it might):

```
 1package Possibly_Nonterminating with
 2  SPARK_Mode
 3is
 4
 5   procedure Loop_Forever with
 6     No_Return,
 7     Always_Terminates => False,
 8     Exceptional_Cases => (others => False);
 9
10   procedure Conditionally_Loop (Cond : Boolean) with
11     Always_Terminates => not Cond;
12
13   procedure OK_Terminating with
14     Always_Terminates;
15
16   procedure Bad_Terminating with
17     Always_Terminates;
18
19end Possibly_Nonterminating;

```

```
 1package body Possibly_Nonterminating with
 2  SPARK_Mode
 3is
 4   procedure Loop_Forever is
 5   begin
 6      loop
 7         null;
 8      end loop;
 9   end Loop_Forever;
10
11   procedure Conditionally_Loop (Cond : Boolean) is
12   begin
13      if Cond then
14         Loop_Forever;
15      end if;
16   end Conditionally_Loop;
17
18   procedure Ok_Terminating is
19   begin
20      Conditionally_Loop (False);
21   end Ok_Terminating;
22
23   procedure Bad_Terminating is
24   begin
25      Conditionally_Loop (True);
26   end Bad_Terminating;
27
28end Possibly_Nonterminating;

```

GNATprove verifies the termination of `OK_Terminating` and the conditional termination of `Conditionally_Loop` but a failed check is emitted for `Bad_Terminating` as it does not terminate.

```
 info: conditional call termination proved
--> possibly_nonterminating.adb:14:10

 info: conditional call termination proved
--> possibly_nonterminating.adb:20:07

 medium: call might not terminate
--> possibly_nonterminating.adb:25:07
   25 |          Conditionally_Loop (True);
      |          ^~~~~~~~~~~~~~~~~~~~~~~~
      + reason for check: procedure "Bad_Terminating" has an Always_Terminates aspect

 info: aspect Always_Terminates on "OK_Terminating" has been proved, subprogram will terminate
--> possibly_nonterminating.ads:13:14

 info: aspect Always_Terminates on "Bad_Terminating" has been proved, subprogram will terminate
--> possibly_nonterminating.ads:16:14

```

A package can also be annotated with the `Always_Terminates` aspect. It does not apply to the elaboration of the package, which should always terminate in SPARK, but serves as a default for all the procedures located inside: unless specified otherwise, a procedure declared inside a package annotated with `Always_Terminates` should always terminate.

## 5.2.11. Subprogram Variant

Specific to SPARK

To ensure termination of recursive subprograms, it is possible to annotate them using the aspect `Subprogram_Variant`. This aspect provides a value which should progress in some sense between the beginning of the subprogram and each recursive call. The value is associated to a direction, which can be either `Increases` or `Decreases` for numeric variants, or `Structural` for structural variants.

Numeric variants can take a discrete value or, in the case of the direction `Decreases`, a big natural (see `Ada.Numerics.Big_Integers`). On every recursive call, a check is generated to ensure that the value progresses (decreases or increases) with respect to its value at the beginning of the subprogram. Since a discrete value is necessarily bounded by its Ada type, and a big natural is always greater than 0, it is enough to ensure that there will be no infinite chain of recursive calls.

In the following example, we can verify that the `Fibonacci` function terminates stating that its parameter `N` decreases at each recursive call:

```
 1with SPARK.Big_Integers; use SPARK.Big_Integers;
 2
 3package Recursive_Subprograms with SPARK_Mode is
 4
 5   function Fibonacci (N : Big_Natural) return Big_Natural is
 6     (if N = 0 then 0
 7      elsif N = 1 then 1
 8      else Fibonacci (N - 1) + Fibonacci (N - 2))
 9   with Subprogram_Variant => (Decreases => N);
10end Recursive_Subprograms;

```

GNATprove generates one verification condition per recursive call to make sure that the value given for `N` is smaller than the value of `N` on entry of `Fibonacci`:

```
 info: implicit aspect Always_Terminates on "Fibonacci" has been proved, subprogram will terminate
--> recursive_subprograms.ads:5:13

 info: predicate check proved
--> recursive_subprograms.ads:6:10

 info: predicate check proved
--> recursive_subprograms.ads:6:14

 info: predicate check proved
--> recursive_subprograms.ads:6:21

 info: predicate check proved
--> recursive_subprograms.ads:7:13

 info: predicate check proved
--> recursive_subprograms.ads:7:17

 info: predicate check proved
--> recursive_subprograms.ads:7:24

 info: subprogram variant proved
--> recursive_subprograms.ads:8:12

 info: predicate check proved
--> recursive_subprograms.ads:8:12

 info: predicate check proved
--> recursive_subprograms.ads:8:23

 info: predicate check proved
--> recursive_subprograms.ads:8:25

 info: predicate check proved
--> recursive_subprograms.ads:8:27

 info: predicate check proved
--> recursive_subprograms.ads:8:30

 info: subprogram variant proved
--> recursive_subprograms.ads:8:32

 info: predicate check proved
--> recursive_subprograms.ads:8:32

 info: predicate check proved
--> recursive_subprograms.ads:8:43

 info: predicate check proved
--> recursive_subprograms.ads:8:45

 info: predicate check proved
--> recursive_subprograms.ads:8:47

 info: range check proved
--> recursive_subprograms.ads:9:45

```

It is possible to give more than one numeric value in a subprogram variant. In this case, values are checked in the order in which they appear. If a value progresses (increases or decreases as specified) then it is enough to ensure the progression of the whole variant and the subsequent values are not considered. In the same way, if a value annotated with `Increases` actually decreases strictly (or the other way around) then the evaluation terminates and the verification of the variant fails. It is only if the values of all the preceding expressions have been found to be preserved that the subsequent value is considered. The function `Max` computes the index of the maximal value in a slice of an array. At each recursive call, it shifts the bound containing the smallest value:

```
 1package Recursive_Subprograms.Multiple with SPARK_Mode is
 2   type Nat_Array is array (Positive range <>) of Natural;
 3
 4   function Max (A : Nat_Array; F, L : Positive) return Positive is
 5     (if F = L then F
 6      elsif A (F) > A (L) then Max (A, F, L - 1)
 7      else Max (A, F + 1, L))
 8   with Pre  => L in A'Range and F in A'Range and F <= L,
 9        Post => Max'Result in F .. L
10         and then (for all I in F .. L => A (I) <= A (Max'Result)),
11        Subprogram_Variant => (Increases => F, Decreases => L);
12end Recursive_Subprograms.Multiple;

```

The variant specifies that, for each recursive call, either `F` increases, or `F` stays the same and `L` decreases. The order is not important here, as `L` and `F` are never modified at the same time. This variant can be verified by GNATprove.

```
 info: implicit aspect Always_Terminates on "Max" has been proved, subprogram will terminate
--> recursive_subprograms-multiple.ads:4:13

 info: index check proved
--> recursive_subprograms-multiple.ads:6:16

 info: index check proved
--> recursive_subprograms-multiple.ads:6:24

 info: precondition proved
--> recursive_subprograms-multiple.ads:6:32

 info: subprogram variant proved
--> recursive_subprograms-multiple.ads:6:32

 info: range check proved
--> recursive_subprograms-multiple.ads:6:45

 info: precondition proved
--> recursive_subprograms-multiple.ads:7:12

 info: subprogram variant proved
--> recursive_subprograms-multiple.ads:7:12

 info: overflow check proved
--> recursive_subprograms-multiple.ads:7:22

 info: postcondition proved
--> recursive_subprograms-multiple.ads:9:17

 info: index check proved
--> recursive_subprograms-multiple.ads:10:46

 info: index check proved
--> recursive_subprograms-multiple.ads:10:58

```

Structural variants are generally used on recursive data-structures. The value associated to such a variant is necessarily a formal parameter of the subprogram. On every recursive call, a check is generated to ensure that the actual parameter denoted by the variant designates a strict subcomponent of the formal parameter denoted by the variant at the beginning of the call. Since, due to the Memory Ownership Policy of SPARK, the data-structures cannot contain cycles, it is enough to ensure that there will be no infinite chain of recursive calls.

In the following example, we can verify that the `Length` function on singly-linked lists terminates stating that the structure designated by its parameter `L` structurally decreases between two recursive calls:

```
 1with Ada.Numerics.Big_Numbers.Big_Integers;
 2use  Ada.Numerics.Big_Numbers.Big_Integers;
 3
 4package Recursive_Subprograms with SPARK_Mode is
 5   type Cell;
 6   type List is access Cell;
 7   type Cell is record
 8      Value : Integer;
 9      Next  : List;
10   end record;
11
12   function Length (L : List) return Big_Natural is
13     (if L = null then Big_Natural'(0) else Length (L.Next) + 1)
14   with Subprogram_Variant => (Structural => L);
15end Recursive_Subprograms;

```

The fact that the actual parameter for `L` on the recursive call designates a strict subcomponent of the structure designated by formal parameter `L` can be verified by GNATprove:

```
 info: implicit aspect Always_Terminates on "Length" has been proved, subprogram will terminate
--> recursive_subprograms.ads:12:13

 info: predicate check proved
--> recursive_subprograms.ads:13:37

 info: subprogram variant proved
--> recursive_subprograms.ads:13:45

 info: predicate check proved
--> recursive_subprograms.ads:13:45

 info: pointer dereference check proved
--> recursive_subprograms.ads:13:54

 info: predicate check proved
--> recursive_subprograms.ads:13:61

 info: predicate check proved
--> recursive_subprograms.ads:13:63

```

Structural variants are subject to a number of restrictions. They cannot be combined with other variants, and are checked according to a mostly syntactic criterion. When these restrictions cannot be followed, structural variants can be systematically replaced by a decreasing numeric variant providing the depth (or size) of the data structure, like function `Length` above. Strictly speaking, structural variants are only required to define the function returning that metric.

To verify the termination of mutually recursive subprograms, all subprograms should be annotated with compatible variants. We say that two variants are compatible if they have the same number of expressions, and matching values in the list have the same direction and the same base type. For example, the variants of `Is_Even` and `Is_Odd` are compatible, because both are of type `Integer` and both decrease.

```
 1package Recursive_Subprograms.Mutually with SPARK_Mode is
 2   function Is_Odd (X : Natural) return Boolean with
 3     Subprogram_Variant => (Decreases => X);
 4   function Is_Even (X : Natural) return Boolean with
 5     Subprogram_Variant => (Decreases => X);
 6
 7   function Is_Odd (X : Natural) return Boolean is
 8     (if X = 0 then False else not Is_Even (X - 1));
 9   function Is_Even (X : Natural) return Boolean is
10     (if X = 0 then True else not Is_Odd (X - 1));
11end Recursive_Subprograms.Mutually;

```

GNATprove introduces a check to make sure that the variant progresses at each mutually recursive call.

```
 info: implicit aspect Always_Terminates on "Is_Odd" has been proved, subprogram will terminate
--> recursive_subprograms-mutually.ads:2:13

 info: implicit aspect Always_Terminates on "Is_Even" has been proved, subprogram will terminate
--> recursive_subprograms-mutually.ads:4:13

 info: subprogram variant proved
--> recursive_subprograms-mutually.ads:8:36

 info: range check proved
--> recursive_subprograms-mutually.ads:8:47

 info: subprogram variant proved
--> recursive_subprograms-mutually.ads:10:35

 info: range check proved
--> recursive_subprograms-mutually.ads:10:45

```

