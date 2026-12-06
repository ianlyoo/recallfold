import io

import pytest

from recallfold import core, hook, store

pytestmark = pytest.mark.integration


def test_hook_moves_new_lines_into_the_store_and_is_idempotent(db, test_dsn, tmp_path):
    base = "# Core\n" + "".join(f"- standing fact {i}\n" for i in range(45))
    (tmp_path / "MEMORY.md").write_text(base)
    connect = lambda: store.connect(test_dsn)  # noqa: E731
    hook.stop(tmp_path, 50, {}, connect=connect, log=io.StringIO())
    grown = base + "".join(f"- release note {i}: trains leave Thursday\n" for i in range(10))
    (tmp_path / "MEMORY.md").write_text(grown)
    log = io.StringIO()
    assert hook.stop(tmp_path, 50, {}, connect=connect, log=log) is None
    after = (tmp_path / "MEMORY.md").read_text()
    assert core.line_count(after) <= 50 and "moved to recallfold" in after and "- standing fact 0\n" in after
    moved = store.search(db, "release note trains", limit=50)["items"]
    assert moved and all(i["kind"] == "core" for i in moved)
    before = len(moved)
    assert hook.stop(tmp_path, 50, {}, connect=connect, log=io.StringIO()) is None
    assert (tmp_path / "MEMORY.md").read_text() == after
    assert len(store.search(db, "release note trains", limit=50)["items"]) == before
