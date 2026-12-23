"""Deployed API build marker.

`GET /api/health` returns this string, so "is the new build actually live?"
is a single field check instead of guessing from headers. Bump it together
with frontend/src/lib/site-version.ts on every release.
"""

API_VERSION = "2.17.19"
