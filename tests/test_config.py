import json
import stat

from memdeck.config import Config, Mem0Settings, is_complete, load_config, save_config


def test_missing_file_returns_defaults(tmp_path):
    cfg = load_config(tmp_path / "absent.json")
    assert cfg.backend == "mem0"
    assert cfg.mem0.host == "" and cfg.mem0.api_key == ""
    assert cfg.ui.category_key == "category"
    assert not is_complete(cfg)


def test_load_reads_file(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(
        json.dumps(
            {
                "backend": "mem0",
                "mem0": {"host": "https://file", "api_key": "file-key", "user_id": "u"},
                "ui": {"category_key": "__strategy__"},
            }
        )
    )
    cfg = load_config(p)
    assert cfg.mem0.host == "https://file"
    assert cfg.mem0.api_key == "file-key"
    assert cfg.mem0.user_id == "u"
    assert cfg.ui.category_key == "__strategy__"
    assert is_complete(cfg)


def test_env_overrides_file(tmp_path, monkeypatch):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"mem0": {"host": "https://file", "api_key": "file-key"}}))
    monkeypatch.setenv("MEMDECK_MEM0_API_KEY", "env-key")
    monkeypatch.setenv("MEMDECK_CATEGORY_KEY", "__strategy__")
    monkeypatch.setenv("MEMDECK_MEM0_USER_ID", "env-user")
    cfg = load_config(p)
    assert cfg.mem0.api_key == "env-key"
    assert cfg.mem0.host == "https://file"  # file value kept where env absent
    assert cfg.mem0.user_id == "env-user"
    assert cfg.ui.category_key == "__strategy__"


def test_empty_env_value_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMDECK_MEM0_HOST", "")
    cfg = load_config(tmp_path / "absent.json")
    assert cfg.mem0.host == ""


def test_save_is_atomic_and_0600(tmp_path):
    p = tmp_path / "sub" / "config.json"
    out = save_config(Config(mem0=Mem0Settings(host="https://h", api_key="k")), p)
    data = json.loads(out.read_text())
    assert data == {
        "backend": "mem0",
        "mem0": {"host": "https://h", "api_key": "k", "user_id": "", "agent_id": ""},
        "pgvector": {
            "dsn": "",
            "ollama_host": "http://localhost:11434",
            "embed_model": "nomic-embed-text",
        },
        "ui": {"category_key": "category"},
    }
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert not list(out.parent.glob("*.tmp"))  # no temp leftovers


def test_is_complete_matrix():
    assert is_complete(Config(mem0=Mem0Settings(host="h", api_key="k")))
    assert not is_complete(Config(mem0=Mem0Settings(host="h", api_key="")))
    assert not is_complete(Config(mem0=Mem0Settings(host="", api_key="k")))


def test_mode_too_open(tmp_path):
    p = tmp_path / "open.json"
    p.write_text("{}")
    p.chmod(0o644)
    from memdeck.config import mode_too_open

    assert mode_too_open(p)
    p.chmod(0o600)
    assert not mode_too_open(p)
