"""The documentation (wiki/, README.md, .env.example) stays complete and its
links work. The wiki is published from wiki/ on every push (wiki.yml)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIKI = ROOT / "wiki"
LINK = re.compile(r"\]\(([^)\s]+)\)")
WIKI_URL = "https://github.com/AshenKeep/glossbox/wiki/"


def wiki_pages() -> set[str]:
    return {p.stem for p in WIKI.glob("*.md")}


def test_wiki_has_home_sidebar_and_footer():
    assert {"Home", "_Sidebar", "_Footer"} <= wiki_pages()


def test_wiki_links_point_at_pages_that_exist():
    pages = wiki_pages()
    for page in WIKI.glob("*.md"):
        for target in LINK.findall(page.read_text()):
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            name = target.split("#", 1)[0]
            assert name in pages, f"{page.name} links to missing page {target!r}"


def test_readme_links_to_real_wiki_pages_and_files():
    pages = wiki_pages()
    for target in LINK.findall((ROOT / "README.md").read_text()):
        if target.startswith(WIKI_URL):
            name = target.removeprefix(WIKI_URL).split("#", 1)[0]
            assert name in pages, f"README links to missing wiki page {name!r}"
        elif not target.startswith(("http://", "https://", "#")):
            assert (ROOT / target).exists(), f"README links to missing file {target!r}"


def test_sidebar_lists_every_page():
    sidebar = (WIKI / "_Sidebar.md").read_text()
    for name in wiki_pages() - {"_Sidebar", "_Footer"}:
        assert f"]({name})" in sidebar, f"{name} is missing from the sidebar"


def test_every_setting_is_documented():
    names = set(re.findall(r"GLOSSBOX_[A-Z_]+[A-Z]", (ROOT / "src/glossbox/config.py").read_text()))
    names |= set(re.findall(r"\$\{(GLOSSBOX_[A-Z_]+)", (ROOT / "docker-compose.yml").read_text()))
    assert names
    config_page = (WIKI / "Configuration.md").read_text()
    example = (ROOT / ".env.example").read_text()
    for name in sorted(names):
        assert f"`{name}`" in config_page, f"{name} isn't on the wiki's Configuration page"
        assert name in example, f"{name} isn't in .env.example"
