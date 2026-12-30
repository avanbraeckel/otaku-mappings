"""Command line: python -m mappings --out dist"""
import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from mappings.build import Options, build, write_github_output


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog='mappings', description='Build the Otaku mappings database.')
    parser.add_argument('--config', type=Path, default=Path('config'))
    parser.add_argument('--work', type=Path, default=Path('work'), help='downloads and caches kept between runs')
    parser.add_argument('--out', type=Path, default=Path('dist'))
    parser.add_argument('--previous', type=Path, help='last published database, to compare with')
    parser.add_argument('--release', help='release tag, today by default')
    parser.add_argument('--approve-changes', action='store_true', help='allow an unusually large change')
    parser.add_argument('--no-live-check', action='store_true', help='skip the AniList comparison')
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    now = datetime.now(timezone.utc)
    outcome = build(Options(
        config=args.config, work=args.work, out=args.out, previous=args.previous,
        release=args.release or now.strftime('%Y-%m-%d'), now=now,
        tmdb_key=os.environ.get('TMDB_API_KEY', '').strip() or None,
        live_check=not args.no_live_check, approve_changes=args.approve_changes))
    write_github_output(outcome)
    print((args.out / 'report.md').read_text(encoding='utf-8'))
    return 0 if outcome.ok else 1


if __name__ == '__main__':
    sys.exit(main())
