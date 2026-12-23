"""CLI entry point for Margin Notes (placeholder stub)."""

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="marginnotes",
        description="Margin Notes — Rich English newsletter + 60-90s English Shorts + Desktop Web App pipeline",
    )
    parser.add_argument("--version", action="version", version="marginnotes 0.1.0")
    parser.parse_args()


if __name__ == "__main__":
    main()
