import os
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

import pytest

from aimm_configure.files import ConfigFile, mask_secrets, parse_label

TEXT = """\
# my config
[item.bike]  # the bike
search_phrases = ["road bike"]  # what to search
max_price = 500

# a comment between sections
[item.camera]
search_phrases = ["gopro"]

[user]
email = "me@example.com"
"""


def test_parse_label():
    assert parse_label("item.ipad") == ("item", "ipad")
    assert parse_label("[marketplace.ebay]") == ("marketplace", "ebay")
    assert parse_label("user") == ("user", None)
    with pytest.raises(ValueError):
        parse_label("item")
    # [user] is one section, and [user.<name>] more of them
    assert parse_label("user.me") == ("user", "me")


def test_mask_secrets():
    values = {"api_key": "sk-1", "password": "${PASS}", "model": "x", "t": {"token": "a"}}
    assert mask_secrets(values) == {
        "api_key": "<secret, hidden>",
        "password": "${PASS}",
        "model": "x",
        "t": {"token": "<secret, hidden>"},
    }


def test_render_keeps_comments_and_order(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(TEXT)
    file = ConfigFile(path)
    new = file.render("item", "bike", {"search_phrases": ["road bike"], "max_price": 400})
    assert "# my config" in new
    assert "# what to search" in new
    assert "# a comment between sections" in new
    assert "max_price = 400" in new
    # the sections keep their order
    assert new.index("[item.bike]") < new.index("[item.camera]") < new.index("[user]")
    data = tomllib.loads(new)
    assert data["item"]["bike"]["max_price"] == 400
    assert data["item"]["camera"] == {"search_phrases": ["gopro"]}


def test_render_add_unset_remove(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(TEXT)
    file = ConfigFile(path)
    # an option removed
    new = file.render("item", "bike", {"search_phrases": ["road bike"]})
    assert "max_price" not in new and "# the bike" in new
    # a new section
    new = file.render("item", "phone", {"search_phrases": ["iphone"]})
    assert tomllib.loads(new)["item"]["phone"] == {"search_phrases": ["iphone"]}
    # a section removed
    new = file.render("item", "camera", None)
    assert "camera" not in tomllib.loads(new)["item"]
    # the one section of its kind
    new = file.render("user", None, {"email": "you@example.com"})
    assert tomllib.loads(new)["user"] == {"email": "you@example.com"}


def test_render_new_file(tmp_path):
    file = ConfigFile(tmp_path / "new.toml")
    assert not file.exists
    new = file.render("item", "phone", {"search_phrases": ["iphone"], "max_price": 300})
    assert tomllib.loads(new) == {
        "item": {"phone": {"search_phrases": ["iphone"], "max_price": 300}}
    }


def test_diff_hides_secrets(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[ai.x]\napi_key = "sk-very-secret"\nmodel = "a"\n')
    file = ConfigFile(path)
    new = file.render("ai", "x", {"api_key": "sk-very-secret", "model": "b"})
    diff = file.diff(new)
    assert '+model = "b"' in diff
    assert "sk-very-secret" not in diff
    new = file.render("ai", "x", {"api_key": "${KEY}", "model": "a"})
    assert '+api_key = "${KEY}"' in file.diff(new)


def test_backup_and_write(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(TEXT)
    file = ConfigFile(path)
    backup = file.backup()
    assert backup is not None and backup.read_text() == TEXT
    assert backup.parent == tmp_path / "backups"
    assert oct(os.stat(backup).st_mode & 0o777) == "0o600"
    new = file.render("item", "camera", None)
    with pytest.raises(ValueError):
        file.write(new, {"something": "else"})
    assert path.read_text() == TEXT
    file.write(new, tomllib.loads(new))
    assert "camera" not in file.data["item"]


def test_new_file_is_private(tmp_path):
    file = ConfigFile(tmp_path / "sub" / "new.toml")
    text = file.render("user", None, {"email": "me@example.com"})
    file.write(text, tomllib.loads(text))
    assert oct(os.stat(file.path).st_mode & 0o777) == "0o600"
