"""Unit tests; git discovery is fenced at the temp dir (temp projects never see a parent repo)."""

import os
import tempfile

os.environ.setdefault("GIT_CEILING_DIRECTORIES", tempfile.gettempdir())
