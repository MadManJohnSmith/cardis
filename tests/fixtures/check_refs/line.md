Rule `line`: `src/pkg/mod.py::helper` (L10) is within five lines of its
definition, `src/pkg/mod.py::helper` (L30) is not.

In `src/pkg/mod.py` the class `Box` (L18) is near its definition, the
constant `LIMIT = 3` (L1) too, but `size` (L40) is not; a call such as
`helper(1)` (L99) is not a definition and is not checked.

`port/src/lib.rs` (L2) is inside the file, `port/src/lib.rs` (L500) is not.
