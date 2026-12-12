"""3D Studio: built-in objects by voice, model import parsing and saved scenes."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import studio_intents, studio_scenes  # noqa: E402


def test_add_builtin_objects_by_voice():
    assert studio_intents.match("add a pencil") == {"action": "add", "type": "pencil", "count": 1}
    assert studio_intents.match("Ira, add two red chairs") == {"action": "add", "type": "chair", "count": 2, "color": "red"}
    assert studio_intents.match("add a rocket called apollo")["name"] == "apollo"
    assert studio_intents.match("add a cube")["type"] == "cube"


def test_import_model_by_voice():
    m = studio_intents.match(r"import C:\Users\me\Downloads\engine.glb")
    assert m == {"action": "import", "path": r"c:\users\me\downloads\engine.glb"}
    assert studio_intents.match("import the file d:/models/car.fbx")["path"] == "d:/models/car.fbx"
    assert studio_intents.match("import my feelings") is None


def test_scene_save_list_load(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_scenes, "SCENES_DIR", tmp_path)
    data = json.dumps({"version": 2, "specs": [{"name": "pencil1", "type": "pencil"}], "assets": {}})
    path = studio_scenes.save_scene("My Desk!", data)
    assert path == tmp_path / "My Desk.json"
    assert studio_scenes.list_scenes() == ["My Desk"]
    assert json.loads(studio_scenes.load_scene("My Desk"))["specs"][0]["type"] == "pencil"
    assert studio_scenes.load_scene("missing") is None


def test_scene_save_rejects_non_json(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_scenes, "SCENES_DIR", tmp_path)
    try:
        studio_scenes.save_scene("x", "not json")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
    assert studio_scenes.list_scenes() == []
