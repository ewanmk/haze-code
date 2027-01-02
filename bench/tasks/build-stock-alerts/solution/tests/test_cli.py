import json


def test_add_and_list(run):
    run("add", "m3", "M3 screws", "40", "--location", "drawer")
    code, out, _ = run("list")
    assert code == 0
    assert "M3 screws" in out and "drawer" in out


def test_take_too_many(run):
    run("add", "m3", "M3 screws", "2")
    code, _, err = run("take", "m3", "5")
    assert code == 2
    assert "only 2" in err


def test_saved_shape(run, tmp_path):
    run("add", "m3", "M3 screws", "2")
    data = json.loads((tmp_path / "stock.json").read_text())
    assert data == {"version": 2, "items": [{"sku": "M3", "name": "M3 screws", "quantity": 2, "location": "", "reorder": 0}]}
