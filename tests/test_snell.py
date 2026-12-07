import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sbmanager.cli import node_action
from sbmanager.core.config_builder import build
from sbmanager.core.state_manager import StateStore
from sbmanager.core.transaction_manager import Deployment
from sbmanager.modules.certificate_manager import inspect
from sbmanager.modules.export_manager import export_user
from sbmanager.modules.manager import Manager
from sbmanager.modules.node_manager import configure
from sbmanager.security import ValidationError
from sbmanager.system.network import inbound_listeners
from test_deployment import Engine, Service


class SnellTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.store = StateStore(self.directory / 'state')
        self.manager = Manager(self.store)
        self.engine = Engine()

    def add_node(self, name='Snell', port=2443):
        return configure(self.manager, self.engine, None,
                         {'public_host': 'node.example', 'port': port, 'public_port': port},
                         name=name, protocol='snell')

    def action(self, number, answers=()):
        output = io.StringIO()
        with patch('builtins.input', side_effect=answers), contextlib.redirect_stdout(output), \
                patch('sbmanager.cli.network.public_addresses', return_value={'ipv4': '192.0.2.10'}):
            node_action(number, self.manager, self.engine)
        return output.getvalue()

    def test_menu_add_edit_and_show_client_formats(self):
        output = self.action(2, ['5', 'Snell = #1', '', ''])
        iid, node = next(iter(self.store.read()['inbounds'].items()))
        self.assertEqual('snell', node['protocol'])
        self.assertEqual({'port': 443, 'public_port': 443, 'public_host': '192.0.2.10'}, node['settings'])
        self.assertNotIn('证书域名', output)
        uid = self.manager.add_user('Alice')
        self.manager.grant(uid, iid)
        psk = self.store.read()['users'][uid]['grants'][iid]
        self.action(3, ['1', '2443', '2001:db8::1'])
        state = self.store.read()
        self.assertEqual(psk, state['users'][uid]['grants'][iid])
        output = self.action(1)
        self.assertIn(f'Snell-{iid} = snell, 2001:db8::1, 2443, psk={psk}, version=4, reuse=true, udp-relay=true', output)
        self.assertNotIn('Loon', output)
        self.assertNotIn('Egern', output)
        self.assertNotIn('Shadowrocket', output)
        self.assertNotIn(psk, json.dumps(self.manager.summary()))
        exported = export_user(state, uid, iid)
        self.assertEqual([], exported['links'])
        self.assertEqual({'type': 'snell', 'tag': iid, 'server': '2001:db8::1', 'server_port': 2443,
                          'version': 4, 'psk': psk}, exported['config']['outbounds'][1])

    def test_show_preserves_safe_snell_name_in_surge_line(self):
        iid = self.add_node(name='JP Snell 1', port=2443)
        uid = self.manager.add_user('Alice')
        self.manager.grant(uid, iid)
        psk = self.store.read()['users'][uid]['grants'][iid]
        output = self.action(1)
        self.assertIn(f'JP Snell 1 = snell, node.example, 2443, psk={psk}, version=4, reuse=true, udp-relay=true', output)

    def test_second_owner_rejected_even_when_first_is_disabled(self):
        iid = self.add_node()
        alice = self.manager.add_user_all('Alice')
        bob = self.manager.add_user('Bob')
        self.manager.set_enabled(alice, False)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValidationError, '已有授权用户'):
            self.manager.grant(bob, iid)
        with self.assertRaisesRegex(ValidationError, '已有授权用户'):
            self.manager.add_user_all('Carol')
        self.assertEqual(before, self.store.path.read_bytes())
        self.manager.revoke(alice, iid)
        self.manager.grant(bob, iid)
        self.assertIn(iid, self.store.read()['users'][bob]['grants'])

    def test_deployed_listener_tracks_authorization_and_psk(self):
        iid = self.add_node()
        config_path = self.directory / 'config.json'
        self.store.deployment = Deployment(self.store, config_path, self.engine, Service())
        self.store.update(lambda state: state.update(deployed=True))
        self.assertEqual([], json.loads(config_path.read_text())['inbounds'])
        uid = self.manager.add_user('Alice')
        self.manager.grant(uid, iid)
        psk = self.store.read()['users'][uid]['grants'][iid]
        self.assertRegex(psk, r'^[A-Za-z0-9_-]{32}$')
        config = json.loads(config_path.read_text())
        self.assertEqual([{'type': 'snell', 'tag': iid, 'listen': '::', 'listen_port': 2443,
                           'version': 5, 'psk': psk}], config['inbounds'])
        self.assertEqual([('tcp', '::', 2443)], list(inbound_listeners(config)))
        self.manager.set_enabled(uid, False)
        self.assertEqual([], json.loads(config_path.read_text())['inbounds'])
        self.assertNotIn(psk, self.action(1))
        with self.assertRaises(ValidationError):
            export_user(self.store.read(), uid)
        self.manager.set_enabled(uid, True)
        self.assertEqual(config, json.loads(config_path.read_text()))
        self.manager.reset_credential(uid, iid)
        replacement = json.loads(config_path.read_text())['inbounds'][0]['psk']
        self.assertNotEqual(psk, replacement)
        self.manager.revoke(uid, iid)
        self.assertEqual([], json.loads(config_path.read_text())['inbounds'])
        self.assertNotIn(replacement, self.action(1))
        self.manager.grant(uid, iid)
        self.assertNotEqual(replacement, json.loads(config_path.read_text())['inbounds'][0]['psk'])

    def test_egress_routes_match_dedicated_inbound_and_keep_udp_reject_first(self):
        iid = self.add_node()
        uid = self.manager.add_user_all('Alice')
        iid_bob = self.add_node('Bob Snell', port=3443)
        bob = self.manager.add_user('Bob')
        self.manager.grant(bob, iid_bob)
        eid = self.manager.save_egress('Proxy', 'http', {'server': 'proxy.example',
                                       'port': 8080, 'username': '', 'password': ''})
        self.manager.bind(uid, iid, eid)
        self.manager.set_direct_ipv4_only(True)
        state = self.store.read()
        self.assertEqual([
            {'inbound': [iid], 'network': 'udp', 'action': 'reject'},
            {'inbound': [iid], 'action': 'route', 'outbound': eid},
            {'inbound': [iid], 'ip_version': 6, 'action': 'reject'},
            {'inbound': [iid], 'action': 'route', 'outbound': 'direct-ipv4'},
            {'inbound': [iid_bob], 'ip_version': 6, 'action': 'reject'},
            {'inbound': [iid_bob], 'action': 'route', 'outbound': 'direct-ipv4'},
        ], build(state)['route']['rules'])
        self.assertNotIn(state['users'][bob]['grants'][iid_bob], json.dumps(export_user(state, uid)))

    def test_no_acme_requirement_and_inactive_port_remains_reserved(self):
        self.add_node()
        state = self.store.read()
        self.assertNotIn('certificate_providers', build(state))
        self.assertEqual([], inspect(state, self.directory)['domains'])
        forward = {'name': 'HTTP forward', 'listen_port': 80, 'network': 'tcp',
                   'target': 'target.example', 'target_port': 8080}
        self.manager.add_forward(forward)
        with self.assertRaises(ValidationError):
            self.manager.add_forward({**forward, 'listen_port': 2443})
        self.add_node('Conflicting Snell', port=2443)
        with self.assertRaises(ValidationError):
            build(self.store.read())
