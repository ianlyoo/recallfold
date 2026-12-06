import pytest

from recallfold import aliases, store

pytestmark = pytest.mark.integration


def ids(result):
    return [i["id"] for i in result["items"]]


def test_remember_dedupes_and_refuses_secrets(db):
    a = store.remember(db, "Deploys go through staging first.")
    assert store.remember(db, "deploys  go through STAGING first")["duplicate"] is True
    assert store.remember(db, "deploys go through staging first")["id"] == a["id"]
    with pytest.raises(store.SecretRefused) as e:
        store.remember(db, "aws key " + "AKIA" + "W" * 16)
    assert "AKIA" not in str(e.value)


def test_superseded_decision_stays_findable_below_the_current_one(db):
    old = store.remember(db, "Cache layer: use SQLite for the cache layer, SQLite everywhere", kind="decision")["id"]
    new = store.remember(db, "Cache moved to Redis after write contention", kind="decision", supersedes=old)["id"]
    both = store.search(db, "cache", limit=10)
    assert set(ids(both)) == {old, new}
    marked = next(i for i in both["items"] if i["id"] == old)
    assert marked["text"].startswith(f"[OUTDATED · superseded by #{new}]") and marked["superseded_by"] == new
    assert store.read(db, old)["text"].startswith("[OUTDATED")


def test_penalty_lets_the_current_decision_into_a_cut_the_old_one_led(db):
    old = store.remember(db, "Releases: deploy from the main branch. Main branch deploy only, main branch always.",
                         kind="decision")["id"]
    new = store.remember(db, "Releases now deploy from a release branch cut from main", kind="decision")["id"]
    assert ids(store.search(db, "deploy main branch", limit=1, mmr=False)) == [old]
    store.supersede(db, old, new)
    assert ids(store.search(db, "deploy main branch", limit=1, outdated_weight=1.0, mmr=False, successors=False)) == [old]
    assert ids(store.search(db, "deploy main branch", limit=1, mmr=False, successors=False)) == [new]
    assert set(ids(store.search(db, "deploy main branch", limit=2, mmr=False))) == {old, new}


def test_supersede_refuses_cycles_and_can_be_undone(db):
    a = store.remember(db, "decision a", kind="decision")["id"]
    b = store.remember(db, "decision b", kind="decision", supersedes=a)["id"]
    with pytest.raises(store.Refused):
        store.supersede(db, b, a)
    with pytest.raises(store.Refused):
        store.supersede(db, a, a)
    store.supersede(db, a, None)
    assert "superseded_by" not in store.read(db, a)


def test_fold_ops_are_reversible(db):
    a = store.remember(db, "tried pinning numpy below two, broke onnx")["id"]
    b = store.remember(db, "numpy pin removed again")["id"]
    out = store.fold(db, [a, b], "replace", text="numpy is unpinned; onnx needs numpy 2")
    new = out["replacement_id"]
    assert out["retired"] == [a, b]
    assert ids(store.search(db, "numpy")) == [new]
    assert set(ids(store.search(db, "numpy", include_retired=True))) == {a, b, new}
    assert store.read(db, a)["replaced_by"] == new
    store.fold(db, [new], "fold", path="docs/deps.md", commit="abc123")
    assert store.read(db, new)["folded_into"] == "docs/deps.md"
    store.fold(db, [new], "settle", reason="old news")  # already retired: nothing changes
    assert store.fold(db, [a, b, new], "restore")["restored"] == [a, b, new]
    assert len(ids(store.search(db, "numpy"))) == 3


def test_fold_validates(db):
    a = store.remember(db, "something")["id"]
    for kwargs in ({"op": "fold", "path": "/etc/passwd"}, {"op": "fold", "path": "../x.md"}, {"op": "settle", "path": "x.md"},
                   {"op": "replace"}, {"op": "replace", "replacement_id": a}, {"op": "nope"}):
        op = kwargs.pop("op")
        with pytest.raises(store.Refused):
            store.fold(db, [a], op, **kwargs)
    with pytest.raises(store.Refused):
        store.fold(db, [999], "settle")


def test_hangul_spacing_both_ways(db):
    joined = store.remember(db, "빌드서버에서 야간 테스트를 돌린다")["id"]
    spaced = store.remember(db, "학습 서버 에서 모델을 돌린다")["id"]
    assert joined in ids(store.search(db, "빌드 서버"))
    assert spaced in ids(store.search(db, "학습서버"))


def test_aliases_expand_names(db):
    a = store.remember(db, "the k8s nodes have the GPU")["id"]
    b = store.remember(db, "쿠버네티스 클러스터 는 밤에 줄인다")["id"]
    g = aliases.Glossary([["k8s", "kubernetes", "쿠버네티스 클러스터"]])
    assert set(ids(store.search(db, "kubernetes", glossary=g))) == {a, b}
    assert ids(store.search(db, "kubernetes")) == []


def test_scope_kind_and_limit(db):
    store.remember(db, "alpha note", scope="p1")
    b = store.remember(db, "alpha note", scope="p2")["id"]
    d = store.remember(db, "alpha decision", kind="decision", scope="p2")["id"]
    assert set(ids(store.search(db, "alpha", scope="p2"))) == {b, d}
    assert ids(store.search(db, "alpha", kinds=["decision"])) == [d]
    with pytest.raises(store.Refused):
        store.search(db, "alpha", limit=51)


def test_excerpts_are_bounded_and_read_is_whole(db):
    long = "intro " * 100 + "the rollback switch is blue-green " + "tail " * 200
    a = store.remember(db, long)["id"]
    hit = store.search(db, "rollback")["items"][0]
    assert hit["id"] == a and len(hit["text"]) <= 120 and "rollback" in hit["text"] and hit["chars"] == len(long.strip())
    assert store.read(db, a)["text"] == long.strip()


def test_odd_query_syntax_does_not_crash(db):
    store.remember(db, "x")
    for q in ("((", '"unclosed', "a OR", "-"):
        assert isinstance(store.search(db, q)["items"], list)


def test_english_words_are_stemmed(db):
    a = store.remember(db, "Background jobs move to SQS")["id"]
    b = store.remember(db, "Release branches are cut from main")["id"]
    assert ids(store.search(db, "job")) == [a]
    assert ids(store.search(db, "branch")) == [b]


def test_old_wording_brings_the_replacement_along(db):
    a = store.remember(db, "Queue: Postgres with SKIP LOCKED", kind="decision")["id"]
    b = store.remember(db, "Queue moves to SQS", kind="decision", supersedes=a)["id"]
    c = store.remember(db, "SQS queue moves to Kafka", kind="decision", supersedes=b)["id"]
    found = store.search(db, "SKIP LOCKED")["items"]
    assert [i["id"] for i in found] == [c, a]          # the end of the chain, then the hit
    assert found[0]["successor_of"] == a and found[1]["text"].startswith(f"[OUTDATED · superseded by #{b}]")
    assert ids(store.search(db, "SKIP LOCKED", limit=1)) == [c]
    assert ids(store.search(db, "SKIP LOCKED", successors=False)) == [a]


def test_successor_chain_follows_a_folded_replacement(db):
    a = store.remember(db, "Deploy window: Friday evenings", kind="decision")["id"]
    b = store.remember(db, "Deploy window moves to Tuesday mornings", kind="decision", supersedes=a)["id"]
    c = store.fold(db, [b], "replace", text="Deploys: Tuesday mornings, never on holidays")["replacement_id"]
    assert store.read(db, c)["kind"] == "decision"
    assert ids(store.search(db, "Friday evenings")) == [c, a]
