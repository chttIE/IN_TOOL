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
            shutil.copytree(root / 'lib', installed / 'lib')
            for name in ('__init__.py', 'wpf.xaml', 'README.md'):
                self.assertTrue((installed / 'lib' / 'style' / name).is_file(), name)
            self.assertFalse((root / 'IN_TOOL.extension').exists())
            self.assertEqual(json.loads((installed / 'extension.json').read_text(encoding='utf-8'))['name'], 'IN_TOOL')
            service = installed / 'IN_TOOL.tab' / 'SERVICE.panel'
            for name in ('bundle.yaml', 'Update.pushbutton/bundle.yaml', 'Update.pushbutton/script.py',
                         'Update.pushbutton/updater.py', 'Update.pushbutton/icon.png', 'Update.pushbutton/icon.dark.png'):
                self.assertTrue((service / name).is_file(), name)
            tab = installed / 'IN_TOOL.tab'
            expected = {
                'bundle.yaml': ['SERVICE', 'COORD', 'PARAMETER', 'FAMILY', 'OTHER'],
                'COORD.panel/bundle.yaml': ['WhoDidThat', 'GridCoordination', 'ScheduleSplit'],
                'PARAMETER.panel/bundle.yaml': ['ParameterConstructor'],
                'OTHER.panel/bundle.yaml': ['Tools'],
                'OTHER.panel/Tools.pulldown/bundle.yaml': ['PipeDiameterCheck', 'SchedulePower', 'FillFloor'],
            }
            for path, names in expected.items():
                lines = (tab / path).read_text(encoding='utf-8').splitlines()
                actual = [line.strip()[2:] for line in lines if line.strip().startswith('- ')]
                self.assertEqual(actual, names, path)
                self.assertEqual(len(actual), len(set(actual)), path)
            for panel, names in {
                'COORD.panel': ['WhoDidThat', 'GridCoordination', 'ScheduleSplit'],
                'PARAMETER.panel': ['ParameterConstructor'],
                'OTHER.panel/Tools.pulldown': ['PipeDiameterCheck', 'SchedulePower', 'FillFloor'],
            }.items():
                self.assertEqual(sorted(p.name for p in (tab / panel).glob('*.pushbutton')),
                                 sorted(name + '.pushbutton' for name in names))
                for name in names:
                    for file in ('bundle.yaml', 'script.py', 'icon.png'):
                        self.assertTrue((tab / panel / (name + '.pushbutton') / file).is_file())



if __name__ == '__main__':
    unittest.main()
