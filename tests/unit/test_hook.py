import io
import json

from recallfold import hook

AWS = "AKIA" + "Z" * 16


def test_secret_line_blocks_twice_then_passes(tmp_path):
    (tmp_path / "MEMORY.md").write_text(f"# Core\n- deploy key {AWS}\n")
    log = io.StringIO()
    first = hook.stop(tmp_path, 50, {"session_id": "u1"}, log=log)
    assert first["decision"] == "block" and "MEMORY.md:2 (aws_access_key)" in first["reason"]
    assert AWS not in json.dumps(first)
    second = hook.stop(tmp_path, 50, {"session_id": "u1", "stop_hook_active": True}, log=log)
    assert "block 2 of 2" in second["reason"]
    assert hook.stop(tmp_path, 50, {"session_id": "u1", "stop_hook_active": True}, log=log) is None
    assert "after 2 blocks" in log.getvalue()


def test_outage_leaves_the_file_and_never_blocks(tmp_path):
    text = "# Core\n" + "".join(f"- fact {i}\n" for i in range(60))
    (tmp_path / "MEMORY.md").write_text(text)

    def down():
        raise OSError("connection refused")
    log = io.StringIO()
    assert hook.stop(tmp_path, 50, {"session_id": "u2"}, connect=down, log=log) is None
    assert (tmp_path / "MEMORY.md").read_text() == text
    assert "database unavailable" in log.getvalue()


def test_within_cap_records_the_baseline(tmp_path):
    (tmp_path / "MEMORY.md").write_text("# Core\n- a\n")
    assert hook.stop(tmp_path, 50, {}, log=io.StringIO()) is None
    assert (tmp_path / ".recallfold" / "baseline.md").read_text() == "# Core\n- a\n"
