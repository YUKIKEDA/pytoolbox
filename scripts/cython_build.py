"""Compile pytoolbox and pytoolbox_gui modules into Cython .pyd extensions."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from Cython.Build import cythonize  # type: ignore[import-not-found]
from setuptools import Extension, setup  # type: ignore[import-not-found]


def _collect_extensions(src_root: Path, package_name: str) -> list[Extension]:
    """Collect Extension objects for all non-init Python modules in a package.

    Args:
        src_root: Path to the package ``src`` directory.
        package_name: Top-level Python package name (e.g. ``"pytoolbox"``).

    Returns:
        List of setuptools ``Extension`` definitions using relative source paths.
    """
    pkg_dir = src_root / package_name
    extensions: list[Extension] = []
    for py_file in sorted(pkg_dir.rglob("*.py")):
        if py_file.name == "__init__.py":
            continue
        rel = py_file.relative_to(src_root)
        mod_name = ".".join(rel.with_suffix("").parts)
        extensions.append(Extension(mod_name, [str(rel)]))
    return extensions


def _copy_package_assets(src_root: Path, package_name: str, dest_site_packages: Path) -> None:
    """Copy ``__init__.py`` and non-Python assets into destination site-packages.

    Args:
        src_root: Path to the package ``src`` directory.
        package_name: Top-level Python package name.
        dest_site_packages: Target ``Lib/site-packages`` directory.
    """
    src_pkg = src_root / package_name
    dest_pkg = dest_site_packages / package_name
    dest_pkg.mkdir(parents=True, exist_ok=True)
    for item in src_pkg.rglob("*"):
        if item.is_dir():
            continue
        if "__pycache__" in item.parts or item.suffix in {".pyc", ".pyo", ".c"}:
            continue
        if item.suffix == ".py" and item.name != "__init__.py":
            continue
        rel = item.relative_to(src_pkg)
        target = dest_pkg / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)


def build_packages(repo_root: Path, dest_site_packages: Path) -> None:
    """Compile both workspace packages into ``dest_site_packages``.

    Args:
        repo_root: Repository root directory.
        dest_site_packages: Target ``Lib/site-packages`` directory.
    """
    package_specs = [
        (repo_root / "packages" / "pytoolbox" / "src", "pytoolbox"),
        (repo_root / "packages" / "pytoolbox-gui" / "src", "pytoolbox_gui"),
    ]

    with tempfile.TemporaryDirectory(prefix="ptb_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        stage_src = tmp_path / "s"
        stage_src.mkdir(parents=True, exist_ok=True)

        for src_root, pkg_name in package_specs:
            pkg_stage = stage_src / pkg_name
            shutil.copytree(src_root / pkg_name, pkg_stage)

            saved_cwd = Path.cwd()
            saved_argv = sys.argv
            try:
                os.chdir(stage_src)
                extensions = _collect_extensions(Path(), pkg_name)
                ext_modules = cythonize(
                    extensions,
                    build_dir=f"../c/{pkg_name}",
                    compiler_directives={"language_level": "3"},
                    quiet=True,
                )
                sys.argv = [
                    "cython_build.py",
                    "build_ext",
                    "--build-lib",
                    str(dest_site_packages),
                    "--build-temp",
                    str(tmp_path / "o" / pkg_name),
                ]
                setup(name=pkg_name, ext_modules=ext_modules)
            finally:
                os.chdir(saved_cwd)
                sys.argv = saved_argv

            _copy_package_assets(src_root, pkg_name, dest_site_packages)


def main() -> int:
    """CLI entrypoint for Cython compilation."""
    parser = argparse.ArgumentParser(
        description="Compile pytoolbox and pytoolbox_gui into Cython extensions."
    )
    parser.add_argument("--repo-root", type=Path, required=True, help="Repository root path.")
    parser.add_argument(
        "--dest",
        type=Path,
        required=True,
        help="Destination site-packages directory.",
    )
    args = parser.parse_args()
    build_packages(args.repo_root.resolve(), args.dest.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
