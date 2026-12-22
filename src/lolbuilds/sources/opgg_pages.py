"""Public OP.GG champion pages: every popular item build and rune page (the MCP server only returns the first one).

`/items` and `/runes` are Next.js pages; their data sits in `self.__next_f.push([1,"..."])` chunks. Tables are found by
their keys (`metaBuildItems`, `metaItem`, `rune_pages`...), not by position in the stream, whose ids change.
Any unexpected answer raises `BuildSourceError`: the caller keeps the single MCP build.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterator
from typing import Any

import httpx

from .base import BuildSourceError, SourceUnavailableError

log = logging.getLogger(__name__)

SITE_URL = "https://op.gg/lol"
USER_AGENT = "Mozilla/5.0 (compatible; lolbuilds)"
_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
_TABLE = re.compile(r'\{\s*"data"\s*:\s*\[\s*\{\s*"ids"')
_PAGES = re.compile(r'"rune_pages"\s*:\s*\[')


def flight_text(html: str) -> str:
    """Concatenated Next.js payload of a page."""
    try:
        return "".join(json.loads(f'"{chunk}"') for chunk in _CHUNK.findall(html))
    except ValueError as exc:
        raise BuildSourceError("page OP.GG illisible") from exc


def _tables(text: str) -> Iterator[list[dict[str, Any]]]:
    decoder = json.JSONDecoder()
    for m in _TABLE.finditer(text):
        try:
            obj, _ = decoder.raw_decode(text, m.start())
        except ValueError:
            continue
        yield [row for row in obj["data"] if isinstance(row, dict)]


def _row(row: dict[str, Any]) -> dict[str, Any]:
    play = int(row.get("play") or 0)
    # On this page rates are percentages and wins are not given.
    return {"ids": [int(i) for i in row.get("ids") or []], "play": play,
            "win": round(play * float(row.get("win_rate") or 0) / 100), "pick_rate": float(row.get("pick_rate") or 0) / 100}


def parse_items(html: str, is_boots: Any) -> dict[str, list[dict[str, Any]]]:
    """{builds, boots, starters, singles}: rows {ids, play, win, pick_rate}. `is_boots(item_id)` tells the two
    single-item tables apart."""
    result: dict[str, list[dict[str, Any]]] = {"builds": [], "boots": [], "starters": [], "singles": []}
    for table in _tables(flight_text(html)):
        first = table[0]
        if "metaBuildItems" in first:
            key = "builds"
        elif "metaStarterItems" in first:
            key = "starters"
        elif "metaItem" in first:
            # Support pages have one more table (the quest item): the single items are the longest one.
            boots = sum(1 for r in table if r.get("ids") and is_boots(int(r["ids"][0])))
            key = "boots" if boots * 2 > len(table) else "singles"
        else:
            continue
        if len(table) > len(result[key]):
            result[key] = [_row(r) for r in table]
    if not result["builds"]:
        raise BuildSourceError("page OP.GG sans builds d'items")
    return result


def parse_runes(html: str) -> list[dict[str, Any]]:
    """Rune pages with their most played variant: {perks (9 ids), primary, sub, play, win, pick_rate}.

    `play`, `win` and `pick_rate` are those of the whole page (all variants)."""
    text = flight_text(html)
    decoder = json.JSONDecoder()
    for m in _PAGES.finditer(text):
        try:
            raw, _ = decoder.raw_decode(text, m.end() - 1)
        except ValueError:
            continue
        pages = []
        for page in raw:
            builds = page.get("builds") if isinstance(page, dict) else None
            options = [b for b in builds if isinstance(b, dict)] if isinstance(builds, list) else []
            for b in sorted(options, key=lambda b: b.get("play") or 0, reverse=True):
                data = b.get("importClientData")
                perks = data.get("selectedPerkIds") if isinstance(data, dict) else None
                if not isinstance(perks, list) or len(perks) != 9:
                    continue
                play = int(page.get("play") or b.get("play") or 0)
                known = [o for o in options if o.get("play")]
                total = sum(o["play"] for o in known)
                rate = sum(o.get("win") or 0 for o in known) / total if total else 0
                pages.append({"perks": [int(p) for p in perks], "primary": int(data["primaryStyleId"]),
                              "sub": int(data["subStyleId"]), "play": play, "win": round(play * rate),
                              "pick_rate": float(page.get("pick_rate") or 0)})
                break
        if pages:
            return pages
    raise BuildSourceError("page OP.GG sans runes")


class OpggPages:
    """Plain HTTP reader with the same request spacing as the MCP client."""

    def __init__(self, interval: float = 0.5, http: httpx.Client | None = None, url: str = SITE_URL) -> None:
        self.url = url
        self.interval = interval
        self.http = http or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        self._last = 0.0

    def get(self, path: str, params: dict[str, str] | None = None) -> str:
        delay = self._last + self.interval - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        try:
            resp = self.http.get(f"{self.url}/{path}", params=params)
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(f"OP.GG injoignable : {exc}") from exc
        finally:
            self._last = time.monotonic()
        if resp.status_code != 200:
            error = SourceUnavailableError if resp.status_code in (403, 429) or resp.status_code >= 500 else BuildSourceError
            raise error(f"OP.GG HTTP {resp.status_code} ({path})")
        return resp.text

    def close(self) -> None:
        self.http.close()
