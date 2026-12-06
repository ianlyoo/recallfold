from recallfold import core

BASE = "# Core\n\n" + "".join(f"- old fact {i}\n" for i in range(1, 46))


def test_parse_pins_headings_and_marked_blocks():
    units = core.parse("---\ntitle: x\n---\n# Core\n- a\n  more of a\n- b <!-- pin -->\n\nplain para\n")
    kinds = [(u.kind, u.pinned) for u in units]
    assert kinds == [("frontmatter", True), ("heading", True), ("list", False), ("list", True), ("paragraph", False)]
    assert units[2].text == "- a\n  more of a"


def test_nothing_moves_under_the_cap():
    assert core.plan(BASE, BASE, 50) == []


def test_only_new_lines_move_newest_first():
    text = BASE + "".join(f"- new fact {i}\n" for i in range(1, 11))
    chosen = core.plan(text, BASE, 50)
    assert all(u.text.startswith("- new fact") for u in chosen)
    new = core.replace(text, chosen, core.pointer([1] * len(chosen), chosen[0].text))
    assert core.line_count(new) <= 50
    assert "- old fact 1\n" in new and "- new fact 1\n" in new  # the oldest new lines stay when the newest suffice


def test_refused_units_stay_and_no_plan_when_it_cannot_fit():
    text = BASE + "".join(f"- new {i}\n" for i in range(1, 11))
    assert core.plan(text, BASE, 50, refuse=lambda u: True) == []
    assert core.plan("# a\n# b\n# c\n", "", 2) == []  # only pinned headings: nothing can move
    assert core.plan(BASE, "", 10)  # without a baseline every unpinned line is new


def test_pointer_names_ids_and_a_phrase():
    line = core.pointer([12, 13], '- release train leaves "Thursday" at noon')
    assert "2 notes moved to recallfold, latest: #12 #13" in line and "recallfold search \"release train leaves 'Thursday'\"" in line
    merged = core.pointer([14], "- x", core.find_pointer("# Core\n" + line + "\n"))
    assert "3 notes moved to recallfold, latest: #12 #13 #14" in merged


def test_one_line_over_the_cap_always_fits():
    full = "# Core\n" + "".join(f"- standing fact {i}\n" for i in range(49))
    assert core.line_count(full) == 50
    first = full + "- one more\n"
    chosen = core.plan(first, full, 50)
    assert [u.text for u in chosen] == ["- standing fact 0", "- one more"]  # the new line, then the oldest old one
    after = core.replace(first, chosen, core.pointer([1, 2], chosen[-1].text))
    assert core.line_count(after) <= 50
    again = after + "- and another\n"
    chosen = core.plan(again, after, 50)
    assert [u.text for u in chosen] == ["- and another"]  # the pointer line is rewritten, so one move frees one line
    assert core.line_count(core.replace(again, chosen, core.pointer([3], "- and another", core.find_pointer(again)))) == 50
