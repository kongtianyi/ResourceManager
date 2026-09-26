# -*- coding: utf-8 -*-
"""classifier：年份解析 + 合照命名策略。"""
import datetime
from picsort.classifier import year_from_name, classify, YEAR_MAX
from picsort.models import RunConfig, CAT_GROUP, CAT_SELF, CAT_PERSON, CAT_OTHERS


def test_year_from_name():
    assert YEAR_MAX == datetime.date.today().year + 1
    assert year_from_name("IMG_20250607_120000.jpg") == "2025"
    assert year_from_name("2024-06-01 照片.png") == "2024"
    assert year_from_name("IMG_20991231_x.jpg") is None          # 超上限
    assert year_from_name("mmexport1717430400000.jpg") == "2024"  # 毫秒时间戳
    assert year_from_name("random.jpg") is None


class _FakeFE:
    app = True
    def __init__(self, embs): self._e = embs
    def faces(self, img): return self._e


class _FakeGallery:
    """emb 直接是 (name, score) 元组。"""
    def __init__(self, self_name=None): self.self_name = self_name
    def best_match(self, e): return e
    def threshold_of(self, name, default=0.30): return 0.30
    def is_self(self, name): return name == self.self_name


class _FakeScene:
    def label(self, img): return "风景"


class _Img:
    pass  # 无 _getexif -> 年份走文件名/mtime


def _run(embs, self_name=None):
    return classify("/tmp/IMG_20240101_000000.jpg", _Img(),
                    _FakeFE(embs), _FakeGallery(self_name), _FakeScene(), RunConfig())


def test_single_face():
    cat, person, year, _s, _n = _run([("张三", 0.8)])
    assert (cat, person, year) == (CAT_PERSON, "张三", "2024")
    cat, person, *_ = _run([("我", 0.8)], self_name="我")
    assert (cat, person) == (CAT_SELF, "我")
    cat, _p, *_ = _run([("张三", 0.1)])          # 低于阈值
    assert cat == CAT_OTHERS


def test_group_naming():
    # 两人都认出 -> 甲&乙
    cat, person, *_ = _run([("张三", 0.8), ("李四", 0.7)])
    assert (cat, person) == (CAT_GROUP, "张三&李四")
    # 三人都认出 -> 三人姓名（v0.4 新增）
    cat, person, *_ = _run([("张三", 0.8), ("李四", 0.7), ("王五", 0.9)])
    assert (cat, person) == (CAT_GROUP, "张三&李四&王五")
    # 三人只认出两人 -> 泛合照
    cat, person, *_ = _run([("张三", 0.8), ("李四", 0.7), ("路人", 0.1)])
    assert (cat, person) == (CAT_GROUP, "")
    # 两张脸同一个人 -> 泛合照（uniq==1）
    cat, person, *_ = _run([("张三", 0.8), ("张三", 0.7)])
    assert (cat, person) == (CAT_GROUP, "")
    # 五人全认出 -> 超过 4 人，泛合照
    five = [("P%d" % i, 0.8) for i in range(5)]
    cat, person, *_ = _run(five)
    assert (cat, person) == (CAT_GROUP, "")


def test_no_face_scene():
    cat, person, *_ = _run([])
    assert cat == "风景" and person == ""
