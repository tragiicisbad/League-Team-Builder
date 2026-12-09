import ast
from pathlib import Path
import unittest


class QueueTypeTests(unittest.TestCase):
    def test_rank_boundaries(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'queue_eligibility')
        namespace = {'RANK_RATINGS':{'Diamond IV':2400}}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'bot.py','exec'),namespace)
        for queue,rating,allowed in [('emerald',2399,True),('emerald',2400,False),('diamond',2399,False),('diamond',2400,True),('open',0,True),('mayram',4800,True)]:
            namespace['active_queue_type'] = queue
            self.assertEqual(namespace['queue_eligibility']({'rating':rating}) is None,allowed)
