"""The documentation's links and code names stay valid as files and code change.

These checks catch broken links, and renamed code that the docs name in a form
that can't be a plain word. Whether the prose still describes the code is left
to review: see the ownership table in AGENTS.md.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
ARCHITECTURE = ROOT / "docs" / "architecture.md"
README = ROOT / "README.md"
DOCS = sorted([*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")])
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
SOURCE = str(PROJECT["urls"]["Source"])
OWNER_AND_NAME = SOURCE.removeprefix("https://github.com/")
# The README links to its own repository this way, since PyPI shows it alone.
# Built from pyproject.toml, so a moved repository can't leave its links unchecked.
REPOSITORY_URLS = (
    f"{SOURCE}/blob/main/",
    f"{SOURCE}/tree/main/",
    f"https://raw.githubusercontent.com/{OWNER_AND_NAME}/main/",
)
FENCE = re.compile(r"^```.*?^```", re.DOTALL | re.MULTILINE)
MERMAID = re.compile(r"^```mermaid\n(.*?)^```", re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r'\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
HEADING = re.compile(r"^#{1,6} (.+)$", re.MULTILINE)
CODE_NAME = re.compile(r"[A-Za-z_][\w.]*(?:\(\))?")
CAMEL_CASE = re.compile(r"[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+")
SNAKE_CASE_WORD = re.compile(r"\b[A-Za-z]\w*_\w+\b")
TERMS = re.compile(r"^## Terms\n(.*?)(?=^## )", re.DOTALL | re.MULTILINE)


def _prose(markdown: str) -> str:
    return FENCE.sub("", markdown)


def _anchor(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped."""
    text = INLINE_CODE.sub(r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    return {_anchor(h) for h in HEADING.findall(_prose(path.read_text("utf-8")))}


def _local_target(doc: Path, target: str) -> tuple[Path, str] | None:
    """The file and anchor a link points to, or None if it is outside the repo."""
    for url in REPOSITORY_URLS:
        if target.startswith(url):
            target = "/" + target.removeprefix(url)
    if target.startswith(("http://", "https://", "mailto:")):
        return None
    path_part, _, anchor = target.partition("#")
    if not path_part:
        return doc, anchor
    if path_part.startswith("/"):
        return ROOT / path_part.lstrip("/"), anchor
    return doc.parent / path_part, anchor


def broken_links(doc: Path) -> list[str]:
    """Links in `doc` to a missing file, or to a heading the file doesn't have."""
    broken = []
    for target in LINK.findall(_prose(doc.read_text("utf-8"))):
        local = _local_target(doc, target)
        if local is None:
            continue
        path, anchor = local
        if not path.exists() or (anchor and anchor not in _anchors(path)):
            broken.append(target)
    return broken


def _defined_names() -> set[str]:
    """Every name the package and the tests define, use or take as an argument."""
    names = {path.name for path in (ROOT / "src").iterdir() if path.is_dir()}
    for path in [*(ROOT / "src").rglob("*.py"), *(ROOT / "tests").rglob("*.py")]:
        names.add(path.stem)
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.FunctionDef | ast.ClassDef):
                names.add(node.name)
            elif isinstance(node, ast.Name | ast.arg):
                names.add(node.id if isinstance(node, ast.Name) else node.arg)
    return names


def _looks_like_code(name: str, called: bool) -> bool:
    return called or "_" in name or CAMEL_CASE.fullmatch(name) is not None


def code_names(markdown: str) -> set[str]:
    """Names of code in `markdown`'s inline code and Mermaid diagrams.

    Only names that can't be plain words count: snake_case, CamelCase with
    two or more capitals, or followed by `()`.
    """
    names = set()
    for span in INLINE_CODE.findall(_prose(markdown)):
        if not CODE_NAME.fullmatch(span):
            continue
        called = span.endswith("()")
        for part in span.removesuffix("()").split("."):
            if _looks_like_code(part, called):
                names.add(part)
    for diagram in MERMAID.findall(markdown):
        names.update(SNAKE_CASE_WORD.findall(diagram))
    return names


def term_code_names(markdown: str) -> set[str]:
    """Names in the last column of the terms table, which only ever names code.

    Unlike `code_names`, this takes every name, plain words such as `Part`
    included.
    """
    table = TERMS.search(markdown)
    if table is None:
        return set()
    names = set()
    for row in table.group(1).splitlines():
        if row.startswith("|"):
            last_cell = row.strip().strip("|").split("|")[-1]
            for span in INLINE_CODE.findall(last_cell):
                names.update(span.removesuffix("()").split("."))
    return names


def _relative(doc: Path) -> str:
    return doc.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("doc", DOCS, ids=_relative)
def test_links_resolve(doc: Path) -> None:
    assert broken_links(doc) == []


@pytest.mark.parametrize("doc", [ARCHITECTURE, README], ids=_relative)
def test_docs_name_only_code_that_exists(doc: Path) -> None:
    names = code_names(doc.read_text("utf-8"))
    assert names

    missing = sorted(names - _defined_names())

    assert missing == []


def test_terms_table_names_only_code_that_exists() -> None:
    names = term_code_names(ARCHITECTURE.read_text("utf-8"))
    assert names

    missing = sorted(names - _defined_names())

    assert missing == []


def test_links_to_missing_files_or_headings_are_broken(tmp_path: Path) -> None:
    (tmp_path / "other.md").write_text("# Some `code` heading\n", encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(
        "[a](other.md#some-code-heading) [b](other.md#gone) [c](gone.md)\n"
        '[d](#local) [e](https://example.com) [f](missing.md "title")\n\n'
        "## Local\n",
        encoding="utf-8",
    )

    assert broken_links(doc) == ["other.md#gone", "gone.md", "missing.md"]


def test_absolute_links_to_this_repository_are_checked(tmp_path: Path) -> None:
    blob, _, raw = REPOSITORY_URLS
    doc = tmp_path / "doc.md"
    doc.write_text(
        f"[a]({blob}AGENTS.md#design-rules) [b]({blob}gone.md) "
        f"[c]({blob}AGENTS.md#gone) ![d]({raw}docs/images/fava-page.png)\n",
        encoding="utf-8",
    )

    assert broken_links(doc) == [f"{blob}gone.md", f"{blob}AGENTS.md#gone"]


def test_a_renamed_term_is_reported() -> None:
    names = term_code_names(
        "## Terms\n\n| Term | Meaning | In the code |\n|---|---|---|\n"
        "| Settlement | A suggestion. | `Settlemnt` |\n\n## Next\n"
    )

    assert names - _defined_names() == {"Settlemnt"}


def test_a_renamed_function_is_reported() -> None:
    names = code_names("Calls `suggest_link()`, not `suggest_links`.")

    assert names - _defined_names() == {"suggest_link"}
