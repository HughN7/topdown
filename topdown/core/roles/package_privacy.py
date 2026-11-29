"""Role PACKAGE_PRIVATE_BY_CONVENTION: languages whose `_name` module members are package-private.

The data is read by `llm06_debt.py` (LLM-06/dead-private), which skips these members until the
workspace pass can see sibling-module imports.
"""

from __future__ import annotations

# Languages whose leading-underscore module-level names are package-private by convention and may be
# imported by sibling modules. A single-file scan cannot see those imports.
PACKAGE_PRIVATE_BY_CONVENTION: frozenset[str] = frozenset({"python"})
