import json
import pathlib
import shutil
import tempfile
import unittest


class ExtensionLayoutTests(unittest.TestCase):
    def test_manager_clone_layout(self):
        root = pathlib.Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as temp:
            installed = pathlib.Path(temp) / 'IN_TOOL.extension'
            installed.mkdir()
            shutil.copy(root / 'extension.json', installed)
            shutil.copytree(root / 'IN_TOOL.tab', installed / 'IN_TOOL.tab')
            self.assertFalse((root / 'IN_TOOL.extension').exists())
            self.assertEqual(json.loads((installed / 'extension.json').read_text(encoding='utf-8'))['name'], 'IN_TOOL')
            service = installed / 'IN_TOOL.tab' / 'SERVICE.panel'
            for name in ('bundle.yaml', 'Update.pushbutton/bundle.yaml', 'Update.pushbutton/script.py',
                         'Update.pushbutton/updater.py', 'Update.pushbutton/icon.png', 'Update.pushbutton/icon.dark.png'):
                self.assertTrue((service / name).is_file(), name)
            panel = installed / 'IN_TOOL.tab' / 'COORD.panel'
            for name in ('bundle.yaml', 'FillFloor.pushbutton/bundle.yaml',
                         'FillFloor.pushbutton/icon.png', 'FillFloor.pushbutton/script.py',
                         'SchedulePower.pushbutton/bundle.yaml', 'SchedulePower.pushbutton/icon.png',
                         'SchedulePower.pushbutton/script.py',
                         'ScheduleSplit.pushbutton/bundle.yaml', 'ScheduleSplit.pushbutton/icon.png',
                         'ScheduleSplit.pushbutton/icon.dark.png', 'ScheduleSplit.pushbutton/script.py',
                         'ParameterConstructor.pushbutton/bundle.yaml', 'ParameterConstructor.pushbutton/icon.png',
                         'ParameterConstructor.pushbutton/icon.dark.png', 'ParameterConstructor.pushbutton/script.py',
                         'ParameterConstructor.pushbutton/model.py', 'ParameterConstructor.pushbutton/editor.xaml',
                         'ParameterConstructor.pushbutton/preview.xaml',
                         'WhoDidThat.pushbutton/bundle.yaml', 'WhoDidThat.pushbutton/icon.png',
                         'WhoDidThat.pushbutton/icon.dark.png', 'WhoDidThat.pushbutton/script.py',
                         'WhoDidThat.pushbutton/report.py', 'WhoDidThat.pushbutton/inspector.html',
                         'GridCoordination.pushbutton/bundle.yaml', 'GridCoordination.pushbutton/icon.png',
                         'GridCoordination.pushbutton/icon.dark.png', 'GridCoordination.pushbutton/script.py',
                         'GridCoordination.pushbutton/model.py', 'GridCoordination.pushbutton/table.html'):
                self.assertTrue((panel / name).is_file(), name)


if __name__ == '__main__':
    unittest.main()
