import ast
import hashlib
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parents[2] / 'desktop-skill-delivery/video_projection.py'
SPEC = importlib.util.spec_from_file_location('portable_video', SOURCE)
p = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(p)


class PortableVideoTests(unittest.TestCase):
    def test_projected_budget_command(self):
        source = (SOURCE.parents[2] / 'skills/verdantflare-atomic-video/scripts/video_client.py').read_bytes()
        code, record = p.project(source, hashlib.sha256(source).hexdigest())
        self.assertIn('cmd_budget', record['selected_definitions'])
        self.assertIn('query_budget', record['selected_definitions'])
        main = next(n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        parser, budget = Mock(), Mock(return_value=0)
        args = parser.parse_args.return_value
        args.command = 'budget'
        namespace = {'make_parser': lambda: parser, 'cmd_budget': budget}
        exec(compile(ast.Module(body=[main], type_ignores=[]), '<projected main>', 'exec'), namespace)
        self.assertEqual(namespace['main'](), 0)
        budget.assert_called_once_with(args)

    def test_nested_quotes_conversions_and_dynamic_format_keep_values(self):
        source = '''f"Error {error['code']!r:>8}: {number:{width}.{precision}f} {{literal}} {text!a}"'''
        original = ast.parse(source, mode='eval')
        projected = ast.fix_missing_locations(p.PortableStrings().visit(ast.parse(source, mode='eval')))
        values = {'error': {'code': '失败'}, 'number': 2.345, 'width': 7, 'precision': 2, 'text': '中文'}
        self.assertEqual(eval(compile(original, '<original>', 'eval'), values.copy()),
                         eval(compile(projected, '<projected>', 'eval'), values.copy()))
        self.assertFalse(any(isinstance(n, ast.JoinedStr) for n in ast.walk(projected)))
        ast.parse(ast.unparse(projected), mode='eval', feature_version=(3, 9))


if __name__ == '__main__':
    unittest.main()
