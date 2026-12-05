"""0.8.3 : la hauteur d'une tuile se règle de 1 à 8 rangées (3 au plus avant : les grandes tuiles étaient rabotées)."""

from foulee import views


def test_tile_heights_go_from_1_to_8_rows():
    spec = views.clean_spec({"tuiles": [{"type": "agenda", "w": 12, "h": 6}, {"type": "agenda", "w": 7, "h": 20},
                                        {"type": "agenda", "w": 12, "h": 0}]})
    assert [(t["w"], t["h"]) for t in spec["tuiles"]] == [(12, 6), (6, 8), (12, 5)]  # 0 : la taille par défaut
    assert views.TILE_INDEX["seance_analyse"]["taille"]["h"] <= views.MAX_H


def test_tile_heights_are_set_to_the_tenth_of_a_row():
    """2 rangées coupent « Ta semaine », 3 c'est trop : 2,3 rangées. Au dixième, de 1 à 8 ; un entier reste un entier."""
    spec = views.clean_spec({"tuiles": [{"type": "semaine", "w": 12, "h": 2.3}, {"type": "semaine", "w": 12, "h": 2.34},
                                        {"type": "semaine", "w": 12, "h": "2.7"}, {"type": "semaine", "w": 12, "h": 0.4},
                                        {"type": "semaine", "w": 12, "h": 3.0}, {"type": "semaine", "w": 12, "h": "beaucoup"}]})
    heights = [t["h"] for t in spec["tuiles"]]
    assert heights == [2.3, 2.3, 2.7, 1, 3, 2] and isinstance(heights[4], int)
