"""The agent's "workspace": the files it is allowed to see.

Every visitor gets their own Workspace, kept in their browser session.
It starts with copies of the built-in sample files, and visitors can add
their own uploads. Nothing is ever written to the server's disk, so
"deleting" a file only removes it from this visitor's session.
"""

from pathlib import Path

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"

# Keep uploads small so a public demo can't be abused (5 MB).
MAX_FILE_BYTES = 5 * 1024 * 1024
ALLOWED_SUFFIXES = {".csv", ".txt", ".md"}


class Workspace:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    @classmethod
    def with_samples(cls) -> "Workspace":
        ws = cls()
        for path in sorted(SAMPLES_DIR.iterdir()):
            if path.suffix in ALLOWED_SUFFIXES:
                ws.files[path.name] = path.read_bytes()
        return ws

    def add(self, name: str, data: bytes) -> None:
        """Add an uploaded file, after checking its type and size."""
        name = Path(name).name  # strip any folder parts like "../"
        if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
            raise ValueError(f"Only {', '.join(sorted(ALLOWED_SUFFIXES))} files are allowed.")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("File is larger than 5 MB.")
        self.files[name] = data

    def get_text(self, name: str) -> str:
        if name not in self.files:
            raise FileNotFoundError(
                f"No file named '{name}'. Available: {', '.join(self.files) or 'none'}"
            )
        return self.files[name].decode("utf-8", errors="replace")

    def remove(self, name: str) -> None:
        if name not in self.files:
            raise FileNotFoundError(f"No file named '{name}'.")
        del self.files[name]
