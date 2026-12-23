#!/usr/bin/env python3
"""Import a browser-saved Prydwen Wuthering Waves character HTML page into custom_builds.json."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.echo_builder.prydwen import PrydwenRepository


def main() -> int:
    parser = argparse.ArgumentParser(description='Import browser-saved Prydwen character HTML into OK-WW cache.')
    parser.add_argument('slug', help='Character slug, e.g. jinhsi or the-shorekeeper')
    parser.add_argument('html_file', type=Path, help='Path to saved Prydwen HTML file')
    parser.add_argument(
        '--cache-dir',
        type=Path,
        default=Path('configs/echo_builder'),
        help='Directory containing custom_builds.json (default: configs/echo_builder)',
    )
    args = parser.parse_args()

    repo = PrydwenRepository(cache_dir=args.cache_dir, remote_snapshot_url=None)
    build = repo.import_prydwen_html_file(args.slug, args.html_file)
    print(f'Imported {build.name} ({build.slug}): {len(build.sonata_options)} sets, {len(build.substat_priority)} substats')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
