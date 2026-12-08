"""The stub marker: functions, classes and instances of stub classes."""

from nackshop.contracts import STUB_ATTR, STUB_SKIP_PREFIX, is_stub, stub


def test_marker_names():
    assert STUB_ATTR == "__nackshop_stub__"
    assert STUB_SKIP_PREFIX == "STUB:"


def test_stub_marks_a_function_and_returns_it():
    def search():
        return []

    assert stub(search) is search
    assert is_stub(search)
    assert search() == []


def test_stub_marks_a_class_and_its_instances():
    @stub
    class StubSearch:
        pass

    assert is_stub(StubSearch)
    assert is_stub(StubSearch())


def test_unmarked_objects_are_not_stubs():
    class Real:
        pass

    assert not is_stub(Real)
    assert not is_stub(Real())
    assert not is_stub(len)
    assert not is_stub(None)
