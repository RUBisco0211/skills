#!/usr/bin/env python3
"""Batch-friendly wrapper around the local `unlimited-svg-mlx` CLI.

Adds the things the raw CLI leaves to the caller:
  * defaults to the locally deployed Q8 checkpoint (no accidental 3.4GB re-download)
  * expands directories / globs into an image list
  * renames the CLI's UUID-named batch archives back to `<stem>.svg`
  * verifies every SVG and reports a summary table
  * optional PNG preview (qlmanage) for visual inspection

Only the standard library is used, so any python3 on PATH works.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_MODEL_DIR = Path.home() / "SelfHosted/unlimited-svg-mlx/models/q8"
RASTER_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic"}
SHAPES = {"path", "circle", "rect", "ellipse", "polygon", "polyline", "line"}
SVG_NS = "http://www.w3.org/2000/svg"


def find_cli():
    found = shutil.which("unlimited-svg-mlx")
    if found:
        return found
    fallback = Path.home() / ".local/bin/unlimited-svg-mlx"
    if fallback.is_file():
        return str(fallback)
    sys.exit(
        "unlimited-svg-mlx not found. Install it with pipx:\n"
        "  UV_INDEX_URL=https://pypi.org/simple pipx install unlimited-svg-mlx"
    )


def is_candidate(path, exclude_dirs):
    """A usable input image: raster format, not a generated preview, not our own output."""
    if path.suffix.lower() not in RASTER_EXTS:
        return False
    if path.stem.endswith("-preview"):
        return False
    resolved = path.resolve()
    return not any(parent in resolved.parents for parent in exclude_dirs)


def expand_inputs(raw, exclude_dirs=()):
    """Turn paths / directories / globs into an ordered list of unique images."""
    images, seen = [], set()
    for item in raw:
        path = Path(item).expanduser()
        if path.is_dir():
            candidates = sorted(p for p in path.rglob("*") if is_candidate(p, exclude_dirs))
        elif path.is_file():
            candidates = [path]
        else:
            candidates = sorted(
                p for p in path.parent.glob(path.name) if p.is_file() and is_candidate(p, exclude_dirs)
            )
            if not candidates:
                sys.exit(f"No image matched: {item}")
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved not in seen:
                seen.add(resolved)
                images.append(candidate)
    if not images:
        sys.exit("No input images found.")
    return images


def pick_target(image, outdir, force):
    """`<stem>.svg` next to the input unless -o was given; never clobber silently."""
    directory = Path(outdir).expanduser() if outdir else image.parent
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (image.stem + ".svg")
    if target.exists() and not force:
        index = 2
        while (directory / f"{image.stem}-{index}.svg").exists():
            index += 1
        target = directory / f"{image.stem}-{index}.svg"
    return target


def run_group(cli, group, args, archive_dir):
    cmd = [
        cli,
        "batch",
        *[str(image) for image in group],
        "--precision",
        args.precision,
        "--model-dir",
        str(Path(args.model_dir).expanduser()),
        "--batch-size",
        str(len(group)),
        "--output-dir",
        str(archive_dir),
        "--max-tokens",
        str(args.max_tokens),
        "--temperature",
        str(args.temperature),
    ]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    if args.full_head:
        cmd.append("--full-head")
    proc = subprocess.run(cmd, text=True, capture_output=True)
    produced = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].endswith(".svg"):
            produced[Path(parts[0]).resolve()] = Path(parts[1])
    return produced, proc


def inspect_svg(path):
    """Return (ok, shape_count, bytes, note)."""
    size = path.stat().st_size
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return False, 0, size, f"invalid XML: {exc}"
    shapes = sum(1 for el in root.iter() if el.tag.split("}")[-1] in SHAPES)
    note = "partial" if path.name.endswith(".partial.svg") else ""
    if shapes == 0 and not note:
        note = "no shapes"
    return True, shapes, size, note


def make_preview(svg, force):
    """Render a PNG next to the SVG with Quick Look; returns the path or None."""
    png = svg.with_name(svg.stem + "-preview.png")
    if png.exists() and not force:
        return png
    tmp = Path(tempfile.mkdtemp(prefix="svgify-preview-"))
    try:
        subprocess.run(
            ["qlmanage", "-t", "-s", "800", "-o", str(tmp), str(svg)],
            capture_output=True,
            text=True,
        )
        rendered = next(tmp.glob("*.png"), None)
        if rendered is None:
            return None
        shutil.move(str(rendered), png)
        return png
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def human(size):
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}GB"


def main():
    parser = argparse.ArgumentParser(
        description="Vectorize images to editable SVG with the local Unlimited-SVG MLX Q8 checkpoint."
    )
    parser.add_argument("images", nargs="+", help="image files, directories or globs")
    parser.add_argument("-o", "--output-dir", help="where to put SVGs (default: next to each input)")
    parser.add_argument(
        "--model-dir",
        default=str(DEFAULT_MODEL_DIR),
        help=f"local checkpoint directory (default: {DEFAULT_MODEL_DIR})",
    )
    parser.add_argument("--precision", choices=["q8", "bf16"], default="q8")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--max-tokens", type=int, default=30000)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--full-head", action="store_true", help="standard MLX vocab projection (slower)")
    parser.add_argument("--force", action="store_true", help="overwrite existing outputs")
    parser.add_argument("--preview", action="store_true", help="also render <stem>-preview.png via qlmanage")
    args = parser.parse_args()

    if args.batch_size < 1:
        sys.exit("--batch-size must be positive")
    model_dir = Path(args.model_dir).expanduser()
    if not model_dir.is_dir():
        sys.exit(
            f"Checkpoint not found: {model_dir}\n"
            "Download it once with: unlimited-svg-mlx fetch --precision q8 --source modelscope"
        )
    cli = find_cli()
    exclude_dirs = {Path(args.output_dir).expanduser().resolve()} if args.output_dir else set()
    images = expand_inputs(args.images, exclude_dirs)
    targets = {image.resolve(): pick_target(image, args.output_dir, args.force) for image in images}

    rows, failures = [], 0
    for start in range(0, len(images), args.batch_size):
        group = images[start : start + args.batch_size]
        archive_dir = Path(tempfile.mkdtemp(prefix="svgify-archive-"))
        try:
            produced, proc = run_group(cli, group, args, archive_dir)
            if proc.returncode not in (0, 1):
                sys.stderr.write(proc.stderr)
                sys.exit(f"unlimited-svg-mlx failed with exit code {proc.returncode}")
            for image in group:
                source = produced.get(image.resolve())
                if source is None or not source.exists():
                    failures += 1
                    rows.append((image, None, 0, 0, "no output"))
                    continue
                target = targets[image.resolve()]
                shutil.move(str(source), target)
                ok, shapes, size, note = inspect_svg(target)
                if not ok or note == "partial":
                    failures += 1
                rows.append((image, target, shapes, size, note if ok else note))
        finally:
            shutil.rmtree(archive_dir, ignore_errors=True)

    previews = {}
    if args.preview:
        for _, target, *_ in rows:
            if target is not None:
                previews[target] = make_preview(target, args.force)

    width = max(len(str(row[0])) for row in rows)
    for image, target, shapes, size, note in rows:
        status = f"{shapes} shapes" if target is not None else "-"
        detail = human(size) if target is not None else "-"
        flag = f"  [{note}]" if note else ""
        print(f"{str(image):<{width}}  ->  {target or '-'}  {status:>11}  {detail:>8}{flag}")
        if target in previews and previews[target] is not None:
            print(f"{'':<{width}}      preview: {previews[target]}")

    print(f"\n{len(rows) - failures}/{len(rows)} succeeded")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
