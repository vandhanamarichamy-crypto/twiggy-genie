
import json
from pathlib import Path

# Locate the project's dataset folder
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = PROJECT_ROOT / "dataset"


def load_json(filename: str):
    """Read a JSON file and return its contents."""

    file_path = DATASET_DIR / filename

    if not file_path.exists():
        raise FileNotFoundError(
            f"Dataset file not found: {file_path}"
        )

    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def load_restaurants():
    """Load all restaurant records."""
    return load_json("restaurants.json")


def load_dishes():
    """Load all dish records."""
    return load_json("dishes.json")


def load_intents():
    """Load competition evaluation intents."""
    return load_json("intents.json")
