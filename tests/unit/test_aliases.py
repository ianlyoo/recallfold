from recallfold.aliases import Glossary

G = Glossary([["k8s", "kubernetes", "쿠버네티스 클러스터"], ["deploy", "ship"]])


def test_expand_ors_every_form():
    q, typed = G.expand("k8s GPU")
    assert typed == ["k8s"]
    assert q.startswith("(") and '"kubernetes"' in q and '"쿠버네티스 클러스터"' in q and '"쿠버네티스클러스터"' in q and q.endswith(" GPU")


def test_expand_matches_without_blanks_and_in_quotes():
    assert G.expand("쿠버네티스클러스터 상태")[1] == ["쿠버네티스클러스터"]
    assert G.expand('"deploy" today')[1] == ["deploy"]


def test_unknown_words_stay():
    assert G.expand("cache layer") == ("cache layer", [])


def test_variants_swap_each_written_form():
    v = G.variants("ship it", ["ship"])
    assert v == ["ship it", "deploy it"]
