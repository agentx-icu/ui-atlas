import tempfile
import unittest
from pathlib import Path

from ui_atlas.navigation import check_links


class NavigationTest(unittest.TestCase):
    def test_missing_files_and_fragments_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.html").write_text(
                '<a href="detail.html#known">Valid</a><a href="detail.html#wrong">Missing anchor</a>'
                '<img src="missing.png"><a href="../external.html">Outside</a>')
            (root / "detail.html").write_text('<h1 id="known">Detail</h1>')
            result = check_links(root)
            self.assertEqual(result["pages"], 2)
            self.assertEqual(result["links"], 4)
            self.assertEqual([item["problem"] for item in result["errors"]],
                             ["页内定位不存在", "目标文件不存在", "链接越出运行目录"])

    def test_missing_or_malformed_url_is_reported_without_aborting_the_check(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'index.html').write_text('<img src><a href="http://[broken">Invalid</a><a href="#ok">Good</a><p id="ok">')
            result = check_links(root)
            self.assertEqual(result['links'], 3)
            self.assertEqual([item['problem'] for item in result['errors']], ['链接无效', '链接无效'])
