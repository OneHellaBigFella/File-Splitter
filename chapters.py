"""Find where each chapter of a PDF textbook starts."""

import re

_NUMBER = r"(\d{1,3}|[ivxlc]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_CHAPTER = re.compile(rf"^\s*chapter\s*{_NUMBER}\b", re.IGNORECASE)
_NUMBERED = re.compile(r"^\s*(\d{1,3})(?!\.?\d)[\s.:)\-\u2013\u2014]+\S")  # "3 Cells", not "3.1"
_DIVIDER = re.compile(r"^\s*(part|unit)\b", re.IGNORECASE)
_BACK_MATTER = re.compile(
    r"^\s*(appendix|appendices|glossary|index|bibliography|references|answers|solutions)\b",
    re.IGNORECASE,
)


def _bookmarks(reader, items=None, depth=0):
    """Yield (depth, title, page index) for every usable bookmark."""
    for item in reader.outline if items is None else items:
        if isinstance(item, list):
            yield from _bookmarks(reader, item, depth + 1)
            continue
        try:
            page = reader.get_destination_page_number(item)
        except Exception:  # a broken bookmark should not stop the others
            continue
        if page is not None and page >= 0 and item.title:
            yield depth, " ".join(str(item.title).split()), page


def _chapter_level(entries):
    """Return (pattern, depth) for the bookmark level that holds the chapters."""
    for pattern in (_CHAPTER, _NUMBERED):
        depths = [depth for depth, title, _ in entries if pattern.match(title)]
        for depth in sorted(set(depths)):
            if depths.count(depth) >= 2:
                return pattern, depth
    # No numbering: use the outermost level that has more than one entry.
    for depth in sorted({depth for depth, _, _ in entries}):
        if sum(1 for d, _, _ in entries if d == depth) >= 2:
            return None, depth
    return None, None


def _from_bookmarks(reader):
    entries = list(_bookmarks(reader))
    pattern, level = _chapter_level(entries)
    if level is None:
        return []
    if pattern is None:
        return [(page, title) for depth, title, page in entries if depth == level]

    chapter_pages = [p for d, t, p in entries if d == level and pattern.match(t)]
    first, last = min(chapter_pages), max(chapter_pages)
    starts, divider = [], None
    for depth, title, page in entries:
        if depth > level:
            continue
        if _DIVIDER.match(title):
            divider = page  # a "Part II" title page belongs with the next chapter
        elif depth == level and pattern.match(title):
            if divider is not None and divider < page:
                page = divider
            starts.append((page, title))
            divider = None
        elif page > last and (depth == level or _BACK_MATTER.match(title)):
            starts.append((page, title))
        elif page >= first and _BACK_MATTER.match(title):
            starts.append((page, title))
    return starts


def _from_page_text(reader):
    """For PDFs without bookmarks: look for "Chapter N" near the top of a page."""
    starts, seen = [], set()
    for index, page in enumerate(reader.pages):
        lines = [line.strip() for line in (page.extract_text() or "").splitlines() if line.strip()]
        if any("contents" in line.lower() for line in lines[:3]):
            continue
        if sum(1 for line in lines if _CHAPTER.match(line)) > 2:  # a list of chapters
            continue
        for position, line in enumerate(lines[:5]):
            match = _CHAPTER.match(line)
            if not match:
                continue
            number = match.group(1).lower()
            if number not in seen:  # later hits are running page headers
                seen.add(number)
                title = line
                if match.end() == len(line) and position + 1 < len(lines):
                    title = f"{line} {lines[position + 1]}"
                starts.append((index, title))
            break
    return starts if len(starts) >= 2 else []


def find_sections(reader):
    """Return [(title, first page, page after last)] covering the whole book.

    An empty list means no chapters could be found.
    """
    starts = _from_bookmarks(reader) or _from_page_text(reader)
    by_page = {}
    for page, title in sorted(starts, key=lambda start: start[0]):
        by_page.setdefault(page, title)
    if len(by_page) < 2:
        return []
    if 0 not in by_page:
        by_page[0] = "Front matter"
    pages = sorted(by_page)
    ends = pages[1:] + [len(reader.pages)]
    return [(by_page[start], start, end) for start, end in zip(pages, ends)]
