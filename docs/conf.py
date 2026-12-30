"""Sphinx configuration for the PyRTKLIB documentation."""

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

project = "PyRTKLIB"
author = "PyRTKLIB contributors"
project_copyright = "T. Takasu, RTKLIB and PyRTKLIB contributors"
release = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"][
    "version"
]

extensions = [
    "myst_parser",
    "sphinx.ext.apidoc",
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
]
exclude_patterns = ["_build"]

html_theme = "furo"
html_title = f"PyRTKLIB {release}"

# links to headings in the Markdown files
myst_heading_anchors = 3

# one reference page for each module, made from the docstrings at build time
apidoc_modules = [
    {
        "path": "../src/pyrtklib",
        "destination": "api",
        "separate_modules": True,
        "module_first": True,
    }
]
autodoc_member_order = "bysource"

# Pages that show a Markdown file of the repository. The files stay the only
# copy: the text is read when the documentation is built.
REPO_PAGES = {"index": "README.md", "porting": "PORTING.md"}


def add_repo_page(_app, docname, source):
    """
    Put the text of a repository file at the start of a page.

    :param Sphinx _app: Sphinx application (unused)
    :param str docname: page name
    :param list source: page text, as a one-element list
    """
    if docname in REPO_PAGES:
        text = (ROOT / REPO_PAGES[docname]).read_text("utf-8")
        text = text.replace("](PORTING.md", "](porting.md").replace(
            "](img/", "](../img/"
        )
        source[0] = text + "\n" + source[0]


def setup(app):
    """
    Connect the event handlers.

    :param Sphinx app: Sphinx application
    """
    app.connect("source-read", add_repo_page)
