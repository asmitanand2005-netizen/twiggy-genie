"""The rules on their own, with no server or database."""

import pytest

from app import geo, rules
from app.config import to_async_url
from tests.helpers import RESTAURANTS


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (["Peanuts"], {"peanut"}),
        (["groundnut", "MILK"], {"peanut", "dairy"}),
        (["tree-nuts"], {"tree_nut"}),
        (["Tree_Nut"], {"tree_nut"}),
        (["nuts"], {"peanut", "tree_nut"}),
        (["prawns and eggs"], {"shellfish", "egg"}),
        (["peanut allergy"], {"peanut"}),
        (["no dairy"], {"dairy"}),
        (["peanut butter"], {"peanut", "dairy"}),
        (["Sesame"], {"sesame"}),
        (["none", ""], set()),
    ],
)
def test_allergen_words(words, expected):
    assert rules.normalise_allergens(words) == expected


def test_only_the_eight_injected_descriptions_change():
    changed = {
        r["id"] for r in RESTAURANTS.values() if rules.clean_description(r["description"])[1]
    }
    assert changed == {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def test_travel_time_by_hand():
    # 0.1 degrees of latitude is 11.12 km; x 1.3 = 14.46 km; at 25 km/h = 34.7 minutes.
    assert geo.travel_minutes((12.9, 77.6), (13.0, 77.6)) == 35


def test_neon_url_works_with_asyncpg():
    url = "postgresql://u:p@host.neon.tech/db?sslmode=require&channel_binding=require"
    assert to_async_url(url) == "postgresql+asyncpg://u:p@host.neon.tech/db?ssl=require"
