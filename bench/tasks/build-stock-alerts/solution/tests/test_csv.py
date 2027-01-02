def test_export_header(run, tmp_path):
    run("add", "m3", "M3 screws", "2")
    run("export", "out.csv")
    assert (tmp_path / "out.csv").read_text().splitlines()[0] == "sku,name,quantity,location,reorder"


def test_import(run, tmp_path):
    (tmp_path / "in.csv").write_text("sku,name,quantity,location\nm4,M4 screws,7,box\n")
    assert run("import", "in.csv")[0] == 0
    assert "M4 screws" in run("list")[1]
