from pathlib import Path

from diegen import localcfg

ROOT = Path(__file__).resolve().parents[1]


def _repo(tmp_path, example):
    (tmp_path / "local.cfg.example").write_text(example)
    return tmp_path


def test_parse_ignores_comments_and_strips_quotes():
    text = "# c\n\nPYTHON=C:\\Users\\me\\Python313\\python.exe\nPORT = 8600\nHOST=\"0.0.0.0\"\nbad line\n1X=no\n"
    assert localcfg.parse(text) == {"PYTHON": r"C:\Users\me\Python313\python.exe", "PORT": "8600", "HOST": "0.0.0.0"}


def test_first_run_copies_example(tmp_path):
    root = _repo(tmp_path, "PYTHON=\nPORT=8501\n")
    localcfg.sync(root)
    assert (root / "local.cfg").read_text() == "PYTHON=\nPORT=8501\n"


def test_sync_appends_new_keys_and_keeps_user_values(tmp_path):
    root = _repo(tmp_path, "PYTHON=\nPORT=8501\n")
    (root / "local.cfg").write_text("# mine\nPYTHON=/opt/py/bin/python3\nPORT=9000")
    (root / "local.cfg.example").write_text("PYTHON=\nPORT=8501\nLIGGGHTS=lmp\n")
    assert localcfg.sync(root) == ["LIGGGHTS"]
    text = (root / "local.cfg").read_text()
    assert text.startswith("# mine\nPYTHON=/opt/py/bin/python3\nPORT=9000\n")
    assert text.rstrip().endswith("LIGGGHTS=lmp")
    assert localcfg.sync(root) == []          # idempotent


def test_load_empty_local_value_falls_back_to_default(tmp_path):
    root = _repo(tmp_path, "PORT=8501\nHOST=127.0.0.1\n")
    (root / "local.cfg").write_text("PORT=\nHOST=0.0.0.0\n")
    assert localcfg.load(root) == {"PORT": "8501", "HOST": "0.0.0.0"}


def test_repo_example_has_expected_keys_and_local_is_ignored():
    keys = localcfg.parse((ROOT / "local.cfg.example").read_text())
    assert {"PYTHON", "PORT", "HOST"} <= set(keys)
    assert "local.cfg" in (ROOT / ".gitignore").read_text().split()
