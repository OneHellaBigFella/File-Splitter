# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf[crypto]>=5", "python-docx>=1.1"]
# ///
"""Split a large PDF, Word or text file into smaller parts of the same format."""

from __future__ import annotations

import argparse
import codecs
import getpass
import re
import sys
from bisect import bisect_left
from copy import deepcopy
from pathlib import Path

from chapters import find_sections

DEFAULT_PARTS = 4
MAX_STEM = 60  # longest part of the original name reused in output names
MAX_PATH = 250
MAX_TITLE = 100  # longest chapter title used in a file name
TEXT_TYPES = {".txt", ".md"}
SUPPORTED = {".pdf", ".docx"} | TEXT_TYPES


class SplitError(Exception):
    """A problem that can be explained to the user in one sentence."""


class PasswordRequired(SplitError):
    """The PDF is encrypted and the password is missing or wrong."""


def even_sizes(total: int, parts: int) -> list[int]:
    """Share `total` items among `parts`; leftovers go to the earliest parts."""
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def _limit_parts(parts: int, available: int, unit: str, warn) -> int:
    if parts <= available:
        return parts
    warn(f"Only {available} {unit} to split, so making {available} part(s) instead of {parts}.")
    return available


def _short_stem(source: Path) -> str:
    """Trim very long file names; Windows rejects names over 255 characters."""
    stem = source.stem
    if len(stem) > MAX_STEM:
        # Downloaded books are often named "Title -- Author -- Publisher -- ...".
        stem = stem.split(" -- ")[0][:MAX_STEM]
    return stem.rstrip(". -_") or "file"


def _fit(folder: Path, name: str) -> str:
    """Shorten a file name further if the whole path would be too long."""
    excess = len(str(folder / name)) - MAX_PATH
    if excess <= 0:
        return name
    suffix = Path(name).suffix
    base = name[: -len(suffix)]
    return base[: max(len(base) - excess, 12)].rstrip(". ") + suffix


def _part_names(source: Path, count: int) -> list[str]:
    width = len(str(count))
    return [f"{_short_stem(source)}_part{i:0{width}d}of{count}{source.suffix}" for i in range(1, count + 1)]


def _chapter_names(source: Path, titles: list[str]) -> list[str]:
    """Name each file "<chapter> - <book>", safe for Windows and never repeated."""
    book = _short_stem(source)
    names, used = [], set()
    for title in titles:
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title)
        safe = " ".join(safe.split())
        if len(safe) > MAX_TITLE:
            safe = safe[:MAX_TITLE + 1].rsplit(" ", 1)[0][:MAX_TITLE]  # end on a whole word
        safe = safe.strip(". ") or "Section"

        name, number = f"{safe} - {book}{source.suffix}", 2
        while name.lower() in used:
            name = f"{safe} ({number}) - {book}{source.suffix}"
            number += 1
        used.add(name.lower())
        names.append(name)
    return names


def _output_paths(source: Path, names: list[str], out_dir: Path | None) -> list[Path]:
    """Choose output locations without ever overwriting an existing file."""
    if out_dir is None:
        out_dir = source.with_name(f"{_short_stem(source)}_split")
        number = 2
        while out_dir.exists():
            out_dir = source.with_name(f"{_short_stem(source)}_split ({number})")
            number += 1
    paths = [out_dir / _fit(out_dir, name) for name in names]
    existing = [p.name for p in paths if p.exists()]
    if existing:
        raise SplitError(f"These files already exist in {out_dir}: {', '.join(existing)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    return paths


# ---------------------------------------------------------------- PDF

def _open_pdf(source, password):
    from pypdf import PdfReader

    reader = PdfReader(source)
    if reader.is_encrypted and not reader.decrypt(password or ""):
        raise PasswordRequired(
            "Wrong password for this PDF." if password else "This PDF is password-protected."
        )
    if len(reader.pages) == 0:
        raise SplitError("This PDF has no pages.")
    return reader


def _sections_or_error(reader):
    sections = find_sections(reader)
    if not sections:
        raise SplitError(
            "No chapters found. This PDF has no usable bookmarks or 'Chapter' headings "
            "(scanned books often have neither). Split it by parts or pages instead."
        )
    return sections


def list_chapters(source, password=None) -> list[tuple[str, int, int]]:
    """Return (title, first page, last page) for each section, counting from 1."""
    reader = _open_pdf(Path(source), password)
    return [(title, start + 1, end) for title, start, end in _sections_or_error(reader)]


def split_pdf(source, parts, out_dir, pages_per_part, password, warn, chapters=False):
    from pypdf import PdfWriter

    reader = _open_pdf(source, password)
    total = len(reader.pages)

    if chapters:
        sections = _sections_or_error(reader)
        ranges = [(start, end) for _, start, end in sections]
        names = _chapter_names(source, [title for title, _, _ in sections])
    else:
        if pages_per_part:
            sizes = [min(pages_per_part, total - start) for start in range(0, total, pages_per_part)]
        else:
            sizes = even_sizes(total, _limit_parts(parts, total, "pages", warn))
        ranges, start = [], 0
        for size in sizes:
            ranges.append((start, start + size))
            start += size
        names = _part_names(source, len(ranges))

    paths = _output_paths(source, names, out_dir)
    for path, (start, end) in zip(paths, ranges):
        writer = PdfWriter()
        for index in range(start, end):
            writer.add_page(reader.pages[index])
        with open(path, "xb") as handle:
            writer.write(handle)
    return paths


# ---------------------------------------------------------------- Text

def _detect_encoding(data: bytes) -> tuple[str, bytes]:
    """Return (encoding, byte-order mark) so parts are written like the original."""
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if data.startswith(bom):
            return encoding, bom
    try:
        data.decode("utf-8")
        return "utf-8", b""
    except UnicodeDecodeError:
        # latin-1 maps every byte to one character, so nothing is lost or changed.
        return "latin-1", b""


def _find_cut(text: str, target: int, low: int, high: int, window: int) -> int:
    """Find the natural break closest to `target` within (low, high)."""
    start = max(low + 1, target - window)
    end = min(high, target + window)
    # Best first: blank line, line break, end of sentence, space.
    for separators in (("\n\n", "\n\r\n"), ("\n",), (". ", "? ", "! "), (" ",)):
        found = []
        for sep in separators:
            before = text.rfind(sep, start, target)
            after = text.find(sep, target, end)
            found += [i + len(sep) for i in (before, after) if i != -1]
        found = [i for i in found if low < i < high]
        if found:
            return min(found, key=lambda i: abs(i - target))
    return target


def chunk_text(text: str, parts: int) -> list[str]:
    length = len(text)
    window = max(length // parts // 4, 1)
    cuts = [0]
    for i in range(1, parts):
        low = cuts[-1]
        high = length - (parts - i) + 1  # leave at least one character per later part
        target = min(max(round(length * i / parts), low + 1), high - 1)
        cuts.append(_find_cut(text, target, low, high, window))
    cuts.append(length)
    return [text[a:b] for a, b in zip(cuts, cuts[1:])]


def split_text(source, parts, out_dir, warn):
    data = source.read_bytes()
    encoding, bom = _detect_encoding(data)
    text = data[len(bom):].decode(encoding)
    if not text:
        raise SplitError("This file is empty.")

    parts = _limit_parts(parts, len(text), "characters", warn)
    paths = _output_paths(source, _part_names(source, parts), out_dir)
    for path, chunk in zip(paths, chunk_text(text, parts)):
        with open(path, "xb") as handle:
            handle.write(bom + chunk.encode(encoding))
    return paths


# ---------------------------------------------------------------- Word

def _blocks(body):
    """Top-level content of the document (paragraphs, tables and so on)."""
    from docx.oxml.ns import qn

    return [child for child in body.iterchildren() if child.tag != qn("w:sectPr")]


def _weight(element) -> int:
    from docx.oxml.ns import qn

    text = sum(len(node.text or "") for node in element.iter(qn("w:t")))
    pictures = sum(1 for _ in element.iter(qn("w:drawing")))
    return text + 500 * pictures + 1


def _block_ranges(weights: list[int], parts: int) -> list[tuple[int, int]]:
    """Cut a list of blocks into `parts` runs of roughly equal weight."""
    totals = [0]
    for weight in weights:
        totals.append(totals[-1] + weight)
    cuts = [0]
    for i in range(1, parts):
        target = totals[-1] * i / parts
        index = bisect_left(totals, target)
        if index > 0 and target - totals[index - 1] <= totals[index] - target:
            index -= 1
        cuts.append(min(max(index, cuts[-1] + 1), len(weights) - (parts - i)))
    cuts.append(len(weights))
    return list(zip(cuts, cuts[1:]))


def _keep_only(document, start: int, end: int) -> None:
    """Delete everything outside blocks [start, end) while keeping page setup."""
    from docx.oxml.ns import qn

    body = document.element.body
    blocks = _blocks(body)

    # In Word, a section's page setup is stored at the section's END. Find the one
    # that governs the last kept block so this part keeps the right layout.
    governing = None
    for block in blocks[end - 1:]:
        governing = block.find(f"{qn('w:pPr')}/{qn('w:sectPr')}")
        if governing is not None:
            break

    if governing is not None:
        replacement = deepcopy(governing)
        final = body.find(qn("w:sectPr"))
        if final is not None:
            body.remove(final)
        body.append(replacement)
        # If the break sat on the last kept paragraph, drop it to avoid a blank page.
        if governing.getparent().getparent() is blocks[end - 1]:
            governing.getparent().remove(governing)

    for index, block in enumerate(blocks):
        if not start <= index < end:
            body.remove(block)

    _drop_unused_images(document)


def _drop_unused_images(document) -> None:
    """Remove pictures that belong to other parts, so each file stays small."""
    from docx.opc.constants import RELATIONSHIP_TYPE

    used = {
        value
        for element in document.element.iter()
        for value in element.attrib.values()
    }
    relationships = document.part.rels
    for rel_id, rel in list(relationships.items()):
        if rel.reltype == RELATIONSHIP_TYPE.IMAGE and rel_id not in used:
            del relationships[rel_id]


def split_docx(source, parts, out_dir, warn):
    from docx import Document

    weights = [_weight(block) for block in _blocks(Document(str(source)).element.body)]
    if not weights:
        raise SplitError("This document is empty.")

    parts = _limit_parts(parts, len(weights), "paragraphs or tables", warn)
    paths = _output_paths(source, _part_names(source, parts), out_dir)
    for path, (start, end) in zip(paths, _block_ranges(weights, parts)):
        document = Document(str(source))  # fresh copy keeps styles, headers, footers
        _keep_only(document, start, end)
        document.save(str(path))
    return paths


# ---------------------------------------------------------------- Entry points

def split_file(source, parts=DEFAULT_PARTS, out_dir=None, pages_per_part=None,
               password=None, warn=print, chapters=False) -> list[Path]:
    """Split `source` and return the paths of the new files."""
    source = Path(source).expanduser().resolve()
    out_dir = Path(out_dir).expanduser().resolve() if out_dir else None
    suffix = source.suffix.lower()

    if not source.is_file():
        raise SplitError(f"File not found: {source}")
    if suffix not in SUPPORTED:
        raise SplitError(
            f"Unsupported file type '{suffix or source.name}'. "
            f"Supported: {', '.join(sorted(SUPPORTED))}"
        )
    if chapters:
        if suffix != ".pdf":
            raise SplitError("Splitting by chapter only works with PDF files.")
    elif pages_per_part is not None:
        if suffix != ".pdf":
            raise SplitError("Pages per part only works with PDF files.")
        if pages_per_part < 1:
            raise SplitError("Pages per part must be at least 1.")
    elif parts < 2:
        raise SplitError("Number of parts must be at least 2.")

    try:
        if suffix == ".pdf":
            return split_pdf(source, parts, out_dir, pages_per_part, password, warn, chapters)
        if suffix == ".docx":
            return split_docx(source, parts, out_dir, warn)
        return split_text(source, parts, out_dir, warn)
    except SplitError:
        raise
    except Exception as error:  # damaged files, permissions, full disk and the like
        raise SplitError(f"Could not split {source.name}: {error}") from error


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="PDF, .docx, .txt or .md file to split")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("-n", "--parts", type=int, default=DEFAULT_PARTS,
                      help="number of parts (default: %(default)s)")
    size.add_argument("--pages-per-part", type=int, help="PDF only: pages in each part")
    size.add_argument("--chapters", action="store_true", help="PDF only: one file per chapter")
    size.add_argument("--list-chapters", action="store_true",
                      help="PDF only: show the chapters found without splitting")
    parser.add_argument("-o", "--output", help="folder for the parts")
    args = parser.parse_args(argv)

    if args.list_chapters:
        try:
            if Path(args.file).suffix.lower() != ".pdf":
                raise SplitError("Listing chapters only works with PDF files.")
            try:
                found = list_chapters(args.file)
            except PasswordRequired:
                found = list_chapters(args.file, getpass.getpass("PDF password: "))
        except (SplitError, OSError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
        for title, first, last in found:
            print(f"pages {first}-{last}: {title}")
        return 0

    options = dict(parts=args.parts, out_dir=args.output, pages_per_part=args.pages_per_part,
                   chapters=args.chapters,
                   warn=lambda message: print(f"Note: {message}"))
    try:
        try:
            paths = split_file(args.file, **options)
        except PasswordRequired:
            paths = split_file(args.file, password=getpass.getpass("PDF password: "), **options)
    except SplitError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Created {len(paths)} files in {paths[0].parent}")
    for path in paths:
        print(f"  {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
