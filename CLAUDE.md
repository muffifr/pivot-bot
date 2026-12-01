# Notes for Claude

## Version numbers (pivot_app/__init__.py)
- Format X.Y.Z. It must go up every release, or the apps will not offer it.
- Small updates (fixes, small features, tweaks): bump ONLY the 3rd number (2.5.2 -> 2.5.3).
- Bump the 2nd number only for a big new feature, and ask the owner first. Never bump the 1st without asking.
- Publish with `python tools/release.py X.Y.Z "notes"`: a push to main that changes the version makes the GitHub Release.
