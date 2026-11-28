#!/usr/bin/env python3
"""Read GitLab CI/CD variables JSON on stdin and print them without their values.

Usage: glab api --paginate "projects/<id>/variables?per_page=100" | python3 variable_names.py

Accepts one JSON array or several concatenated ones (one per page). Prints a JSON list with only
key, protected, masked, hidden, environment_scope and variable_type, so values never reach the
output or the agent's context.
"""
import json
import sys

KEPT = ("key", "variable_type", "protected", "masked", "hidden", "environment_scope")


def parse_pages(text):
    decoder, items, position = json.JSONDecoder(), [], 0
    text = text.strip()
    while position < len(text):
        page, position = decoder.raw_decode(text, position)
        items.extend(page if isinstance(page, list) else [page])
        while position < len(text) and text[position].isspace():
            position += 1
    return items


def strip_values(items):
    return [{key: item[key] for key in KEPT if key in item} for item in items if isinstance(item, dict)]


def main():
    try:
        items = parse_pages(sys.stdin.read())
    except ValueError:
        print("ERROR: input is not GitLab variables JSON", file=sys.stderr)
        return 2
    print(json.dumps(strip_values(items), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
