from pathlib import Path

import pytest

from buyorwait.data import Dataset, load_dataset

DATASET_ROOT = Path(__file__).resolve().parents[2] / "dataset"


@pytest.fixture(scope="session")
def ds() -> Dataset:
    return load_dataset(DATASET_ROOT, split="eval")


@pytest.fixture(scope="session")
def sds() -> Dataset:
    return load_dataset(DATASET_ROOT, split="samples")
