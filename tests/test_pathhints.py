import pytest

from glossbox.pathhints import hints_from_path


def test_default_layout_month():
    m = hints_from_path("Wired/2026/03 - Wired 2026-03.pdf")
    assert m.series == "Wired"
    assert m.year == 2026
    assert m.issue == "03"
    assert m.month == 3
    assert m.release_date == "2026-03"
    assert m.title == "Wired 2026-03"


def test_default_layout_season():
    m = hints_from_path("Wired/2026/Summer - Wired 2026-06.pdf")
    assert m.issue == "Summer"
    assert m.month == 6  # from the release date
    assert m.release_date == "2026-06"


def test_with_magazines_top_folder():
    m = hints_from_path("Magazines/Outdoor Life/2025/11 - Outdoor Life 2025-11-02.pdf")
    assert m.series == "Outdoor Life"
    assert m.year == 2025
    assert m.release_date == "2025-11-02"


def test_month_name_issue():
    m = hints_from_path("Mag/2024/October - Mag.pdf")
    assert m.issue == "October"
    assert m.month == 10


def test_loose_file_at_root():
    m = hints_from_path("Some Magazine 2024-02.pdf")
    assert m.series == "Some Magazine"
    assert m.year == 2024 and m.month == 2
    assert m.issue is None


@pytest.mark.parametrize("bad", ["Mag/2026/13 - Mag 2026-13.pdf"])
def test_invalid_month_not_used(bad):
    m = hints_from_path(bad)
    assert m.month is None
    assert m.release_date is None
