import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('manage',Path(__file__).parents[1]/'manage.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class PortableSafety(unittest.TestCase):
 def test_environment_never_inherits_other_compose_stack(self):
  with tempfile.TemporaryDirectory() as d, patch.dict(m.os.environ,{'COMPOSE_FILE':'production.yaml','COMPOSE_PROJECT_NAME':'kinu-tabi-test','COMPOSE_PROFILES':'ai'}):
   s=m.Server(d)
   self.assertNotIn('COMPOSE_FILE',s.env);self.assertNotIn('COMPOSE_PROFILES',s.env)
   self.assertTrue(s.project.startswith('kinu-portable-'))
 def test_init_preserves_existing_secrets_and_permissions(self):
  with tempfile.TemporaryDirectory() as d:
   s=m.Server(d);s.init();p=Path(d)/'app.env';first=p.read_bytes();s.init()
   self.assertEqual(first,p.read_bytes());self.assertEqual(p.stat().st_mode & 0o777,0o600)
   self.assertNotIn(b'GENERATE_LOCALLY',first)
 def test_nonempty_database_refused(self):
  with tempfile.TemporaryDirectory() as d:
   s=m.Server(d)
   with patch.object(s,'sql',return_value='1'):
    with self.assertRaisesRegex(ValueError,'not empty'):s.empty()
 def test_no_paid_or_mail_configuration_allowed_during_restore(self):
  with tempfile.TemporaryDirectory() as d:
   s=m.Server(d)
   for config in ({'TAPPAY_ENABLED':'true'},{'TRY_ON_ENABLED':'true'},{'SMTP_HOST':'smtp.example.test'}):
    with patch.object(s,'check',return_value=config):
     with self.assertRaises(ValueError):s.isolated()
 def test_manifest_is_complete_and_hashes_match(self):
  self.assertEqual(set(m.verify_sources()['services']),set(m.ROLES))
if __name__=='__main__':unittest.main()
