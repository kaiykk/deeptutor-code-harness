"""python -m manifests.build_batch_200 inventory.yaml > manifests/batch_200.yaml

The YAML inventory is a mapping of max_cost_usd, timeout_sec and repos (can
exceed 200). Supply measured limits and verified SHAs, never placeholder pins.
Each repo needs all RepoSpec fields. The first primary language determines the
stratum. Domain rotation is best effort since the spec assigns no domain quotas.
"""

import argparse
from pathlib import Path

import yaml
from pydantic import TypeAdapter, ValidationError

from code_harness.batch.manifest import RepoSpec, _Loader, build_batch_200


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        inventory = yaml.load(args.inventory.read_text(encoding="utf-8"), Loader=_Loader)
        if not isinstance(inventory, dict) or set(inventory) != {
            "repos",
            "timeout_sec",
            "max_cost_usd",
        }:
            parser.error("expected repos, timeout_sec and max_cost_usd")
        repos = TypeAdapter(list[RepoSpec]).validate_python(inventory.pop("repos"))
        result = build_batch_200(repos, **inventory)
    except ValidationError as exc:
        parser.error(f"invalid inventory field at {exc.errors()[0]['loc']}")
    except (yaml.YAMLError, OSError, UnicodeError):
        parser.error("unreadable inventory")
    except ValueError as exc:
        parser.error(str(exc))
    print(yaml.safe_dump(result.model_dump(), sort_keys=False), end="")


if __name__ == "__main__":
    main()
