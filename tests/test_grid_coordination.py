import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton/model.py'
spec = importlib.util.spec_from_file_location('grid_model', path)
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class GridModelTests(unittest.TestCase):
    def test_button_available_in_project_context(self):
        bundle = path.with_name('bundle.yaml').read_text(encoding='utf-8')
        self.assertIn('context: doc-project', bundle.splitlines())

    def test_default_preserves_instance_id(self):
        links = [{'id': '1', 'name': 'Structure'}, {'id': '2', 'name': 'BASE'}, {'id': '3', 'name': 'BASE'}]
        self.assertEqual(model.default_link(links), '2')
        self.assertIsNone(model.default_link([]))

    def test_combined_exact_values_and_missing(self):
        rows = [{'floor': '', 'name': 'A'}, {'floor': None, 'name': 'A'}, {'floor': '', 'name': 'a'}]
        self.assertEqual(model.choices(rows, 'floor'), [None, ''])
        self.assertEqual(model.filter_rows(rows, {'floor': [''], 'name': ['A']}), rows[:1])
        self.assertEqual(model.filter_rows(rows, {'floor': [None]}), rows[1:2])

    def test_json_cannot_close_script(self):
        encoded = model.json_for_html({'name': '</script>&'})
        self.assertNotIn('<', encoded)
        self.assertNotIn('&', encoded)


if __name__ == '__main__':
    unittest.main()
