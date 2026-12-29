# Fully Countering Trusting Trust through Diverse Double-Compiling

David A. Wheeler, PhD dissertation, George Mason University, 2009.

Canonical sources:
- Dissertation home: https://dwheeler.com/trusting-trust/dissertation/
- PDF: https://dwheeler.com/trusting-trust/dissertation/wheeler-trusting-trust-ddc.pdf
- HTML: https://dwheeler.com/trusting-trust/dissertation/html/wheeler-trusting-trust-ddc.html

License: Creative Commons Attribution-Share Alike 3.0 United States, or GNU Free Documentation License 1.2 or later, or GNU GPL version 2 or later.

This file keeps the copyright notice, the abstract, and chapter 4, the informal description of Diverse Double-Compiling. The full dissertation is about 1.9 MB and is linked above.

Copyright © 2009 David A. Wheeler

You may use and redistribute this work under the Creative Commons Attribution-Share Alike (CC-BY-SA) 3.0 United States License. You are free to Share (to copy, distribute, display, and perform the work) and to Remix (to make derivative works), under the following conditions: (1) Attribution. You must attribute the work in the manner specified by the author or licensor (but not in any way that suggests that they endorse you or your use of the work). (2) Share Alike. If you alter, transform, or build upon this work, you may distribute the resulting work only under the same, similar or a compatible license.

Alternatively, permission is also granted to copy, distribute and/or modify this document under the terms of the GNU Free Documentation License, Version 1.2 or any later version published by the Free Software Foundation.

As a third alternative, permission is also granted to copy, distribute and/or modify this document under the terms of the GNU General Public License (GPL) version 2 or any later version published by the Free Software Foundation.

# Abstract

Fully Countering Trusting Trust through Diverse Double-Compiling David A. Wheeler, PhD George Mason University, 2009 Dissertation Directors: Dr. Daniel A. Menascé and Dr. Ravi Sandhu 

An Air Force evaluation of Multics, and Ken Thompson’s Turing award lecture (“Reflections on Trusting Trust”), showed that compilers can be subverted to insert malicious Trojan horses into critical software, including themselves. If this “trusting trust” attack goes undetected, even complete analysis of a system’s source code will not find the malicious code that is running. Previously-known countermeasures have been grossly inadequate. If this attack cannot be countered, attackers can quietly subvert entire classes of computer systems, gaining complete control over financial, infrastructure, military, and/or business systems worldwide. This dissertation’s thesis is that the trusting trust attack can be detected and effectively countered using the “Diverse Double-Compiling” (DDC) technique, as demonstrated by (1) a formal proof that DDC can determine if source code and generated executable code correspond, (2) a demonstration of DDC with four compilers (a small C compiler, a small Lisp compiler, a small maliciously corrupted Lisp compiler, and a large industrial-strength C compiler, GCC), and (3) a description of approaches for applying DDC in various real-world scenarios. In the DDC technique, source code is compiled twice: the source code of the compiler’s parent is compiled using a trusted compiler, and then the putative compiler source code is compiled using the result of the first compilation. If the DDC result is bit-for-bit identical with the original compiler-under-test’s executable, and certain other assumptions hold, then the compiler-under-test’s executable corresponds with its putative source code.

# 4 Informal description of Diverse Double-Compiling (DDC)

The idea of diverse double-compiling (DDC) was first created and posted by Henry Spencer in 1998 [Spencer1998] in a very short posting. It was inspired by McKeeman et al’s exercise for detecting compiler defects [McKeeman1970] [Spencer2005]. Since this time, this idea has been posted in several places, typically with very short descriptions [Mohring2004] [Libra2004] [Buck2004]. This chapter describes the graphical notation for describing DDC that is used in this dissertation. This is followed by a brief informal description of DDC, an informal discussion of its assumptions, a clarification that DDC does not require that arbitrary different compilers produce the same executable output given the same input, and a discussion of a common special case: Self-parenting compilers. This chapter closes by answering some questions, including: Why not always use the trusted compiler, and why is this different from N-version programming?

## 4.1 Terminology and notation

This dissertation focuses on compilers. For purposes of this dissertation, compilers execute in some environment, receiving as input source code as well as other input from the environment, and producing a result termed an executable. A compiler is, itself, an executable.

 Figure 1: Illustration of graphical notation

Figure 1 illustrates the notation used in this dissertation. A shaded box shows a compilation step, which executes a compiler (input from the top), processing source code (input from the left), and uses other input (input from the right), all to produce an executable (output exiting down). To distinguish the different steps, each compilation step will be given a unique name (shown here as “n”). Source code that is purported to be the source code for the executable Y is notated as sY. The result of a compilation step using compiler X, source code sY, other input I (e.g., run-time libraries, random number results, and thread schedule), and environment E is an executable, notated here as compile(sY, cX, I, E). Where the environment can be determined from context (e.g., it is all the same) that parameter is omitted; where that is true and any other input (if relevant) can be inferred, both are omitted yielding the notation compile(sY, cX). In some cases, this will be further abbreviated as c(sY, cX).

The widely-used “T diagram” (aka “Bratman”) notation is not used in this dissertation. T diagrams were originally created by Bratman [Bratman1961], and later greatly extended and formalized by Earley and Sturgis [Earley1970]. T diagrams can be very helpful when discussing certain kinds of bootstrapping approaches. However, they are not a universally perfect notation, and this dissertation intentionally uses a different notation because the weaknesses of T diagrams make DDC unnecessarily difficult to describe:

- T diagrams combining multiple compilation steps can be very confusing [Mogensen2007, 219]. This is a serious problem when representing DDC, since DDC is fundamentally about multiple compilation steps.
- T diagrams quickly grow in width when multiple steps are involved; since paper is usually taller than it is wide, this can make complex situations more difficult to represent on the printed page. Again, applying DDC involves multiple steps.
- T diagrams do not handle multiple sub-components well (e.g., a library embedded in a compiler). The notation can be “fudged” to do this (see [Early1970, 609]) but the resulting graphic is excessively complex. Again, compilation of real compilers using DDC often involves handling multiple sub-components, making this weakness more important.
- T diagrams create unnecessary clutter when applied to DDC. In a T diagram, every compiler source code and compiler executable, as well as their executions, are represented by a T. This creates unnecessary visual clutter, making it difficult to see what is executed and what is not.

Niklaus Wirth abandoned T diagrams in his 1996 book on compilers, without even mentioning them [Wirth1996], so clearly T diagrams are not absolutely required when discussing compiler bootstrapping. The notation of this dissertation uses a single, simple box for each execution of a compiler, instead of a trio of T shaped figures. As DDC application becomes complex, this simplification matters.

## 4.2 Informal description of DDC

In brief, to perform DDC, source code must be compiled twice. First, use a separate “trusted” compiler to compile the source code of the “parent” of the compiler-under-test. Then, run that resulting executable to compile the purported source code of the compiler-under-test. Then, check if the final result is exactly identical to the original compiler executable (e.g., bit-for-bit equality) using some trusted means. If it is, then the purported source code and executable of the compiler-under-test correspond, given some assumptions to be discussed later.

 Figure 2: Informal graphical representation of DDC

Figure 2 presents an informal, simplified graphical representation of DDC, along with the claimed origin of the compiler-under-test (this claimed original process can be re-executed as a check for self-regeneration). The dashed line labeled “compare” is a comparison for exact equality. This figure uses the following symbols:

- cA: Executable of the compiler-under-test, which may be corrupt (maliciously corrupted compilers are by definition corrupt).
- sA: Purported source code of compiler cA. Our goal is determine if cA and sA correspond.
- cP: Executable of the compiler that is purported to have generated cA (it is the purported “parent” of cA).
- sP: Purported source code of parent cP. Often a variant/older version of sA.
- cT: Executable of a “trusted” compiler, which must be able to compile sP.. The exact meaning of “trusted” will be explained later.
- 1, 2, o1, o2: Stage identifiers. Each stage executes a compiler.
- stage1, stage2: The outputs of the DDC stages. Stage1 is a function of cT and sP, and can be represented as c(sP, cT) where “c” means “compile”. Similarly, stage2 can be represented as c(sA, stage1) or c(sA, c(sP, cT)).

The right-hand-side shows the process that purportedly generated the compiler-under-test executable cA in the first place. The right-hand-side shows the DDC process. The process graphs are very similar, so it should not be surprising that the results should be identical. This dissertation formally proves this (given certain conditions) and demonstrates that this actually occurs with real-world compilers.

Before performing DDC itself, it is wise to perform a regeneration check, which checks to see if we can regenerate cA using exactly the same process that was supposedly used to create it originally8. Since cA was supposed to have been created this way in the first place, regeneration should produce the same result. In practice, the author has found that this is often not the case. For example, many organizations’ configuration control systems do not record all the information necessary to accurately regenerate a compiled executable, and the ability to perform regeneration is necessary for the DDC process. In such cases, regeneration acts like the control of an experiment; it detects when we do not have proper control over all the relevant inputs or environment. Corrupted compilers can also pass the regeneration test, so by itself the regeneration test is not sufficient to reliably detect corrupted compilers.

We then perform DDC by compiling twice. These two compilation steps are the origin of this technique’s name: we compile twice, the first time using a different (diverse) trusted compiler. All compilation stages (stage 1 and stage 2, as well as the regeneration test) could be performed on the same or on different environments. Libraries can be handled in DDC by considering them as part of the compiler (if they are executed in that stage) or part of the source code (if they are used as input data but not executed in that stage).

Note that the DDC technique uses a separate trusted compiler as a check on the compiler-under-test. The trusting trust attack assumes that all later generations of the compiler will be descendants of a corrupted compiler; using a completely different second compiler can invalidate this assumption. The trusted compiler and its environment may be malicious, as long as that does not impact their result during DDC, and they may be very slow.

The formalized DDC model, along with formalized assumptions and its proof, are presented in chapter 5.

## 4.3 Informal assumptions

All approaches have assumptions. These will be formally and completely stated later, but a brief statement of some key assumptions should help in understanding the approach:

- DDC must be performed only by trusted programs and processes, including a trusted compiler cT, trusted environment(s) to run DDC, a trusted comparer, and trusted processes and tools to acquire the compiler-under-test cA and the source code sP and sA.

In this dissertation, something is “trusted” if we have justified confidence that it does not have triggers and payloads that would affect the results of DDC. A trusted program or process may have triggers and payloads, as long as they do not affect the result. A trusted program or process may have defects, though as shown later, any defects that affect its result in DDC are likely to be detected. Methods to increase the level of confidence are discussed in chapter 6.
- Compiler cT must have the same semantics for the same constructs as required by sP. For example, a Java(TM) compiler cannot be used directly as cT if sP is written in the C language. If sP uses any nonstandard language extensions, or depends on a construct not defined by a published language specification, then cT must implement them in the way required by sP. Any defect in cT can also cause problems if it affects compiling sP (otherwise it is irrelevant for DDC).
- The compiler defined by sP should be deterministic given its inputs. That is, once compiled, and then executed multiple times given the same inputs, it should produce exactly the same outputs each time. If the compiler described by sP is non-deterministic, in some cases it could be handled by running the process multiple times, but it is often easier to control enough inputs to make the compiler deterministic. Note that the regeneration process is helpful in detecting undesired non-determinism.

DDC does not determine if the source code is free of malicious code; DDC can only show if source code corresponds to a given executable. If the goal is to show that the compiler cA is not malicious, then the source code (sA and sP) must also be reviewed to determine that the source code is not malicious. This is still an important change—it is typically far easier to review source code than to review executables. In some cases sA and sP are extremely similar; in such cases they can be simultaneously reviewed by reviewing one and then reviewing their differences. There is also an important special case—when sP= sA—that is described in section 4.5.

But first, we must clarify that DDC does not require something that is unlikely.

## 4.4 DDC does not require that different compilers produce identical executables

DDC does not require that arbitrary different compilers produce the same executable output, even given the same input. Indeed, this would be extremely unlikely for source code the size of typical compilers. Compiler executables cA, cP, and cT might even run on or generate code for different CPU architectures, making identical results extremely unlikely.

Instead, DDC runs a different executable; under certain conditions, this must produce the “same” result. This is perhaps best explained by example. Imagine two properly-working C compilers, both of which are given this source code to print the result of calculating 2+2:

```
  #include <stdio.h>
  main() {
    printf("%d\n", 2+2);
  }

```

The executables produced by the two compilers are almost certainly different, but running these two programs on their respective environments must produce the same result for this line (once converted into the same text encoding format). Obviously, this depends on them implementing the same language (for the purposes of the given Source).

The conditions where this occurs are defined more formally in chapter 5. In particular, see section 5.7.9, where this is examined in more detail.

## 4.5 Special case: Self-parenting compiler

An important special case is when sP= sA, that is, when the putative source code of the parent compiler is the same as the putative source code of the compiler-under-test. There are often good reasons for releasing executables generated this way. For example, a compiler typically includes many optimization operations; each new version of a compiler may add new or improved optimization operations. By releasing a self-parented compiler (a compiler generated by setting sP= sA and compiling twice), the supplier would release a compiler executable that uses the latest versions of those optimizations, giving the compiler itself maximum performance. Many existing compilers (including as GCC) use the compiler bootstrap test (essentially the self-regeneration check) to test themselves, so a compiler’s build and test process may already include an automated way to create a self-parenting compiler. Figure 3 shows how figure 2 simplifies in this case.

Because this is a common case, the older paper [Wheeler2005] only considered this case. In contrast, this dissertation considers the more general case, subsuming self-parenting as a special case.

 Figure 3: Informal graphical representation of DDC for self-regeneration case

Having a self-parenting compiler can simplify the application of DDC. As discussed in more detail below, DDC only shows that source code and executable correspond, so review of compiler source code is still required if the goal is to show that there is no malicious code in an executable. In the general case, both sA and sP must be reviewed. Since sA= sP in a self-parented compiler, reviewing both sA and sP can be done by reviewing just sA, simplifying the use of DDC. Also, when a compiler is its own parent, a simplified regeneration check may be used to detect many problems without performing the complete regeneration test. This test, which can be termed “self-regeneration”, simply uses cA to compile its putative source code sA; the regeneration is successful if the generated executable is the same as the original cA.

It is still useful to be able to handle the general case. Compiler cP need not be a radically different compiler; it might simply be an older version of cA, differ only in its use of different compilation flags, or differ only in that it embeds a different version of a library executable. Nevertheless, if cP and cA are different, the general form of DDC must be used. Also, it is possible to have a “loop” of compilers that mutually depend on each other for self-regeneration (e.g., a Java compiler written in C and a C compiler written in Java might be generated using each other). In this case, the more general form of DDC is needed to break the loop.

## 4.6 Why not always use the trusted compiler?

DDC uses a second “trusted” compiler cT, which is trusted in the sense that we have a justified confidence that cT does not have triggers or payloads that affect recompiling sP and sA (see section 4.3). We can now answer an obvious question: Why not always use the trusted compiler cT?

First, there are many reasons compiler cT might not be suitable for general use. For example, compiler cT may be slow, produce slow code, generate code for a different CPU architecture than desired, be costly, or have undesirable software license restrictions. It may lack many useful functions necessary for general-purpose use (in DDC, trusted compiler cT only needs to be able to compile sP). It is possible that the only purpose of the trusted compiler is to operate as a trusted checker for the more widely-used compiler, in fact, there are good reasons to do so. It is much easier to verify (and possibly formally prove) a simple compiler that has limited functionality and few optimizations; such compilers might not be suitable for general production use, but would be ideal as trusted compilers used to check production compilers. The trusted compiler could even be a “secret” compiler that is never publicly released (as source, executable, or a service); an attacker would find it extremely difficult to avoid detection by DDC if such a trusted compiler were used.

Second, using a different trusted compiler cT greatly increases the confidence that the compiler executable cA corresponds with source code sA. When a second compiler cT is used as part of DDC, an attacker must subvert multiple executables and executable-generation processes to perform the “trusting trust” attack without detection. It is true that the trusted compiler cT could be used as a “trusted bootstrap” compiler that would always be used to generate each new version of cA. This could be done even if cT is not suitable for general use. However, if we always generate updated versions of cA this way, and never use DDC, we have merely moved the trusting trust attack to a different location: We must now perfectly protect cT and the bootstrap process used to create each new version of cA. Should the protection of cT ever fail, an attacker might change cT into a maliciously corrupted compiler cT´, resulting in the potential corruption of future versions of cA. By using DDC with a different trusted compiler cT, cT is used as a separate check, requiring an attacker to subvert two different compilers and compiler-generation processes to avoid detection. Indeed, DDC could be performed multiple times using different compilers as cT and/or different environments, requiring an attacker to subvert all of the DDC processes to avoid detection. Using DDC with a different compiler cT greatly increases the confidence that cA exactly corresponds with sA; using DDC multiple times can increase that confidence still further.

## 4.7 Why is DDC different from N-version programming?

N-version programming “has been proposed as a method of incorporating fault tolerance into software. Multiple versions of a program (i.e., ‘N’) are prepared and executed in parallel. Their outputs are collected and examined by a voter, and, if they are not identical, it is assumed that the majority is correct. This method [assumes] that programs that have been developed independently will fail independently” [Knight1986].

John Knight and Nancy Leveson performed an experiment with N-version programming and showed that, in their experiment, “the assumption of independence of errors that is fundamental to some analyses of N-version programming does not hold” [Knight1986] [Knight1990]. Instead, they found that if one program has a failure when processing a particular input, there was an increased likelihood of failure (compared to random failure) for another program with the same input, given that both programs were written to the same specification. This is an important result. It is not hard to see why this might be true; for example, if certain areas of the specification are unusually complex, two different programmers might both fail to meet it. However, this result does not invalidate DDC, because the circumstances in DDC are very different from this and similar experiments.

In the Knight and Leveson work, N different programs were developed by different developers attempting to implement the same specification. In contrast, the purpose of applying DDC is to detect when two different compiler executables have been developed to implement different specifications, that is, when one program is written to attempt to compile source code accurately, while another program is written to produce corrupted results in certain cases. However:

- These changes are extremely unlikely to happen unintentionally (and in the same way) in both the trusted compiler and the original process used to create the compiler-under-test. Creating a corrupting compiler that is self-perpetuating and selectively corrupts other programs requires clever programming [Thompson1984] and significantly changes the compiler executable (for an example, see the differences shown in section A.5).
- These changes are extremely unlikely to happen intentionally in the trusted compiler and DDC process in general. This is by definition of the term “trusted”—we have justified confidence that the DDC process (including the trusted compiler) is unlikely to have triggers or payloads that affect DDC results.
- Since the kind of differences that motivate DDC are extremely unlikely to occur unintentionally or intentionally, the entire scenario is extremely unlikely.

Also, in the Knight and Leveson experiment, the issue was to determine if the different programs would produce identical results across all permitted inputs to the different programs. Their experiment simulated use of the N programs using one million test inputs, corresponding to about twenty years of operational use “if the program is executed once per second and unusual events occur every ten minutes”. In contrast, in DDC, there is only one relevant input: the source code pair sP and sA. Granted, these inputs will have a complex internal structure, but these are the only inputs that matter, as compared to the wide range of possible inputs a compiler might accept. Thus, in DDC we do not have the situation where there is a wide variety of potential test inputs; we have only one pair of inputs, and they are the only ones that matter.

There is a special case where the Knight and Leveson results do directly apply to DDC. This is when the original compiler and trusted compiler both fail to correctly compile the source code (sP and sA), and this failure happens to produce the same results. DDC will not detect that both compilers are performing incorrectly in the same way. The Knight and Leveson paper shows that such program failures are not completely statistically independent, and thus this kind of failure is somewhat more likely than an independence model would predict. However, there are several reasons to believe that this special case is rare for mature compilers. First, mature compilers typically pass a large test suite, reducing the risk of such defects. Second, compilers are usually part of their own test suite, reducing the likelihood that a compiler will fail to correctly compile itself. Third, section 7.1.3 demonstrates that even when a compiler fails to correctly compile itself, DDC may still detect it. But all of this is beside the point. Since the purpose of applying DDC is to detect intentional self-perpetuating attacks, and not to prove total correctness, this special case does not invalidate the use of DDC to detect and counter the “trusting trust” attack.

Thus, the Knight and Leveson results do not invalidate DDC for the purpose of detecting and countering the “trusting trust” attack.

## 4.8 DDC works with randomly-corrupting compilers

DDC works even if an ancestor of cA randomly corrupts its results. If the compiler-under-test was not corrupted, DDC will correctly report this; otherwise, DDC will expose the corruption.
