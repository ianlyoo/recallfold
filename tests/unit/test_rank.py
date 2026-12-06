from datetime import datetime, timedelta, timezone

from recallfold import rank

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def hit(i, days=0, **kw):
    return {"id": i, "at": T0 + timedelta(days=days), "text": f"m{i}", "score": 0.0, **kw}


def test_fuse_rewards_agreement_between_lists():
    out = rank.fuse([hit(1), hit(2)], [hit(2), hit(3)], recency=0)
    assert [r["id"] for r in out] == [2, 1, 3]
    assert abs(out[0]["score"] - (1 / 62 + 1 / 61)) < 1e-12


def test_recency_reorders_but_never_adds():
    out = rank.fuse([hit(1, days=0)], [hit(2, days=5)])
    assert {r["id"] for r in out} == {1, 2}
    assert out[0]["id"] == 2  # same relevance rank, newer wins the vote


def test_outdated_penalty_applies_before_the_cut():
    old = hit(1, superseded_by=2)
    old["score"] = 0.030
    new = hit(2)
    new["score"] = 0.020
    out = rank.demote_outdated([old, new])
    assert [r["id"] for r in out][:1] == [2]   # top-1 is now the current decision
    assert {r["id"] for r in out} == {1, 2}    # and the old one is still there


def test_mmr_moves_near_duplicates_down():
    hits = [dict(hit(i), score=s) for i, s in [(1, 0.05), (2, 0.049), (3, 0.048), (4, 0.045), (5, 0.01)]]
    dup = {(0, 1), (0, 2), (1, 2)}
    out = rank.diversify(hits, 2, lambda i, j: 1.0 if (min(i, j), max(i, j)) in dup else 0.0)
    assert [r["id"] for r in out][:2] == [1, 4]


def test_mmr_with_lambda_one_keeps_order():
    hits = [dict(hit(i), score=1 / i) for i in range(1, 6)]
    assert rank.diversify(hits, 3, lambda i, j: 1.0, lam=1.0) == hits
