import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "examples"))


@pytest.fixture(scope="session")
def samples(tmp_path_factory):
    import make_samples
    d = tmp_path_factory.mktemp("samples")
    make_samples.HERE = d
    make_samples.logo(); make_samples.cartoon(); make_samples.photo_like()
    return d
