"""The shipped skill must follow the Hermes skill conventions."""

from __future__ import annotations

from conftest import ROOT

SKILL = ROOT / "skills" / "hermes-bdc-memory" / "SKILL.md"


def read_frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "frontmatter must start at byte 0"
    end = text.index("\n---\n", 3)
    block = text[4:end]
    data: dict[str, str] = {}
    for line in block.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, _, value = line.partition(":")
        data[key.strip()] = value.strip()
    return data


def test_frontmatter_contract():
    text = SKILL.read_text(encoding="utf-8")
    front = read_frontmatter(text)
    assert front["name"] == "hermes-bdc-memory"
    description = front["description"].strip('"')
    assert len(description) <= 60, f"description is {len(description)} chars"
    assert description.endswith(".")
    assert "platforms" in front
    body = text[text.index("\n---\n", 3) + 5 :]
    assert len(body.strip()) > 400
    assert len(text) <= 100_000


def test_skill_scripts_are_executable_entry_points():
    for name in ("doctor.py", "plan.py", "apply.py"):
        script = ROOT / "skills" / "hermes-bdc-memory" / "scripts" / name
        text = script.read_text(encoding="utf-8")
        assert "__main__" in text
        assert "sys.path.insert" in text


def test_skill_links_resolve():
    import re

    text = SKILL.read_text(encoding="utf-8")
    base = SKILL.parent
    links = re.findall(r"`((?:references|scripts)/[^`\s]+)`", text)
    assert links, "the skill should point at its support files"
    for link in links:
        assert (base / link).is_file(), f"dangling link: {link}"
