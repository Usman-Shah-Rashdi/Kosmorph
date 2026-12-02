"""Reproducible large-image RSS benchmark for metadata stripping."""

from __future__ import annotations

from tempfile import TemporaryDirectory
from pathlib import Path

from PIL import Image, PngImagePlugin

from kosmorph.core.contracts import TaskContext
from kosmorph.modules.image_tools.editor import optimize_images

IMAGE_SIZE = (6000, 4000)


def main() -> None:
    with TemporaryDirectory(prefix="kosmorph-image-memory-") as temp_dir:
        source = Path(temp_dir) / "large.png"
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "metadata removal benchmark")
        Image.new("RGB", IMAGE_SIZE, color=(20, 120, 220)).save(
            source,
            format="PNG",
            pnginfo=metadata,
        )

        result = optimize_images(TaskContext(), paths=[source], strip_metadata=True)
        if not result.success:
            raise RuntimeError(f"Image optimization failed: {result.errors}")
        if len(result.outputs) != 1 or not result.outputs[0].is_file():
            raise RuntimeError("Image optimization did not produce its expected output.")

        with Image.open(result.outputs[0]) as output:
            if output.size != IMAGE_SIZE:
                raise RuntimeError(f"Unexpected output size: {output.size}")
            if "Comment" in output.info:
                raise RuntimeError("Private metadata was not removed from the output.")

        print(f"PASS: stripped metadata from a {IMAGE_SIZE[0]}x{IMAGE_SIZE[1]} RGB image.")
        print("Measure peak resident memory with: /usr/bin/time -v python scripts/benchmark_image_memory.py")


if __name__ == "__main__":
    main()
