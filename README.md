# File Splitter

Splits a large PDF, Word (.docx) or text (.txt, .md) file into smaller parts
(4 by default). Each part has the same format as the original, and the original
is never changed.

## Setup on a new computer

Works on Windows, macOS and Linux.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Download this repository (**Code > Download ZIP**, then unzip) or clone it:

```
git clone https://github.com/OneHellaBigFella/File-Splitter.git
```

## Run it

**Window:** on Windows, double-click `Split Files.bat`. On macOS or Linux, run
`uv run gui.py` in the project folder.

**Command line:**

```powershell
uv run splitter.py "C:\path\book.pdf"
```

```powershell
uv run splitter.py "C:\path\notes.docx" --parts 3
```

```powershell
uv run splitter.py "C:\path\book.pdf" --pages-per-part 50
```

```powershell
uv run splitter.py "C:\path\textbook.pdf" --list-chapters
```

```powershell
uv run splitter.py "C:\path\textbook.pdf" --chapters
```

`-o FOLDER` chooses where the parts go. Otherwise they go in a new
`<name>_split` folder next to the original. Existing files are never overwritten.

[uv](https://docs.astral.sh/uv/) installs the two libraries automatically the
first time. Without uv: `pip install -r requirements.txt`, then use `python`.

## How files are divided

- **PDF:** by page count, as evenly as possible.
- **Word:** by amount of content, cutting only between paragraphs or tables.
- **Text:** by length, cutting at a blank line, line break or sentence end.

## Splitting by chapter

Choose **By chapter** in the window. Chapters are read from the PDF's bookmarks;
without bookmarks, the program looks for "Chapter 1", "Chapter 2"... at the top
of pages. Pages before the first chapter become a "Front matter" file. Each file is named
with the chapter first, for example `Chapter 1 Introduction - Book Title.pdf`.

A chapter starts at the top of its first page, so if one begins halfway down a
page, the end of the previous chapter is in the new file. Scanned books with no
bookmarks cannot be split this way.

## Limitations

- PDF bookmarks do not carry over, and parts of a password-protected PDF are
  saved **without** a password.
- Word: one very large table cannot be cut, numbered lists may restart at 1 in a
  later part, and a table of contents or cross-reference may point to text that
  is now in another part.
- Old `.doc` files are not supported. Save them as `.docx` first.

## Tests

```powershell
uv run --with "pypdf[crypto]" --with python-docx python -m unittest discover -s tests -v
```
