"""Allow running FoldPDF via `python -m foldpdf`."""

from .main import main

if __name__ == "__main__":
    raise SystemExit(main())
