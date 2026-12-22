"""Play styles: grouping of OP.GG's item builds, matching rune pages, page parsing, ARAM composition, library."""

from __future__ import annotations

import asyncio
import json

import pytest
from conftest import make_build

from lolbuilds.app.server import Controller
from lolbuilds.cache import BuildCache
from lolbuilds.config import Config
from lolbuilds.ddragon import ChampionCatalog, ItemCatalog, StaticData
from lolbuilds.live import LiveBuilds
from lolbuilds.sources import BuildSourceError
from lolbuilds.sources.opgg import OpggSource
from lolbuilds.sources.opgg_pages import parse_items, parse_runes

# Data Dragon 16.24 tags: id -> (tags, maps, transforms further)
ITEMS = {
    1055: ("Damage", "11 12"), 1086: ("AttackSpeed", "11"), 2003: ("Consumable", "11 12"), 1042: ("AttackSpeed", "11 12"),
    1037: ("Damage", "11 12"), 3134: ("Damage ArmorPenetration", "11 12"), 3070: ("Mana ManaRegen", "11 12"),
    2510: ("Health AttackSpeed SpellDamage OnHit", "11 12"), 3004: ("Damage Mana OnHit", "11 12"),
    3006: ("AttackSpeed Boots", "11 12"), 3008: ("LifeSteal Boots", "11 12"), 3020: ("Boots MagicPenetration", "11 12"),
    3047: ("Armor Boots", "11 12"), 3158: ("Boots CooldownReduction", "11 12"), 3026: ("Armor Damage", "11"),
    3031: ("CriticalStrike Damage", "11 12"), 3073: ("Health Damage AttackSpeed", "11 12"),
    3085: ("CriticalStrike AttackSpeed OnHit", "11 12"), 3087: ("Damage AttackSpeed SpellDamage OnHit", "11 12"),
    3091: ("SpellBlock AttackSpeed OnHit", "11 12"), 3095: ("Damage CriticalStrike AttackSpeed", "11 12"),
    3115: ("AttackSpeed SpellDamage OnHit", "11 12"), 3124: ("Damage AttackSpeed SpellDamage OnHit", "11 12"),
    3142: ("Damage ArmorPenetration", "11 12"), 3153: ("Damage AttackSpeed LifeSteal OnHit", "11 12"),
    3157: ("Armor SpellDamage", "11 12"), 3302: ("Damage AttackSpeed OnHit MagicPenetration ArmorPenetration", "11 12"),
    3508: ("Damage CriticalStrike ManaRegen OnHit", "11 12"), 3814: ("Health Damage ArmorPenetration", "11 12"),
    4633: ("Health SpellDamage", "11 12"), 4645: ("SpellDamage MagicPenetration", "11 12"),
    6672: ("Damage AttackSpeed OnHit", "11 12"), 6676: ("Damage CriticalStrike ArmorPenetration", "11 12"),
    6694: ("Damage ArmorPenetration", "11 12"), 6697: ("Damage ArmorPenetration", "11"), 126697: ("Damage ArmorPenetration", "12"),
    3071: ("Health Damage ArmorPenetration OnHit", "11 12"), 3078: ("Health Damage AttackSpeed OnHit", "11 12"),
    6333: ("Armor Damage", "11 12"), 3190: ("Health SpellBlock Armor", "11 12"), 2065: ("SpellDamage ManaRegen", "11 12"),
}
COMPONENTS = {1042, 1037, 3134, 3070}


def catalog() -> ItemCatalog:
    return ItemCatalog.from_ddragon({"data": {
        str(i): {"name": str(i), "tags": tags.split(), "into": ["1"] if i in COMPONENTS else [],
                 "gold": {"total": 3000 if i > 2500 else 400, "purchasable": True},
                 "maps": {m: m in maps.split() for m in ("11", "12")}}
        for i, (tags, maps) in ITEMS.items()}})


# (ids, games, winrate %) read on op.gg, patch 16.24
BUILDS = {
    ("varus", "aram"): [((3087, 3124, 3302), 33, 72.7), ((6676, 3042, 6694), 24, 37.5), ((3134, 126697, 3042, 6676), 14, 64.3),
                        ((3153, 3124, 3302), 13, 53.9), ((3134, 126697, 3042, 6694), 10, 40.0)],
    ("varus", "adc"): [((3087, 3124, 3302), 13052, 54.2), ((3070, 3142, 3042, 3814), 1447, 50.9), ((3087, 3124, 2510), 935, 51.0),
                       ((3153, 3124, 3302), 640, 51.4), ((3142, 3042, 3814), 404, 50.7)],
    ("varus", "top"): [((3087, 3124, 3302), 184, 59.2), ((3073, 2510, 4633), 144, 47.2), ((3073, 2510, 3157), 130, 48.5),
                       ((2510, 3115, 3157), 126, 59.5), ((3073, 3124, 3302), 86, 39.5)],
    ("vayne", "aram"): [((3153, 3124, 3302), 29, 51.7), ((3153, 3124, 3091), 14, 71.4)],
    ("vayne", "adc"): [((3153, 3124, 3302), 9440, 55.5), ((6672, 3124, 3302), 4665, 54.9), ((3508, 3095, 3031), 3368, 54.8)],
    ("vayne", "top"): [((3153, 3124, 3302), 1464, 55.7), ((3073, 3508, 3095), 935, 59.6)],
}
TOTALS = {("varus", "aram"): 420, ("varus", "adc"): 25500, ("varus", "top"): 2434, ("vayne", "aram"): 199,
          ("vayne", "adc"): 43600, ("vayne", "top"): 11236}
BOOTS = {"aram": [(3006, 24867), (3158, 10737)], "adc": [(3006, 13496), (3008, 13424)], "top": [(3047, 1910), (3020, 617), (3006, 585)]}
STARTERS = {"aram": [((3070, 3134), 208), ((1037, 1042, 1042), 68)], "adc": [((1086, 2003, 2003), 506)], "top": [((1086, 2003, 2003), 81)]}
PAGES = {  # (keystone, primary, secondary, games, share, winrate)
    ("varus", "aram"): [(8128, 8100, 8000, 17878, .346, .509), (8005, 8000, 8100, 10528, .2037, .5409), (8008, 8000, 8100, 5624, .1088, .5989)],
    ("varus", "adc"): [(8008, 8000, 8300, 27955, .6207, .5032), (8229, 8200, 8300, 6420, .1425, .4762), (8005, 8000, 8300, 3877, .0861, .5331)],
    ("varus", "top"): [(8005, 8000, 8400, 2928, .523, .4829), (8008, 8000, 8400, 797, .1424, .4492)],
    ("vayne", "aram"): [(8008, 8000, 8100, 18492, .567, .4887), (8005, 8000, 8100, 6327, .194, .4754)],
    ("vayne", "adc"): [(8008, 8000, 8400, 37066, .5491, .5004), (8005, 8000, 8100, 7887, .1168, .4964)],
    ("vayne", "top"): [(8008, 8000, 8400, 11370, .5058, .4939), (8005, 8000, 8400, 2161, .0961, .4984)],
}


def flight(*objects: object) -> str:
    """A Next.js page: the payload is cut into string chunks at arbitrary places."""
    text = "\n".join(f"{i:x}:{json.dumps(o, separators=(chr(44), chr(58)))}" for i, o in enumerate(objects))
    chunks = [text[i:i + 700] for i in range(0, len(text), 700)]
    return "<html>" + "".join(f"<script>self.__next_f.push([1,{json.dumps(c)}])</script>" for c in chunks) + "</html>"


def items_page(champ: str, role: str) -> str:
    total = TOTALS[champ, role]

    def table(rows, key):
        return ["$", "$L6b", None, {"data": [{"ids": list(ids), "pick_rate": play / total * 100, "play": play, "win_rate": wr, key: []}
                                             for ids, play, wr in rows], "mode": "ranked"}]

    singles = [((i,), 100 - k, 50.0) for k, i in enumerate((3087, 3153, 6676, 3085, 3157, 3026, 3091, 6697))]
    return flight(table(BUILDS[champ, role], "metaBuildItems"), table([((i,), n, 50.0) for i, n in BOOTS[role]], "metaItem"),
                  table([(ids, n, 50.0) for ids, n in STARTERS[role]], "metaStarterItems"), table([((3190,), 3, 50.0)], "metaItem"),
                  table(singles, "metaItem"))


def runes_page(champ: str, role: str) -> str:
    pages = [{"id": ks, "play": play, "pick_rate": share, "builds": [
        "$69:props:data:0",  # unresolved reference: ignored
        {"id": ks, "play": 100, "win": round(100 * wr), "importClientData": {
            "primaryStyleId": primary, "subStyleId": sub, "selectedPerkIds": [ks, 1, 2, 3, 4, 5, 5005, 5008, 5001]}}]}
        for ks, primary, sub, play, share, wr in PAGES[champ, role]]
    return flight({"rune_pages": pages, "all_builds": []})


class Pages:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down = False

    def get(self, path: str, params=None) -> str:
        self.calls.append(path)
        if self.down:
            raise BuildSourceError("HTTP 404")
        parts = path.split("/")
        champ, kind = (parts[2], parts[3]) if parts[0] == "modes" else (parts[1], parts[2])
        role = "aram" if parts[0] == "modes" else parts[3]
        return items_page(champ, role) if kind == "items" else runes_page(champ, role)

    def close(self) -> None:
        pass


class Source(OpggSource):
    """Real page reading and grouping; the single MCP build and the lanes are canned."""

    def __init__(self, settings) -> None:
        champs = ChampionCatalog(by_key={110: "Varus", 67: "Vayne", 350: "Yuumi"}, names={"Varus": "Varus", "Vayne": "Vayne", "Yuumi": "Yuumi"})
        super().__init__(StaticData("16.24.1", champs, catalog()), settings, client=object(), pages=Pages())
        self.builds: list[str] = []

    def roles(self):
        return {"Varus": {"bottom": .89, "top": .11, "middle": .01}, "Vayne": {"bottom": .73, "top": .27}, "Yuumi": {"utility": .99}}

    def fetch_build(self, champion, role):
        self.builds.append(f"{champion} {role}")
        key = self.static.champions.key_of(champion)
        return make_build(champion=champion, champion_id=key, role=role, source="opgg", spells=[4, 6] if role == "aram" else [4, 21],
                          itemSet={"title": "t", "associatedChampions": [key], "associatedMaps": [12 if role == "aram" else 11], "blocks": []},
                          details={"skills": ["Q", "W"], "spells": {"games": 9, "winrate": .5, "pick_rate": .5}})


@pytest.fixture
def ctrl(tmp_path):
    c = Controller(Config(cache_dir=tmp_path))
    c.live = LiveBuilds(c.cfg, c.cache, source=Source(c.cfg.opgg))
    c.champions = c.live.source.static.champions
    return c


def core(variant) -> list[int]:
    return next([int(i["id"]) for i in b["items"]] for b in variant["blocks"] if b["key"] == "core")


def summary(build) -> list[tuple]:
    return [(v["style"], v["tags"][0], v["perks"][0], core(v)) for v in build.variants]


def test_varus_in_aram_gets_its_three_builds_without_mixing_them(ctrl):
    build = ctrl.live.styled_build("Varus", "aram")
    assert summary(build) == [
        ("lethality", "Build ARAM", 8128, [6676, 3004, 6694]),  # Manamune is what the shop sells
        ("onhit", "Build ARAM", 8008, [3087, 3124, 3302]),  # no longer Dark Harvest with on-hit items
        ("ap", "Build Top", 8005, [3073, 2510, 4633]),
    ]
    assert build.perks[0] == 8128 and build.itemSet["associatedMaps"] == [12]
    boots = [next(b["items"][0]["id"] for b in v["blocks"] if b["key"] == "boots") for v in build.variants]
    assert boots == ["3158", "3006", "3020"]
    starters = [[i["id"] for b in v["blocks"] if b["key"] == "starter" for i in b["items"]] for v in build.variants]
    assert starters == [["3070", "3134"], ["1037", "1042"], []]  # no Doran's item in ARAM
    assert all(v["spells"] == [4, 6] for v in build.variants)
    assert not any(i["id"] in ("3026", "6697") for v in build.variants for b in v["blocks"] for i in b["items"])  # not sold there


def test_ranked_roles(ctrl):
    assert [s[:1] + s[2:] for s in summary(ctrl.live.styled_build("Varus", "bottom"))] == [
        ("onhit", 8008, [3087, 3124, 3302]), ("lethality", 8229, [3142, 3004, 3814])]
    assert [s[0] for s in summary(ctrl.live.styled_build("Varus", "top"))] == ["ap", "onhit"]
    assert [s[:1] + s[2:] for s in summary(ctrl.live.styled_build("Vayne", "bottom"))] == [
        ("onhit", 8008, [3153, 3124, 3302]), ("crit", 8008, [3508, 3095, 3031])]
    assert [(s[0], s[1]) for s in summary(ctrl.live.styled_build("Vayne", "aram"))] == [("onhit", "Build ARAM"), ("crit", "Build Top")]


def test_styles_are_read_once_a_day_and_again_on_refresh(ctrl):
    pages = ctrl.live.source.pages
    ctrl.live.styled_build("Varus", "bottom")
    ctrl.live.styled_build("Varus", "bottom")
    assert len(pages.calls) == 2
    page = ctrl.library_build(110, "bottom", refresh=True)
    assert len(pages.calls) == 4 and page["updated"] and ctrl.live.source.builds == ["Varus bottom"] * 2


def test_unreadable_pages_keep_the_single_build(ctrl):
    ctrl.live.source.pages.down = True
    build = ctrl.live.styled_build("Varus", "bottom")
    assert build and build.fetched_at and not build.styled_at
    ctrl.live.styled_build("Varus", "bottom")
    assert len(ctrl.live.source.pages.calls) == 1  # no hammering: next attempt later


# ARAM single items of op.gg, patch 16.24: id -> (games, pick %, winrate %). None is in a listed complete build.
LULU = {6655: (332, 10.07, 40.36), 3153: (223, 6.77, 44.39), 6672: (195, 5.92, 38.46), 3124: (138, 4.19, 44.2),
        4645: (107, 3.25, 39.25), 3165: (101, 3.06, 49.5)}
THRESH = {3087: (89, 1.9, 48.31), 3031: (69, 1.47, 28.99), 6676: (56, 1.19, 25.0), 3153: (47, 1.0, 31.91),
          3095: (44, .94, 27.27), 3091: (43, .92, 51.16), 6672: (30, .64, 30.0)}


def singles(rows):
    return [{"ids": [i], "play": n, "win": round(n * wr / 100), "pick_rate": pick / 100} for i, (n, pick, wr) in rows.items()]


def aram_variants(rows, listed, pages):
    from lolbuilds.sources.opgg import styled_variants

    items = catalog()
    for iid, tags in ((6655, "SpellDamage Mana"), (3165, "SpellDamage Health"),
                      (6617, "SpellDamage ManaRegen"), (3504, "SpellDamage ManaRegen")):
        items.items[iid] = type(items.items[3157])(iid, str(iid), True, False, False, frozenset(tags.split()))
    base = make_build(role="aram", source="opgg", spells=[4, 32], details={"skills": ["Q"]},
                      itemSet={"title": "t", "associatedChampions": [1], "associatedMaps": [12], "blocks": []})
    data = {"builds": [{"ids": listed, "play": 27, "win": 14, "pick_rate": .9}], "singles": singles(rows),
            "boots": [{"ids": [i], "play": n, "win": n // 2, "pick_rate": .1} for i, n in ((3158, 15207), (3006, 1856), (3020, 1445))],
            "starters": [{"ids": [3070], "play": 86, "win": 45, "pick_rate": .4}, {"ids": [1037, 1042, 1042], "play": 3, "win": 2, "pick_rate": .01}],
            "pages": [{"perks": [ks, 1, 2, 3, 4, 5, 5005, 5008, 5001], "primary": primary, "sub": 8100, "play": n, "win": round(n * wr), "pick_rate": pick}
                      for ks, primary, n, pick, wr in pages]}
    return styled_variants(data, base, items, "Build ARAM")


def test_aram_style_seen_only_in_the_single_items_is_assembled():
    lulu = aram_variants(LULU, [6617, 3504], [(8214, 8200, 14152, .5434, .4955), (8005, 8000, 3289, .1263, .3779)])
    assert [v["style"] for v in lulu] == ["support", "ap", "onhit"]
    onhit = lulu[2]
    assert core(onhit) == [3153, 6672, 3124] and onhit["perks"][0] == 8005 and onhit["tags"] == ["Build ARAM", "Assemblé"]
    assert next(b["items"][0]["id"] for b in onhit["blocks"] if b["key"] == "boots") == "3006"
    assert not lulu[0].get("assembled")


def test_assembled_style_without_a_suitable_page_uses_a_common_one():
    thresh = aram_variants(THRESH, [3190, 3190], [(8439, 8400, 15060, .3942, .5122)])
    assert [v["style"] for v in thresh] == ["tank", "onhit"]  # crit: too rarely played
    assert core(thresh[1]) == [3087, 3153, 3091] and thresh[1]["perks"][0] == 8008 and len(thresh[1]["perks"]) == 9
    assert thresh[1]["details"]["runes"]["fallback"]  # 89 games


def test_item_that_only_evolves_is_a_finished_one():
    def item(total, into=(), purchasable=True):
        return {"name": "x", "tags": [], "into": list(into), "gold": {"total": total, "purchasable": purchasable}}

    items = ItemCatalog.from_ddragon({"data": {"10": item(2250, ["11"]), "11": item(2250, purchasable=False),
                                               "12": item(1300, ["13"]), "13": item(3000)}})
    assert items.items[10].completed and not items.items[12].completed
    assert items.canonical(11) == 10


def test_split_from_an_older_version_is_done_again(ctrl):
    build = ctrl.live.styled_build("Varus", "bottom")
    build.styled_at = build.styled_at.split(":")[1]  # format before 0.6.11
    ctrl.live.cache.save(build)
    assert not ctrl.live.is_styled("Varus", "bottom")


def full_catalog() -> ItemCatalog:
    """Every suggested item, all sold on both maps but Guardian Angel (3026) and Hubris (6697, 126697 in ARAM)."""
    from lolbuilds.styles import SUGGESTED

    ids = {i for pool in SUGGESTED.values() for i in pool}
    return ItemCatalog.from_ddragon({"data": {
        str(i): {"name": str(i), "tags": ["Damage"], "gold": {"total": 3000}, "maps": {"11": i < 100000, "12": i not in (3026, 6697)}}
        for i in ids | {126697}}})


def test_suggestions_complete_every_style_on_both_maps():
    from lolbuilds.styles import EXCLUSIVE, STYLE_LABELS, SUGGESTED, suggested_for

    items = full_catalog()
    assert set(SUGGESTED) == set(STYLE_LABELS)
    for style, pool in SUGGESTED.items():
        for aram in (False, True):
            core = pool[:3]
            found = suggested_for(style, core, [], items, aram)
            assert len(found) >= 3 and not set(found) & set(core), (style, aram, found)
            for group in EXCLUSIVE:
                assert not (set(core) & group and set(found) & group)
    assert suggested_for("onhit", [3153, 6672, 3124], [3087], items, True) == [3302, 3091, 6665, 3046]  # Lulu
    assert 126697 in suggested_for("lethality", [3142], [], items, True) and 6697 in suggested_for("lethality", [3142], [], items, False)
    assert 6697 not in suggested_for("lethality", [126697], [], items, False)
    assert suggested_for("onhit", [3153, 6672, 3124], [1, 2, 3, 4, 5], items, True) == []


def test_suggested_items_have_their_own_block(ctrl):
    for role in ("bottom", "aram"):
        for v in ctrl.live.styled_build("Varus", role).variants:
            keys = [b["key"] for b in v["blocks"]]
            assert keys.count("suggested") <= 1 and keys[-1] == "consumables"
            other = {i["id"] for b in v["blocks"] if b["key"] != "suggested" for i in b["items"]}
            assert not other & {i["id"] for b in v["blocks"] if b["key"] == "suggested" for i in b["items"]}
    keys = [b["key"] for v in ctrl.live.styled_build("Varus", "aram").variants for b in v["blocks"]]
    assert "suggested" in keys


def test_item_styles():
    from lolbuilds.styles import build_style

    items = catalog()
    assert build_style([3078, 3071, 6333], items) == "fighter"
    assert build_style([3190, 2065, 2065], items) == "support"
    assert build_style([3087, 2510, 3157], items) == "ap"
    assert build_style([6676, 3031, 3095], items) == "crit"
    assert build_style([], items) is None


def test_on_hit_options_leave_out_lethality_items():
    from lolbuilds.styles import group_builds, situational_for

    rows = [{"ids": ids, "play": n, "win": n // 2, "pick_rate": n / 50} for ids, n in
            [([3087, 3124, 3302], 33), ([3153, 3085, 3124, 6676, 3042], 6)]]
    group = group_builds(rows, catalog())[0]
    assert group.style == "onhit" and situational_for(group, [], catalog()) == [3153, 3085, 3124]


def test_support_start_includes_the_quest_item():
    from lolbuilds.styles import with_support_item

    items = ItemCatalog.from_ddragon({"data": {"3865": {"name": "World Atlas", "tags": ["GoldPer"], "gold": {"total": 400}}}})
    assert with_support_item({"ids": [2003, 2003]}, items)["ids"] == [3865, 2003, 2003]
    assert with_support_item({"ids": [2003]}, catalog())["ids"] == [2003]


def test_pages_without_data_are_errors():
    with pytest.raises(BuildSourceError):
        parse_items("<html></html>", lambda i: False)
    with pytest.raises(BuildSourceError):
        parse_runes("<html></html>")


def test_library_lists_every_champion_once_and_opens_on_the_main_lane(ctrl):
    rows = ctrl.champion_list()
    assert [(r["champion"], r["roles"]) for r in rows] == [("Varus", ["top", "bottom"]), ("Vayne", ["top", "bottom"]), ("Yuumi", ["utility"])]
    page = ctrl.library_build(110, "")
    assert page["role"] == "bottom" and page["roles"] == ["top", "bottom", "aram"]  # no 1 % mid
    assert ctrl.state["current"] is None


def test_preference_follows_the_style_not_the_rank(ctrl):
    build = ctrl.live.styled_build("Varus", "bottom")
    ctrl.prefs.data["preferred"]["Varus_bottom"] = "lethality"
    assert ctrl._preferred_index(build) == 1
    ctrl.prefs.data["preferred"]["Varus_bottom"] = 1  # index remembered before styles existed
    assert ctrl._preferred_index(build) == 0


def test_cached_library_works_offline(tmp_path):
    c = Controller(Config(cache_dir=tmp_path), demo=True)
    c.champions = ChampionCatalog(by_key={103: "Ahri"}, names={"Ahri": "Ahri"})
    BuildCache(c.cache.root).save(make_build())
    page = c.library_build(103, "")
    assert page["role"] == "middle" and page["build"] and page["updated"] is None
    assert asyncio.run(asyncio.to_thread(c.champion_list))[0]["roles"] == ["middle"]
