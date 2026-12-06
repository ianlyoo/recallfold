from recallfold.text import CHUNK, chunks, excerpt, join_hangul, norm_sha, terms


def test_norm_sha_ignores_case_spacing_and_end_punctuation():
    assert norm_sha("Use  Redis for the cache.") == norm_sha("use redis for the cache")
    assert norm_sha("use redis") != norm_sha("use sqlite")


def test_join_hangul_only_between_syllables():
    assert join_hangul("빌드 서버 build server") == "빌드서버 build server"
    assert join_hangul("main PC 2 대") == "main PC 2 대"


def test_chunks_are_bounded_and_cut_at_line_ends():
    text = ("line of text " * 10 + "\n") * 30
    parts = chunks(text)
    assert len(parts) > 1 and all(len(p) <= CHUNK for p in parts)
    assert all(not p.endswith(" line") for p in parts[:-1])


def test_excerpt_short_text_is_whole():
    assert excerpt("short note", ["note"]) == "short note"


def test_excerpt_centres_on_the_first_match():
    text = "x" * 300 + " the rollback switch is blue-green " + "y" * 300
    out = excerpt(text, ["rollback"])
    assert len(out) <= 120 and "rollback" in out and out.startswith("…") and out.endswith("…")


def test_excerpt_finds_spaced_hangul_for_a_joined_term():
    text = "가" * 200 + " 빌드 서버에서 테스트 " + "나" * 200
    assert "빌드 서버" in excerpt(text, ["빌드서버"])


def test_terms_include_hangul_bigrams():
    assert {"빌드서버", "빌드", "드서", "서버"} <= terms("빌드서버")
