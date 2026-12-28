import unittest

import reports


class ReportTests(unittest.TestCase):
    def test_formatted_report_and_sources(self):
        text = ("## Analysis\n\n**Market** [1]\n\n- One\n- Two\n\n"
                "| Plan | Price |\n| --- | --- |\n| Trial | Free |\n\n"
                "Sources\n[1] https://example.org/pricing\n[2] javascript:bad")
        items = reports.document(text, True)
        self.assertEqual([n["tag"] for n in items], ["h2","p","ul","table","h2","p"])
        self.assertEqual(items[-1]["children"][1]["href"], "https://example.org/pricing")
        data = reports.pdf(items)
        self.assertIn(b"/URI (https://example.org/pricing)", data)
        self.assertNotIn(b"javascript:", data)

    def test_model_html_is_inert_and_images_do_not_load(self):
        html = '<img src="https://example.org/tracker"><script>bad()</script>'
        items = reports.document(html + "\n\n![alt](https://example.org/image)\n\n"
                                 "[bad](https://user@host/a) [local](/account)", False)
        self.assertEqual(items[0]["children"], [html])
        self.assertEqual(items[1]["children"], ["alt"])
        self.assertNotIn("href", str(items))
        self.assertNotIn(b"/URI", reports.pdf(items))

    def test_multi_page_and_markdown_fence(self):
        items = reports.document("```markdown\n# Report\n\n" + "A long answer. "*700 + "\n```",False)
        self.assertEqual(items[0]["tag"],"h1")
        self.assertGreater(reports.pdf(items).count(b"/Type /Page"),2)
