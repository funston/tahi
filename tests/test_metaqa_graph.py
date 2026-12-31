"""`follow` must return every endpoint of an ordered relation chain."""
from tahi.graph.metaqa_graph import MetaQAGraph


def test_follow_keeps_an_endpoint_that_another_order_reaches_first(tmp_path):
    kb = tmp_path / "kb.txt"
    # Pat is reached from M1 by acted, wrote, acted and by acted, acted, wrote.
    kb.write_text("\n".join([
        "M1|acted|Ann", "M2|wrote|Ann", "M2|acted|Pat", "M3|acted|Ann", "M3|wrote|Pat",
    ]), encoding="utf-8")
    graph = MetaQAGraph(kb)
    assert graph.follow("M1", ["acted", "acted", "wrote"]) == ["Pat"]
    assert graph.follow("M1", ["acted", "wrote", "acted"]) == ["Pat"]
    assert graph.follow("M1", ["wrote"]) == []
