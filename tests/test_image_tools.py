import tracemalloc

from PIL import Image

from kosmorph.core.contracts import TaskContext
from kosmorph.modules.image_tools.editor import optimize_images


def _make_image_with_exif_and_icc(path, size=(120, 80), fmt="JPEG"):
    img = Image.new("RGB", size, color=(20, 120, 220))
    exif = Image.Exif()
    exif[0x010F] = "KosmorphTestCam"  # Make tag
    exif[0x0131] = "SecretLocationDevice"  # Software tag
    icc = b"FAKE_ICC_PROFILE_DATA_123456"
    img.save(path, format=fmt, exif=exif.tobytes(), icc_profile=icc)


def test_optimize_strips_exif_preserves_icc_and_pixels(tmp_path):
    src = tmp_path / "photo.jpg"
    _make_image_with_exif_and_icc(src, size=(200, 100), fmt="JPEG")

    with Image.open(src) as orig:
        assert orig.getexif().get(0x010F) == "KosmorphTestCam"
        assert orig.info.get("icc_profile") == b"FAKE_ICC_PROFILE_DATA_123456"

    res = optimize_images(TaskContext(), paths=[src], max_width=100, quality=90, strip_metadata=True)
    assert res.success
    out = res.outputs[0]
    assert out.exists()

    with Image.open(out) as cleaned:
        assert cleaned.size == (100, 50)
        assert cleaned.format == "JPEG"
        assert len(cleaned.getexif()) == 0
        assert cleaned.info.get("icc_profile") == b"FAKE_ICC_PROFILE_DATA_123456"
        assert cleaned.getpixel((10, 10)) != (0, 0, 0)


def test_optimize_preserves_metadata_when_disabled_and_handles_png(tmp_path):
    jpg = tmp_path / "keep.jpg"
    _make_image_with_exif_and_icc(jpg, size=(80, 60), fmt="JPEG")

    kept_res = optimize_images(TaskContext(), paths=[jpg], strip_metadata=False)
    assert kept_res.success
    with Image.open(kept_res.outputs[0]) as kept:
        assert kept.getexif().get(0x010F) == "KosmorphTestCam"

    png = tmp_path / "text.png"
    from PIL.PngImagePlugin import PngInfo

    png_info = PngInfo()
    png_info.add_text("Author", "SecretUser")
    Image.new("RGB", (64, 64), color=(50, 100, 150)).save(
        png, format="PNG", pnginfo=png_info, icc_profile=b"PNG_ICC"
    )

    png_res = optimize_images(TaskContext(), paths=[png], strip_metadata=True)
    assert png_res.success
    with Image.open(png_res.outputs[0]) as cleaned_png:
        assert "Author" not in cleaned_png.info
        assert cleaned_png.info.get("icc_profile") == b"PNG_ICC"


def test_optimize_dry_run_and_error_isolation(tmp_path):
    bad = tmp_path / "corrupt.jpg"
    bad.write_bytes(b"not-an-image")

    dry = optimize_images(TaskContext(dry_run=True), paths=[bad])
    assert dry.success
    assert len(dry.outputs) == 1
    assert not dry.outputs[0].exists()

    res = optimize_images(TaskContext(), paths=[bad])
    assert not res.success
    assert len(res.errors) == 1


def test_optimize_metadata_strip_avoids_pixel_list_and_buffer_copy(tmp_path, monkeypatch):
    large_path = tmp_path / "large.png"
    # 2048x2048 RGB (~12.6M pixels; list(getdata()) would allocate ~400+ MB in Python tuples)
    Image.new("RGB", (2048, 2048), color=(10, 20, 30)).save(large_path, format="PNG")

    original_new = Image.new

    def _forbid_getdata(self, *args, **kwargs):
        raise AssertionError("getdata() must not be called during metadata stripping")

    def _forbid_second_image(mode, size, *args, **kwargs):
        raise AssertionError("Image.new() must not duplicate pixel buffers during metadata stripping")

    monkeypatch.setattr(Image.Image, "getdata", _forbid_getdata)
    monkeypatch.setattr(Image, "new", _forbid_second_image)

    tracemalloc.start()
    try:
        res = optimize_images(TaskContext(), paths=[large_path], strip_metadata=True)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        monkeypatch.setattr(Image, "new", original_new)

    assert res.success
    # Peak Python heap allocations stay well under 10 MiB (no Python pixel list or duplicate buffer)
    assert peak_bytes < 10 * 1024 * 1024
