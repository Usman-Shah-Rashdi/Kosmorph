import logging
from pathlib import Path
from typing import Any

from kosmorph.core.contracts import TaskContext, TaskResult
from kosmorph.core.registry import register_action
from kosmorph.core.safety import atomic_output, resolve_destination
from kosmorph.modules.converters.images import IMAGE_EXTENSIONS

logger = logging.getLogger(__name__)

# ``img.info`` keys that affect how the image renders. Everything else in
# ``img.info`` is private metadata (EXIF, XMP, IPTC, PNG text chunks, comments)
# and is dropped when stripping is requested.
_RENDER_INFO_KEYS = frozenset({
    "icc_profile",   # colour management
    "transparency",  # palette alpha / transparent colour key
    "dpi",           # print sizing
    "duration",      # animated formats
    "loop",          # animated formats
    "background",    # animated / palette formats
})


def _strip_metadata_in_place(img: Any) -> bytes | None:
    """Drop private metadata from ``img.info`` in place, keeping render keys.

    Pillow only serializes the info keys it knows about for the output format,
    so mutating ``img.info`` is sufficient: no pixel buffer is copied and no
    second full-size image is allocated.

    Returns the preserved ICC profile bytes when the source had one.
    """
    icc_profile = img.info.get("icc_profile")
    for key in list(img.info):
        if key not in _RENDER_INFO_KEYS:
            img.info.pop(key, None)
    return icc_profile if isinstance(icc_profile, bytes) else None


@register_action(
    id="image.optimize",
    name="Resize, Compress & Strip EXIF Metadata",
    category="Image Utilities",
    description="Batch resize images, reduce file size, and strip private EXIF metadata.",
    input_extensions=IMAGE_EXTENSIONS,
    supports_dry_run=True,
)
def optimize_images(
    ctx: TaskContext,
    paths: list[str | Path],
    max_width: int | None = None,
    quality: int = 85,
    strip_metadata: bool = True,
) -> TaskResult:
    from PIL import Image, PngImagePlugin

    outputs: list[Path] = []
    errors: list[str] = []
    total = len(paths)

    for idx, raw_path in enumerate(paths, start=1):
        if ctx.is_cancelled():
            break
        src = Path(raw_path)
        ctx.report(idx, total, f"Optimizing {src.name}")
        dest = resolve_destination(src.with_name(f"{src.stem}_opt{src.suffix}"), ctx.conflict_policy)
        if dest is None:
            continue
        if ctx.dry_run:
            outputs.append(dest)
            continue

        try:
            with Image.open(src) as opened:
                src_format = opened.format or src.suffix.lstrip(".").upper()
                fmt = "JPEG" if src_format.upper() == "JPG" else src_format.upper()
                img = opened

                if max_width and img.width > max_width:
                    ratio = max_width / float(img.width)
                    new_height = max(1, int(img.height * ratio))
                    icc_before = img.info.get("icc_profile")
                    img = img.resize((max_width, new_height), Image.Resampling.LANCZOS)
                    if icc_before and "icc_profile" not in img.info:
                        img.info["icc_profile"] = icc_before

                save_kwargs: dict[str, Any] = {"format": fmt, "quality": quality, "optimize": True}
                if strip_metadata:
                    icc_profile = _strip_metadata_in_place(img)
                    if icc_profile:
                        save_kwargs["icc_profile"] = icc_profile
                    if fmt == "PNG":
                        save_kwargs["pnginfo"] = PngImagePlugin.PngInfo()
                    elif fmt in {"JPEG", "WEBP", "TIFF"}:
                        save_kwargs["exif"] = b""
                else:
                    if "exif" in img.info:
                        save_kwargs["exif"] = img.info["exif"]
                    if "icc_profile" in img.info:
                        save_kwargs["icc_profile"] = img.info["icc_profile"]

                with atomic_output(dest) as tmp:
                    img.save(tmp, **save_kwargs)
            outputs.append(dest)
        except Exception as exc:  # noqa: BLE001 - per-file isolation: one corrupt image must not abort batch
            logger.warning("Failed to optimize %s: %s", src, exc)
            errors.append(f"{src.name}: {exc}")

    return TaskResult(
        success=len(errors) == 0,
        message=f"Optimized {len(outputs)} image(s).",
        outputs=outputs,
        errors=errors,
    )
