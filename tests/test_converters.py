import json
from types import SimpleNamespace

from PIL import Image

from kosmorph.core.backends import BackendStatus
from kosmorph.core.contracts import ConflictPolicy, TaskContext
from kosmorph.modules.converters import documents, images, office, structured


def test_image_conversions_and_images_to_pdf(tmp_path):
    png = tmp_path / "sample.png"
    Image.new("RGBA", (32, 32), color=(255, 0, 0, 128)).save(png, format="PNG")

    webp_res = images.convert_images(TaskContext(), paths=[png], target_format="webp")
    assert webp_res.success
    webp_path = tmp_path / "sample.webp"
    assert webp_path.exists()

    jpg_res = images.convert_images(TaskContext(), paths=[png], target_format="jpg")
    assert jpg_res.success
    assert (tmp_path / "sample.jpg").exists()

    pdf_res = images.images_to_pdf(TaskContext(), paths=[png, webp_path], output_path=tmp_path / "album.pdf")
    assert pdf_res.success
    assert (tmp_path / "album.pdf").exists()

    assert not images.images_to_pdf(TaskContext(), paths=[tmp_path / "missing.png"]).success
    assert not images.convert_images(TaskContext(), paths=[tmp_path / "missing.png"], target_format="jpg").success


def test_structured_round_trips_and_errors(tmp_path):
    src = tmp_path / "data.json"
    src.write_text(json.dumps([{"id": "1", "name": "Ada"}]), encoding="utf-8")

    csv_res = structured.convert_structured(TaskContext(), paths=[src], target_format="csv")
    assert csv_res.success
    csv_path = tmp_path / "data.csv"

    yaml_res = structured.convert_structured(TaskContext(), paths=[csv_path], target_format="yaml")
    assert yaml_res.success
    yaml_path = tmp_path / "data.yaml"

    xml_res = structured.convert_structured(TaskContext(), paths=[yaml_path], target_format="xml")
    assert xml_res.success
    xml_path = tmp_path / "data.xml"

    back_json = structured.convert_structured(
        TaskContext(conflict_policy=ConflictPolicy.RENAME), paths=[xml_path], target_format="json"
    )
    assert back_json.success
    assert json.loads(back_json.outputs[0].read_text(encoding="utf-8"))[0]["name"] == "Ada"

    empty_json = tmp_path / "empty.json"
    empty_json.write_text("[]", encoding="utf-8")
    assert not structured.convert_structured(TaskContext(), paths=[empty_json], target_format="csv").success

    bad_ext = tmp_path / "file.bin"
    bad_ext.write_bytes(b"00")
    assert not structured.convert_structured(TaskContext(), paths=[bad_ext], target_format="json").success


def test_markdown_and_office_converter(tmp_path, monkeypatch):
    md = tmp_path / "notes.md"
    md.write_text("# Heading\n\nBody text.", encoding="utf-8")
    md_res = documents.markdown_to_html(TaskContext(), paths=[md])
    assert md_res.success
    assert "<h1>Heading</h1>" in md_res.outputs[0].read_text(encoding="utf-8")

    docx_file = tmp_path / "report.docx"
    docx_file.write_bytes(b"fake-docx")

    monkeypatch.setattr(
        office,
        "detect_backends",
        lambda: {
            "libreoffice": BackendStatus("libreoffice", available=False),
            "ms_office": BackendStatus("ms_office", available=False),
        },
    )
    no_backend = office.office_to_pdf(TaskContext(), paths=[docx_file])
    assert not no_backend.success

    monkeypatch.setattr(
        office,
        "detect_backends",
        lambda: {
            "libreoffice": BackendStatus("libreoffice", available=True, path="/usr/bin/soffice"),
            "ms_office": BackendStatus("ms_office", available=False),
        },
    )

    def _fake_run(cmd, check=True, capture_output=True, text=True, timeout=120):
        from pathlib import Path

        out_dir = Path(cmd[cmd.index("--outdir") + 1])
        out_pdf = out_dir / "report.pdf"
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        out_pdf.write_bytes(b"%PDF-1.4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(office.subprocess, "run", _fake_run)
    ok_res = office.office_to_pdf(TaskContext(), paths=[docx_file], output_dir=tmp_path / "out")
    assert ok_res.success
    assert (tmp_path / "out" / "report.pdf").exists()
