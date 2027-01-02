module ffi

domain Export may_be_empty
domain Call may_be_empty
domain Global may_be_empty
domain Enum may_be_empty
domain Abi may_be_empty

fn export_prefixed(e: Export) -> Bool
fn nodiscard(e: Export) -> Bool
fn status_checked(c: Call) -> Bool
fn immutable_global(g: Global) -> Bool
fn enum_append_only(e: Enum) -> Bool
fn abi_changed(a: Abi) -> Bool
fn abi_bumped(a: Abi) -> Bool

invariant export_prefix: forall e: Export. export_prefixed(e)
invariant nodiscard: forall e: Export. nodiscard(e)
invariant status_checked: forall c: Call. status_checked(c)
invariant no_mutable_global: forall g: Global. immutable_global(g)
invariant enum_append_only: forall e: Enum. enum_append_only(e)
invariant abi_bump: forall a: Abi. !abi_changed(a) || abi_bumped(a)
