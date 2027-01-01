Feature: Lemma CLI first-use surface

  Scenario: Build and run a valid Lemma program
    Given source file "examples/hello.lm"
    When I run lemma build on "examples/hello.lm" to "hello_bin"
    Then the exit code is 0
    And the binary "hello_bin" exists
    When I run the built binary "hello_bin"
    Then the exit code is 0
    And stdout equals "hello\n"

  Scenario: Build with --emit-c writes generated C source
    Given source file "examples/hello.lm"
    When I run lemma build on "examples/hello.lm" to "hello_emit_bin" with emit-c "hello_emit.c"
    Then the exit code is 0
    And the file "hello_emit.c" exists
    And the file "hello_emit.c" contains "#include <stdio.h>"
    And the file "hello_emit.c" contains "int main(void)"
    And the binary "hello_emit_bin" exists

  Scenario: Verify seam inside build refuses an ill-typed program
    Given source file "examples/bad.lm"
    When I run lemma build on "examples/bad.lm" to "bad_bin"
    Then the exit code is 1
    And stderr contains "expected i32, found bool"
    And stderr contains no Python traceback
    And the binary "bad_bin" does not exist

  Scenario: Standalone verify subcommand reports usage without a traceback
    When I run lemma with args "verify examples/hello.lm"
    Then the exit code is nonzero
    And stderr contains "usage: lemma"
    And stderr contains no Python traceback

  Scenario: Run passing Lemma tests with lemma test
    Given source file "tests/lm/pass.lm"
    When I run lemma with args "test tests/lm/pass.lm"
    Then the exit code is 0
    And stdout contains "pass  tests/lm/pass.lm::test_add"
    And stdout contains "2 tests, 2 passed, 0 failed"

  Scenario: Filter Lemma tests with --filter
    Given source file "tests/lm/pass.lm"
    When I run lemma with args "test tests/lm/pass.lm --filter test_add"
    Then the exit code is 0
    And stdout contains "test_add"
    And stdout does not contain "test_true"
    And stdout contains "1 test, 1 passed, 0 failed"

  Scenario: Failing Lemma test exits nonzero
    Given source file "tests/lm/fail.lm"
    When I run lemma with args "test tests/lm/fail.lm"
    Then the exit code is nonzero
    And stdout contains "fail  tests/lm/fail.lm::test_false"

  Scenario: Check contract holds over valid facts
    Given source file "contracts/examples/lines.lmi"
    When I run lemma with args "check-contract contracts/examples/lines.lmi --facts contracts/examples/lines.facts.json"
    Then the exit code is 0
    And stdout equals "holds over facts\n"

  Scenario: Check contract refuses missing facts
    Given contract "missing_fact.lmi" with facts "missing_fact.facts.json" missing fact "lines"
    When I run lemma check-contract on "missing_fact.lmi" and "missing_fact.facts.json"
    Then the exit code is 2
    And stderr contains "missing fact lines"
    And stdout does not contain "holds over facts"

  Scenario: Check binary accepts a compiled Lemma corpus binary
    Given source file "bench/corpus/hello.lm"
    When I run lemma build on "bench/corpus/hello.lm" to "corpus_hello_bin"
    Then the exit code is 0
    When I run lemma check-bin on "corpus_hello_bin"
    Then the exit code is 0
    And stdout equals ""

  Scenario: Check binary refuses a missing file cleanly
    When I run lemma check-bin on "no_such_binary"
    Then the exit code is 1
    And stderr contains "binary not found"
    And stderr contains no Python traceback

  Scenario: Zero-state empty argv prints usage without a traceback
    When I run lemma with empty argv
    Then the exit code is nonzero
    And stderr contains "usage: lemma"
    And stderr contains "build"
    And stderr contains no Python traceback

  Scenario: Zero-state missing source file prints a diagnostic without a traceback
    When I run lemma build on "does_not_exist_999.lm" to "missing_out_bin"
    Then the exit code is 1
    And stderr contains "cannot read"
    And stderr contains no Python traceback
    And the binary "missing_out_bin" does not exist
