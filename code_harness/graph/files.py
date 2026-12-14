"""One file boundary shared by parsing, dynamic reads and citation verification."""

import hashlib
import os
from pathlib import Path, PurePosixPath

LANGUAGES = {
    ".py": "python",
    ".tsx": "tsx",
    ".ts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
}
DOCS = {".md", ".mdx", ".markdown", ".rst"}
ALLOWED = LANGUAGES.keys() | DOCS | {".json", ".toml", ".yaml", ".yml", ".ini"}
LIMIT = 256 * 1024
SKIP = {
    ".git",
    ".cache",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
    "vendor",
    "__pycache__",
    ".next",
    "target",
    "secrets",
    "credentials",
    "config",
}


def allowed(name: str) -> bool:
    name = name.lower()
    return name not in SKIP and not name.startswith((".env", "credentials.", "secrets."))


def source_paths(root: Path):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if allowed(d) and not (Path(folder) / d).is_symlink())
        for name in sorted(files):
            if allowed(name) and Path(name).suffix.lower() in ALLOWED:
                yield (Path(folder) / name).relative_to(root).as_posix()


def read_source(root: Path, relative: str, pins: dict[str, str] | None = None) -> str | None:
    path = PurePosixPath(relative)
    if (
        not relative
        or path.as_posix() != relative
        or path.is_absolute()
        or "\\" in relative
        or ":" in relative
        or "\0" in relative
        or path.suffix.lower() not in ALLOWED
        or ".." in path.parts
        or (pins is not None and relative not in pins)
    ):
        return None
    try:
        file = root.resolve(strict=True)
        for part in path.parts:
            file /= part
            if not allowed(part) or file.is_symlink():
                return None
        if not file.is_file() or file.stat().st_size > LIMIT:
            return None
        with file.open("rb") as stream:
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT or b"\0" in data:
            return None
        if pins is not None and hashlib.sha256(data).hexdigest() != pins[relative]:
            return None
        return data.decode("utf-8")
    except (OSError, RuntimeError, UnicodeError):
        return None
