"""Compatibility entry point; the supported launcher lives in mochi_model."""
from mochi_model.bootstrap import main

if __name__ == "__main__":
    raise SystemExit(main())
