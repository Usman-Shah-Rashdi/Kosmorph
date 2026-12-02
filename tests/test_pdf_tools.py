import pymupdf

from kosmorph.core.contracts import TaskContext
from kosmorph.modules.converters.documents import pdf_to_text
from kosmorph.modules.pdf_tools import optimize, pages, security


def _create_pdf(path, num_pages: int = 2, prefix: str = "Page"):
    doc = pymupdf.open()
    for idx in range(1, num_pages + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"{prefix} {idx}")
    doc.save(str(path))
    doc.close()


def test_pdf_merge_split_rotate_compress_and_text(tmp_path):
    pdf1 = tmp_path / "one.pdf"
    pdf2 = tmp_path / "two.pdf"
    _create_pdf(pdf1, num_pages=2, prefix="Doc1")
    _create_pdf(pdf2, num_pages=1, prefix="Doc2")

    assert not pages.merge_pdfs(TaskContext(), paths=[pdf1]).success

    merged_out = tmp_path / "combined.pdf"
    merge_res = pages.merge_pdfs(TaskContext(), paths=[pdf1, pdf2], output_path=merged_out)
    assert merge_res.success
    with pymupdf.open(merged_out) as doc:
        assert len(doc) == 3

    split_dir = tmp_path / "pages"
    split_res = pages.split_pdf(TaskContext(), path=merged_out, output_dir=split_dir)
    assert split_res.success
    assert len(split_res.outputs) == 3

    rot_res = pages.rotate_pdf(TaskContext(), paths=[pdf2], angle=90)
    assert rot_res.success
    with pymupdf.open(rot_res.outputs[0]) as rdoc:
        assert rdoc[0].rotation == 90

    comp_res = optimize.compress_pdf(TaskContext(), paths=[merged_out])
    assert comp_res.success
    assert comp_res.outputs[0].exists()

    txt_res = pdf_to_text(TaskContext(), paths=[pdf1])
    assert txt_res.success
    assert "Doc1 1" in txt_res.outputs[0].read_text(encoding="utf-8")


def test_pdf_encrypt_requires_password(tmp_path):
    src = tmp_path / "secret.pdf"
    _create_pdf(src, num_pages=1, prefix="Confidential")

    res = security.encrypt_pdf(TaskContext(), paths=[src], user_password="alpha", owner_password="omega")
    assert res.success
    enc_path = res.outputs[0]

    with pymupdf.open(enc_path) as doc:
        assert doc.needs_pass
        assert doc.authenticate("wrong") == 0
        assert doc.authenticate("alpha") > 0
