import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import heartbeat
import journal
import watch


class FirstPairingTests(unittest.TestCase):
    def test_accepted_first_heartbeat_saves_private_key_and_restarts(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'sender.sqlite'
            ref=journal.begin(p,'fixture','first',operation_id='operation')
            journal.observe(p,ref,{'task':{'id':'task','status':{'state':'COMPLETED'}}})
            token='cw_'+'0'*64
            key=Path(str(p)+'.watch.key')
            with watch.state(p) as db,patch.object(heartbeat.sys,'stdin',Mock(isatty=lambda:True)),                     patch.object(heartbeat.getpass,'getpass',return_value=token),                     patch.object(heartbeat,'send',return_value=204):
                monitor=watch.Monitor(p,db,output=lambda _:None)
                sender=heartbeat.Heartbeat(p,db,monitor.t,pair=True)
                self.assertTrue(sender.pending)
                self.assertFalse(key.exists())
                self.assertEqual(sender.tick(10,monitor.tick(10)[1]),0)
                self.assertFalse(sender.pending)
                self.assertEqual(key.read_text(),token)
                self.assertEqual(key.stat().st_mode&0o077,0)
                self.assertEqual(list(key.parent.glob(key.name+'.*')),[])
            with watch.state(p) as db,patch.object(heartbeat.getpass,'getpass',side_effect=AssertionError('no prompt on restart')):
                restarted=heartbeat.Heartbeat(p,db,watch.texts('en'))
                self.assertFalse(restarted.pending)
                self.assertEqual(restarted.token,token)

    def test_repair_does_not_replace_old_key_until_a_heartbeat_accepts(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'sender.sqlite'
            ref=journal.begin(p,'fixture','first',operation_id='operation')
            journal.observe(p,ref,{'task':{'id':'task','status':{'state':'COMPLETED'}}})
            old,new='cw_'+'1'*64,'cw_'+'2'*64
            key=Path(str(p)+'.watch.key');key.write_text(old);key.chmod(0o600)
            with watch.state(p) as db,patch.object(heartbeat.sys,'stdin',Mock(isatty=lambda:True)),                  patch.object(heartbeat.getpass,'getpass',return_value=new),                  patch.object(heartbeat,'send',side_effect=[503,204]):
                monitor=watch.Monitor(p,db,output=lambda _:None)
                sender=heartbeat.Heartbeat(p,db,monitor.t,pair=True)
                self.assertEqual(sender.tick(10,monitor.tick(10)[1]),503)
                self.assertEqual(key.read_text(),old)
                self.assertTrue(sender.pending)
                self.assertEqual(sender.tick(41,monitor.tick(41)[1]),0)
                self.assertEqual(key.read_text(),new)
                self.assertFalse(sender.pending)
                self.assertEqual(list(key.parent.glob(key.name+'.*')),[])


if __name__=='__main__':
    unittest.main()
