import json,tempfile,unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from task_registry import transact
class RegistryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name);(self.d/'published.json').write_text(json.dumps({'sourceCommit':'fixture'}))
 def tearDown(self):self.tmp.cleanup()
 def reg(self,owner,task,s):return transact(self.d,'register',owner,task,task,[s])
 def test_racing_overlap_has_one_winner(self):
  def run(i):
   try:self.reg(str(i),str(i),'src');return True
   except ValueError:return False
  with ThreadPoolExecutor(2) as p:self.assertEqual(sum(p.map(run,range(2))),1)
 def test_parent_and_ownership_and_history(self):
  self.reg('a','one','src')
  with self.assertRaises(ValueError):self.reg('b','two','src/Home.tsx')
  with self.assertRaises(ValueError):transact(self.d,'update','b','one',status='cancelled',note='bad')
  transact(self.d,'update','a','one',status='integrated',note='commit/test evidence')
  self.reg('b','two','src/Home.tsx')
  self.assertEqual(len(transact(self.d,'list')['tasks']['one']['history']),2)
 def test_disjoint_and_invalid_scope(self):
  self.reg('a','one','src/A.tsx');self.reg('b','two','src/B.tsx')
  with self.assertRaises(ValueError):self.reg('c','three','../escape')
if __name__=='__main__':unittest.main()
