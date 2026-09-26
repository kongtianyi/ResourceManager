# -*- coding: utf-8 -*-
"""ledger：增量三态、纠错更新、重复清单。"""
import pytest
from picsort.ledger import Ledger
from picsort.models import ST_NEW


@pytest.fixture()
def led(tmp_path):
    l = Ledger(str(tmp_path / "ledger.db"))
    yield l
    l.close()


def test_incremental_states(led):
    led.add("h1", "/in/a.jpg", 100, 1.0, "风景", "", "2024", "/out/风景/2024/a.jpg", ST_NEW)
    # 快路径命中
    assert led.fastpath_hit("/in/a.jpg", 100, 1.0) == "h1"
    assert led.fastpath_hit("/in/a.jpg", 101, 1.0) is None       # size 变了
    # 同内容改名 -> get_by_hash 命中，remember_path 记新路径
    rec = led.get_by_hash("h1")
    assert rec[1] == "/in/a.jpg" and rec[4] == "风景"
    led.remember_path("/in/renamed.jpg", 100, 2.0, "h1")
    assert led.fastpath_hit("/in/renamed.jpg", 100, 2.0) == "h1"


def test_update_class_and_query(led):
    led.add("h1", "/in/a.jpg", 100, 1.0, "其他人", "", "2024", "/out/其他人/a.jpg", ST_NEW)
    led.add("h2", "/in/b.jpg", 100, 1.0, "人物", "张三", "2023", "/out/人物/张三/b.jpg", ST_NEW)
    cats = led.categories()
    assert ("人物", "张三", 1) in [tuple(c) for c in cats]
    assert led.count_rows("人物") == 1
    assert led.count_rows() == 2
    led.update_class("h1", "人物", "李四", "/out/人物/李四/a.jpg")
    row = led.get_by_hash("h1")
    assert row[4] == "人物" and row[5] == "李四" and row[7].endswith("a.jpg")
    rows = led.rows("人物", "李四")
    assert len(rows) == 1


def test_duplicates(led):
    led.add("h1", "/in/a.jpg", 100, 1.0, "风景", "", "2024", "/out/a.jpg", ST_NEW)
    led.remember_path("/in/copy_of_a.jpg", 100, 2.0, "h1")
    led.remember_path("/in/again/a.jpg", 100, 3.0, "h1")
    led.add("h2", "/in/b.jpg", 100, 1.0, "风景", "", "2024", "/out/b.jpg", ST_NEW)
    dups = led.duplicates()
    assert len(dups) == 1
    h, srcs = dups[0]
    assert h == "h1" and len(srcs) == 3
