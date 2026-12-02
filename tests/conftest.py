"""Testy core importują moduły bez ładowania Home Assistant."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "custom_components" / "heating_schedule" / "core"


def _load_core() -> None:
    if "hs_core" in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(
        "hs_core", CORE / "__init__.py", submodule_search_locations=[str(CORE)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["hs_core"] = module
    spec.loader.exec_module(module)


_load_core()
