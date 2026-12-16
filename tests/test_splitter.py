import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document
from docx.enum.section import WD_ORIENT
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from splitter import PasswordRequired, SplitError, even_sizes, list_chapters, split_file


def make_pdf(path, pages, password=None, headings=None, bookmarks=()):
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for number in range(1, pages + 1):
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        lines = (headings or {}).get(number, []) + [f"Page {number}"]
        body = " 0 -20 Td ".join(f"({line}) Tj" for line in lines)
        stream.set_data(f"BT /F1 12 Tf 72 720 Td {body} ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    parents = {}
    for depth, title, page in bookmarks:
        parents[depth] = writer.add_outline_item(title=title, page_number=page - 1, parent=parents.get(depth - 1))
    if password:
        writer.encrypt(password, algorithm="AES-256")
    with open(path, "wb") as handle:
        writer.write(handle)


def page_texts(paths):
    return [page.extract_text() for path in paths for page in PdfReader(path).pages]


class SplitterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.notes = []

    def split(self, source, **options):
        return split_file(source, warn=self.notes.append, **options)

    def test_even_sizes(self):
        self.assertEqual(even_sizes(101, 4), [26, 25, 25, 25])

    def test_pdf_keeps_every_page_in_order(self):
        source = self.dir / "book.pdf"
        make_pdf(source, 101)
        paths = self.split(source)
        self.assertEqual([len(PdfReader(p).pages) for p in paths], [26, 25, 25, 25])
        self.assertEqual(page_texts(paths), [f"Page {n}" for n in range(1, 102)])
        self.assertEqual(paths[0].name, "book_part1of4.pdf")

    def test_pdf_pages_per_part(self):
        source = self.dir / "book.pdf"
        make_pdf(source, 11)
        paths = self.split(source, pages_per_part=5)
        self.assertEqual([len(PdfReader(p).pages) for p in paths], [5, 5, 1])

    def test_pdf_fewer_pages_than_parts(self):
        source = self.dir / "short.pdf"
        make_pdf(source, 2)
        self.assertEqual(len(self.split(source)), 2)
        self.assertEqual(len(self.notes), 1)

    def test_pdf_password(self):
        source = self.dir / "locked.pdf"
        make_pdf(source, 8, password="test-only")
        with self.assertRaises(PasswordRequired):
            self.split(source)
        with self.assertRaises(PasswordRequired):
            self.split(source, password="wrong")
        self.assertEqual(len(page_texts(self.split(source, password="test-only"))), 8)

    def test_chapters_from_bookmarks(self):
        source = self.dir / "textbook.pdf"
        make_pdf(source, 20, bookmarks=[
            (0, "Preface", 2),
            (0, "Part I: Basics", 3),
            (1, "Chapter 1: Cells / Tissues?", 4),
            (2, "1.1 Membranes", 5),
            (1, "Chapter 2: Genes", 8),
            (0, "Part II: More", 12),
            (1, "Chapter 3: Energy", 13),
            (0, "Index", 18),
        ])
        self.assertEqual(list_chapters(source), [
            ("Front matter", 1, 2),
            ("Chapter 1: Cells / Tissues?", 3, 7),
            ("Chapter 2: Genes", 8, 11),
            ("Chapter 3: Energy", 12, 17),
            ("Index", 18, 20),
        ])
        paths = self.split(source, chapters=True)
        self.assertEqual(paths[1].name, "Chapter 1 Cells Tissues - textbook.pdf")
        self.assertEqual([t.split()[-1] for t in page_texts(paths)], [str(n) for n in range(1, 21)])

    def test_chapters_from_unnumbered_bookmarks(self):
        source = self.dir / "plain.pdf"
        make_pdf(source, 6, bookmarks=[(0, "My Book", 1), (1, "Cells", 1), (1, "Genes", 4)])
        self.assertEqual(list_chapters(source), [("Cells", 1, 3), ("Genes", 4, 6)])

    def test_chapters_from_headings_without_bookmarks(self):
        source = self.dir / "noindex.pdf"
        make_pdf(source, 8, headings={
            1: ["Contents", "Chapter 1 Cells", "Chapter 2 Genes"],
            2: ["Chapter 1", "Cells"],
            3: ["Chapter 1 Cells"],
            5: ["CHAPTER 2", "Genes"],
        })
        self.assertEqual(list_chapters(source), [
            ("Front matter", 1, 1),
            ("Chapter 1 Cells", 2, 4),
            ("CHAPTER 2 Genes", 5, 8),
        ])

    def test_very_long_file_names_are_shortened(self):
        source = self.dir / ("My Long Textbook -- " + "x" * 190 + ".pdf")
        make_pdf(source, 4, bookmarks=[
            (0, "Chapter 1: " + "Long Title " * 8, 1),
            (0, "Chapter 2: " + "Long Title " * 8, 3),
        ])
        for options in ({"chapters": True}, {}):
            paths = self.split(source, **options)
            self.assertTrue(all("My Long Textbook" in p.name for p in paths))
            self.assertTrue(all(len(p.name) < 180 for p in paths))

    def test_repeated_chapter_titles_get_separate_files(self):
        source = self.dir / "dup.pdf"
        make_pdf(source, 4, bookmarks=[(0, "Review", 1), (0, "Review", 3)])
        paths = self.split(source, chapters=True)
        self.assertEqual([p.name for p in paths], ["Review - dup.pdf", "Review (2) - dup.pdf"])

    def test_no_chapters_is_a_clear_error(self):
        source = self.dir / "none.pdf"
        make_pdf(source, 4)
        with self.assertRaisesRegex(SplitError, "No chapters found"):
            self.split(source, chapters=True)
        self.assertEqual(list(self.dir.iterdir()), [source])

    def test_text_rejoins_exactly(self):
        paragraph = "Sentence number one. Another café sentence follows.\r\n\r\n"
        samples = {
            "utf8.txt": (paragraph * 200).encode("utf-8"),
            "bom.md": b"\xef\xbb\xbf" + (paragraph * 50).encode("utf-8"),
            "ansi.txt": (paragraph * 50).encode("cp1252"),
            "wide.txt": (paragraph * 50).encode("utf-16"),
            "oneline.txt": b"x" * 1003,
            "tiny.txt": b"abcde",
        }
        for name, data in samples.items():
            with self.subTest(name):
                source = self.dir / name
                source.write_bytes(data)
                paths = self.split(source)
                self.assertEqual(len(paths), 4)
                bom = b"\xef\xbb\xbf" if name == "bom.md" else b"\xff\xfe" if name == "wide.txt" else b""
                pieces = [p.read_bytes() for p in paths]
                self.assertTrue(all(len(p) > len(bom) and p.startswith(bom) for p in pieces))
                self.assertEqual(bom + b"".join(p[len(bom):] for p in pieces), data)

    def test_docx_keeps_text_styles_header_and_tables(self):
        source = self.dir / "report.docx"
        document = Document()
        document.sections[0].header.paragraphs[0].text = "My header"
        for number in range(40):
            document.add_heading(f"Heading {number}", level=1)
            document.add_paragraph(f"Body text for item {number}. " * 5)
        document.add_table(rows=2, cols=2).cell(0, 0).text = "cell"
        document.save(source)

        paths = self.split(source)
        parts = [Document(p) for p in paths]
        self.assertEqual(len(parts), 4)
        self.assertEqual([p.text for part in parts for p in part.paragraphs],
                         [p.text for p in Document(source).paragraphs])
        self.assertEqual(sum(len(part.tables) for part in parts), 1)
        for part in parts:
            self.assertEqual(part.sections[0].header.paragraphs[0].text, "My header")
        self.assertEqual(parts[0].paragraphs[0].style.name, "Heading 1")

    def test_docx_keeps_each_sections_page_layout(self):
        source = self.dir / "mixed.docx"
        document = Document()
        for number in range(10):
            document.add_paragraph(f"portrait {number} " * 10)
        section = document.add_section()
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
        for number in range(10):
            document.add_paragraph(f"landscape{number} " * 10)
        document.save(source)

        first, last = [Document(p) for p in self.split(source, parts=2)]
        self.assertLess(first.sections[-1].page_width, first.sections[-1].page_height)
        self.assertGreater(last.sections[-1].page_width, last.sections[-1].page_height)

    def test_never_overwrites(self):
        source = self.dir / "a.txt"
        source.write_text("word " * 100)
        first = self.split(source)
        second = self.split(source)
        self.assertNotEqual(first[0].parent, second[0].parent)
        with self.assertRaises(SplitError):
            self.split(source, out_dir=first[0].parent)

    def test_clear_errors(self):
        unsupported = self.dir / "sheet.xyz"
        unsupported.write_text("data")
        damaged = self.dir / "bad.pdf"
        damaged.write_text("not a pdf")
        empty = self.dir / "empty.txt"
        empty.write_text("")
        for source in (unsupported, damaged, empty, self.dir / "missing.pdf"):
            with self.subTest(source.name), self.assertRaises(SplitError):
                self.split(source)


if __name__ == "__main__":
    unittest.main()
