"""Engagement rules loaded from a TOML file (see examples/dgp.example.toml (copied to engagements/*/rules.toml))."""
from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .xmlkit import XmlOptions


@dataclass
class TextMask:
    name: str
    pattern: re.Pattern
    replace: str
    templates: list[str]

    def applies(self, template: str) -> bool:
        return any(fnmatch.fnmatchcase(template, g) for g in self.templates)


@dataclass
class XmlMask:
    name: str
    xpath: str
    templates: list[str]

    def applies(self, template: str) -> bool:
        return any(fnmatch.fnmatchcase(template, g) for g in self.templates)


@dataclass
class RegionMask:
    """A rectangle blanked on both rasters before comparing: PDF points, origin top-left."""
    name: str
    box: tuple[float, float, float, float]
    page: int            # 0 = every page
    templates: list[str]

    def applies(self, template: str) -> bool:
        return any(fnmatch.fnmatchcase(template, g) for g in self.templates)


@dataclass
class Rules:
    extensions: list[str] = field(default_factory=lambda: ["pdf", "txt", "xml"])
    binary_extensions: list[str] = field(default_factory=lambda: ["afp", "ps", "pcl", "docx", "rtf", "html"])
    template_pattern: re.Pattern = re.compile(r"[A-Za-z]{1,6}-?\d{2,5}")
    newline: str = "normalize"          # normalize | strict
    max_pages: int = 500
    raster_dpi: int = 96
    raster_max_pixels: int = 0          # changed pixels allowed per page; one glyph is ~50 px at 96 dpi
    pixel_threshold: int = 32           # per-channel delta counted as a changed pixel
    check_fonts: bool = True
    diff_context: int = 3
    text_masks: list[TextMask] = field(default_factory=list)
    xml_masks: list[XmlMask] = field(default_factory=list)
    region_masks: list[RegionMask] = field(default_factory=list)
    xml_namespaces: dict[str, str] = field(default_factory=dict)
    xml_ignore_whitespace: bool = True
    xml_ignore_comments: bool = True
    source: str | None = None
    inventory: dict = field(default_factory=dict)   # raw [inventory] table, see docgenhandler/inventory.py

    def masks_for(self, template: str) -> list[TextMask]:
        return [m for m in self.text_masks if m.applies(template)]

    def regions_for(self, template: str) -> list[RegionMask]:
        return [m for m in self.region_masks if m.applies(template)]

    def xml_options(self, template: str) -> XmlOptions:
        return XmlOptions(
            ignore_whitespace=self.xml_ignore_whitespace,
            ignore_comments=self.xml_ignore_comments,
            masks=[m.xpath for m in self.xml_masks if m.applies(template)],
            namespaces=self.xml_namespaces,
        )

    def template_of(self, rel: str) -> str:
        """Template ID: the first path component, else a match in the file name."""
        parts = rel.split("/")
        if len(parts) > 1 and self.template_pattern.fullmatch(parts[0]):
            return parts[0]
        found = self.template_pattern.search(parts[-1])
        return found.group(0) if found else "UNMAPPED"


def load(path: Path | None) -> Rules:
    rules = Rules()
    if path is None:
        return rules
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    rules.source = str(path)
    c = data.get("compare", {})
    for key in ("extensions", "binary_extensions", "newline", "max_pages", "raster_dpi",
                "raster_max_pixels", "pixel_threshold", "check_fonts", "diff_context"):
        if key in c:
            setattr(rules, key, c[key])
    if "template_pattern" in c:
        rules.template_pattern = re.compile(c["template_pattern"])
    if rules.newline not in ("normalize", "strict"):
        raise ValueError("compare.newline must be 'normalize' or 'strict'")
    for m in data.get("mask", {}).get("text", []):
        rules.text_masks.append(TextMask(m["name"], re.compile(m["pattern"], re.MULTILINE),
                                         m.get("replace", f"<{m['name']}>"), m.get("templates", ["*"])))
    for m in data.get("mask", {}).get("xml", []):
        rules.xml_masks.append(XmlMask(m["name"], m["xpath"], m.get("templates", ["*"])))
    for m in data.get("mask", {}).get("region", []):
        box = tuple(float(v) for v in m["box"])
        if len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError(f"mask.region {m.get('name')}: box must be [x0, y0, x1, y1] with x0<x1, y0<y1")
        rules.region_masks.append(RegionMask(m["name"], box, int(m.get("page", 0)), m.get("templates", ["*"])))
    rules.inventory = dict(data.get("inventory", {}))
    x = data.get("xml", {})
    rules.xml_namespaces = dict(x.get("namespaces", {}))
    rules.xml_ignore_whitespace = x.get("ignore_whitespace", True)
    rules.xml_ignore_comments = x.get("ignore_comments", True)
    return rules
