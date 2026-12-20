from infra.build_lambda import stored_bytes

CRLF, LF = bytes((13, 10)), bytes((10,))


def test_own_text_files_are_stored_with_lf_line_endings() -> None:
    windows = b"import json" + CRLF + b"x = 1" + CRLF
    unix = b"import json" + LF + b"x = 1" + LF
    names = ("ingestion/handler.py", "pipeline/normalise/urls.py", "datasets/fixtures/README.md")
    for name in names:
        assert stored_bytes(name, windows) == unix
        assert stored_bytes(name, unix) == unix


def test_fixture_json_and_dependencies_are_stored_unchanged() -> None:
    data = b"{}" + CRLF
    assert stored_bytes("datasets/fixtures/urlhaus_recent.json", data) == data
    assert stored_bytes("pydantic/main.py", data) == data


def test_record_drops_the_launcher_entries_that_differ_by_os() -> None:
    kept = [b"idna/__init__.py,sha256=abc,10", b"idna-3.22.dist-info/RECORD,,"]
    for launcher in (b"bin/idna,sha256=def,330", b"bin/idna.exe,sha256=ghi,47104"):
        record = LF.join([kept[0], launcher, kept[1]]) + LF
        assert stored_bytes("idna-3.22.dist-info/RECORD", record) == LF.join(kept) + LF
