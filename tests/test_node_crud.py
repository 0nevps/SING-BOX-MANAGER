import contextlib
import io
import tempfile
import unittest
from unittest.mock import Mock, patch

from sbmanager.cli import Cancelled, node_action
from sbmanager.core.state_manager import StateStore
from sbmanager.modules.manager import Manager
from sbmanager.modules.node_manager import configure


class NodeCrudTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = StateStore(directory.name)
        self.manager = Manager(self.store)
        self.engine = Mock()
        self.engine.keypair.return_value = ('private', 'public')
        addresses = patch('sbmanager.system.network.public_addresses', return_value={})
        self.addresses = addresses.start()
        self.addCleanup(addresses.stop)

    def action(self, number, answers):
        output = io.StringIO()
        with patch('builtins.input', side_effect=answers), contextlib.redirect_stdout(output):
            node_action(number, self.manager, self.engine)
        return output.getvalue()

    def test_cloudflare_add_and_edit_show_domain_specific_acme_rule(self):
        output = self.action(2, ['3', '', '1', '', 'public.example', 'cert.example', ''])
        for domain, port, result in [('cert.example', 8443, output),
                                     ('new.example', 9443, None)]:
            if result is None:
                result = self.action(3, ['1', '', str(port), '', domain, ''])
            self.assertIn(f'(http.host eq "{domain}" and not starts_with('
                          'http.request.uri.path, "/.well-known/acme-challenge/"))', result)
            self.assertIn(f'Rewrite port（回源端口）：{port}', result)
            self.assertIn('橙云', result)
            self.assertIn('不要强制跳转 HTTPS', result)
            self.assertIn('公网 TCP 80', result)
            self.assertIn('续期', result)
        node = next(iter(self.store.read()['inbounds'].values()))
        self.assertEqual('public.example', node['settings']['public_host'])
        self.assertEqual('new.example', node['settings']['server_name'])
        self.assertEqual(9443, node['settings']['port'])
        self.assertEqual(443, node['settings']['public_port'])

    def test_direct_nodes_do_not_show_cloudflare_rule(self):
        for answers in (['3', '', '2', '', 'direct.example', '', ''],
                        ['2', '', '', 'hy.example', '', '']):
            with self.subTest(answers=answers):
                output = self.action(2, answers)
                self.assertNotIn('http.host eq', output)
                self.assertNotIn('Rewrite port', output)

    def test_switching_websocket_to_direct_hides_cloudflare_rule(self):
        self.action(2, ['3', '', '1', '', 'node.example', '', ''])
        output = self.action(3, ['1', '2', '', '', '', ''])
        self.assertNotIn('http.host eq', output)
        self.assertNotIn('Rewrite port', output)
        node = next(iter(self.store.read()['inbounds'].values()))
        self.assertEqual('direct', node['settings']['connection_mode'])

    def test_complete_add_defaults_and_edit_preserves_name_and_values(self):
        self.action(2, ['2', '', '', 'node.example', '', ''])
        iid, node = next(iter(self.store.read()['inbounds'].items()))
        self.assertEqual('Hysteria2', node['name'])
        self.assertEqual(443, node['settings']['port'])
        self.addresses.reset_mock()
        self.addresses.return_value = {'ipv4': '8.8.4.4'}
        self.action(3, ['1', '', '', '', ''])
        self.addresses.assert_not_called()
        self.assertEqual(node, self.store.read()['inbounds'][iid])
        self.action(2, ['2', '', '8443', 'other.example', '', ''])
        self.assertEqual(['Hysteria2', 'Hysteria2 2'],
                         [n['name'] for n in self.store.read()['inbounds'].values()])

    def test_add_defaults_to_public_ip_and_accepts_manual_entry(self):
        ipv4, ipv6 = '8.8.4.4', '2001:4860:4860::8844'
        dual_stack = {'ipv4': ipv4, 'ipv6': ipv6}
        cases = (
            (dual_stack, '', ipv4, ipv4),
            ({'ipv6': ipv6}, '', ipv6, ipv6),
            (dual_stack, 'custom.example', ipv4, 'custom.example'),
            ({}, 'manual.example', '', 'manual.example'),
        )
        for port, (addresses, answer, default, expected) in enumerate(cases, 8443):
            with self.subTest(addresses=addresses, answer=answer):
                self.addresses.return_value = addresses
                answers = ['2', '', str(port), answer, 'cert.example', '']
                with patch('builtins.input', side_effect=answers) as reader, \
                     contextlib.redirect_stdout(io.StringIO()):
                    node_action(2, self.manager, self.engine)
                expected_prompt = '公网 IP 或域名' + (f' [{default}]' if default else '')
                self.assertEqual(expected_prompt, reader.call_args_list[3].args[0].splitlines()[0])
                expected_cert_prompt = '证书域名' if answer == '' else f'证书域名 [{expected}]'
                self.assertEqual(expected_cert_prompt, reader.call_args_list[4].args[0].splitlines()[0])
                node = next(node for node in self.store.read()['inbounds'].values()
                            if node['settings']['port'] == port)
                self.assertEqual(expected, node['settings']['public_host'])

    def test_certificate_domain_rejects_ip_and_does_not_default_to_ip(self):
        self.addresses.return_value = {'ipv4': '203.0.113.10'}
        for bad_domain in ('', '203.0.113.10', '2001:db8::1', 'localhost', '203.0.113.999', 'node.example.'):
            with self.subTest(bad_domain=bad_domain):
                with self.assertRaises(Cancelled):
                    self.action(2, ['2', '', '', '', bad_domain, '0'])
                self.assertEqual({}, self.store.read()['inbounds'])
        # Invalid domain or hop_range warns and allows retrying in place without restarting the form.
        output = self.action(2, ['2', '', '', '', '203.0.113.10', 'ok.example', '30000-20000', '20000-30000'])
        self.assertIn('不能填写 IP 地址', output)
        self.assertIn('递增的端口', output)
        saved = next(iter(self.store.read()['inbounds'].values()))
        self.assertEqual('ok.example', saved['settings']['server_name'])
        self.assertEqual('20000-30000', saved['settings']['hop_range'])
        # Legacy state that previously saved an IP as server_name must still load,
        # omit the IP default when edited, and save cleanly once changed to a domain.
        iid = self.manager.add_inbound('Legacy HY2', 'hysteria2')
        self.store.update(lambda state: state['inbounds'][iid].update(settings={
            'port': 8443, 'public_port': 8443, 'public_host': '203.0.113.10', 'server_name': '203.0.113.10'}))
        with patch('builtins.input', side_effect=['2', '', '', 'Hy2.Example.COM', '']) as reader, \
             contextlib.redirect_stdout(io.StringIO()):
            node_action(3, self.manager, self.engine)
        self.assertEqual('证书域名', reader.call_args_list[3].args[0].splitlines()[0])
        self.assertEqual('hy2.example.com', self.store.read()['inbounds'][iid]['settings']['server_name'])

    def test_cancel_and_invalid_add_leave_no_partial_node(self):
        for answers in (['2', '0'], ['2', '', '0'], ['2', '', '', '0']):
            with self.assertRaises(Cancelled):
                self.action(2, answers)
            self.assertEqual({}, self.store.read()['inbounds'])
        with self.assertRaises(Cancelled):
            self.action(2, ['2', '', '', 'invalid host', '0'])
        self.assertEqual({}, self.store.read()['inbounds'])

    def test_hopping_round_trip_and_disable(self):
        from sbmanager.modules.export_manager import export_user
        self.action(2, ['2', '', '', '2001:db8::1', 'node.example', '20000-30000'])
        iid = next(iter(self.store.read()['inbounds']))
        uid = self.manager.add_user('alice')
        self.manager.grant(uid, iid)
        self.action(3, ['1', '', '', '', ''])
        result = export_user(self.store.read(), uid)
        outbound = result['config']['outbounds'][1]
        self.assertEqual(['20000:30000'], outbound['server_ports'])
        self.assertNotIn('server_port', outbound)
        self.assertIn('@[2001:db8::1]:20000-30000/?', result['links'][0])
        shown = self.action(1, [])
        self.assertIn('端口跳跃提示', shown)
        self.assertIn('mport=20000-30000', shown)
        self.action(3, ['1', '', '', '', '-'])
        result = export_user(self.store.read(), uid)
        self.assertEqual(443, result['config']['outbounds'][1]['server_port'])
        self.assertNotIn('server_ports', result['config']['outbounds'][1])
        self.assertIn('@[2001:db8::1]:443?', result['links'][0])
        self.assertNotIn('端口跳跃提示', self.action(1, []))

    def test_reality_add_asks_once_for_target_and_sni(self):
        with patch('sbmanager.modules.node_manager.check_reality_target') as probe, \
             patch('builtins.input', side_effect=['1', '', '', 'node.example', 'target.example']) as reader, \
             contextlib.redirect_stdout(io.StringIO()):
            node_action(2, self.manager, self.engine)
        prompts = '\n'.join(call.args[0] for call in reader.call_args_list)
        self.assertEqual(1, prompts.count('REALITY 目标网站域名'))
        self.assertNotIn('SNI', prompts)
        node = next(iter(self.store.read()['inbounds'].values()))
        self.assertEqual('target.example', node['settings']['handshake'])
        self.assertEqual('target.example', node['settings']['server_name'])
        probe.assert_called_once_with('target.example', 'target.example', 443)

    def test_reality_edit_updates_both_fields_and_preserves_keys_and_grants(self):
        with patch('sbmanager.modules.node_manager.check_reality_target') as probe:
            self.action(2, ['1', '', '', 'node.example', 'target.example'])
            iid = next(iter(self.store.read()['inbounds']))
            uid = self.manager.add_user('user')
            self.manager.grant(uid, iid)
            before = self.store.read()
            self.action(3, ['1', '', '', 'new.example'])
            settings = self.store.read()['inbounds'][iid]['settings']
            self.assertEqual('new.example', settings['handshake'])
            self.assertEqual('new.example', settings['server_name'])
            probe.assert_called_with('new.example', 'new.example', 443)
            for field in ('private_key', 'public_key', 'short_id'):
                self.assertEqual(before['inbounds'][iid]['settings'][field], settings[field])
            self.assertEqual(before['users'], self.store.read()['users'])
            self.action(3, ['1', '', '', ''])
        self.assertEqual(settings, self.store.read()['inbounds'][iid]['settings'])
        self.engine.keypair.assert_called_once()

    def test_reality_existing_separate_values_change_only_on_save(self):
        values = dict(port=443, public_port=443, public_host='node.example',
                      handshake='192.0.2.1', server_name='target.example')
        with patch('sbmanager.modules.node_manager.check_reality_target') as probe:
            iid = configure(self.manager, self.engine, None, values, name='node', protocol='reality')
            before = self.store.path.read_bytes()
            with self.assertRaises(Cancelled):
                self.action(3, ['1', '', '', '0'])
            self.assertEqual(before, self.store.path.read_bytes())
            self.action(3, ['1', '', '', ''])
            probe.assert_called_with('target.example', 'target.example', 443)
        settings = self.store.read()['inbounds'][iid]['settings']
        self.assertEqual('target.example', settings['handshake'])
        self.assertEqual('target.example', settings['server_name'])

    def test_reality_probe_failure_leaves_no_node(self):
        with patch('sbmanager.modules.node_manager.check_reality_target', side_effect=ValueError('failed')):
            with self.assertRaises(ValueError):
                self.action(2, ['1', '', '', 'node.example', 'target.example'])
        self.assertEqual({}, self.store.read()['inbounds'])

    def test_delete_confirmation_cleans_only_selected_node(self):
        self.action(2, ['2', '', '', 'node.example', '', ''])
        iid = next(iter(self.store.read()['inbounds']))
        other = self.manager.add_inbound('other', 'reality')
        uid = self.manager.add_user('user')
        self.manager.grant(uid, iid)
        self.manager.grant(uid, other)
        self.manager.bind(uid, iid, None)
        self.manager.bind(uid, other, None)
        before = self.store.read()
        self.action(4, ['1', 'no'])
        self.assertEqual(before, self.store.read())
        self.action(4, ['1', 'y'])
        state = self.store.read()
        self.assertNotIn(iid, state['inbounds'])
        self.assertEqual({other}, set(state['users'][uid]['grants']))
        self.assertEqual({f'{uid}:{other}'}, set(state['bindings']))

    def test_protocol_change_is_rejected_without_mutation(self):
        self.action(2, ['2', '', '', 'node.example', '', ''])
        iid = next(iter(self.store.read()['inbounds']))
        uid = self.manager.add_user('user')
        self.manager.grant(uid, iid)
        self.manager.bind(uid, iid, None)
        before = self.store.read()
        with self.assertRaisesRegex(ValueError, '协议不可修改'):
            configure(self.manager, self.engine, iid, {}, protocol='cloudflare_ws')
        self.assertEqual(before, self.store.read())
        self.action(3, ['1', '8443', '', '', ''])
        state = self.store.read()
        self.assertEqual('Hysteria2', state['inbounds'][iid]['name'])
        self.assertEqual('hysteria2', state['inbounds'][iid]['protocol'])
        self.assertEqual(8443, state['inbounds'][iid]['settings']['port'])
        self.assertEqual(before['users'], state['users'])
        self.assertEqual(before['bindings'], state['bindings'])

    def test_view_links_match_export_and_exclude_disabled_users(self):
        from sbmanager.modules.export_manager import export_user
        for protocol in ('reality', 'hysteria2', 'cloudflare_ws', 'anytls'):
            values = dict(port=443, public_port=443, public_host='2001:db8::1',
                          handshake='target.example', server_name='target.example', path='/test')
            with patch('sbmanager.modules.node_manager.check_reality_target'):
                iid = configure(self.manager, self.engine, None, values, name=protocol, protocol=protocol)
            uid = self.manager.add_user(protocol)
            self.manager.grant(uid, iid)
            # An unrelated unfinished node must not prevent this link from displaying.
            unfinished = self.manager.add_inbound(protocol + '-unfinished', protocol)
            self.manager.grant(uid, unfinished)
            disabled = self.manager.add_user(protocol + '-disabled')
            self.manager.grant(disabled, iid)
            self.manager.set_enabled(disabled, False)
            state = self.store.read()
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                node_action(1, self.manager, self.engine)
            self.assertIn(export_user(state, uid, iid)['links'][0], output.getvalue())
            self.assertNotIn(state['users'][disabled]['grants'][iid], output.getvalue())
            self.assertIn('含连接密钥，请勿公开', output.getvalue())
            self.assertIn('节点未配置完整', output.getvalue())

    def test_view_without_granted_users_has_no_link(self):
        self.action(2, ['2', '', '', 'node.example', '', ''])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            node_action(1, self.manager, self.engine)
        self.assertIn('无已启用的授权用户', output.getvalue())
        self.assertNotIn('hysteria2://', output.getvalue())

    def test_add_is_one_complete_transaction(self):
        with patch.object(self.store, 'update', wraps=self.store.update) as update:
            self.action(2, ['2', '', '', 'node.example', '', ''])
        self.assertEqual(1, update.call_count)

    def test_failed_deployment_does_not_save_new_node(self):
        self.store.update(lambda state: state.update(deployed=True))
        before = self.store.path.read_bytes()
        self.store.deployment = Mock()
        self.store.deployment.apply.side_effect = ValueError('invalid configuration')
        with self.assertRaises(ValueError):
            self.action(2, ['2', '', '', 'node.example', '', ''])
        self.assertEqual(before, self.store.path.read_bytes())
        candidate = self.store.deployment.apply.call_args.args[0]
        self.assertEqual('node.example', next(iter(candidate['inbounds'].values()))['settings']['public_host'])

    def test_reality_edit_preserves_keys(self):
        values = dict(port=443, public_port=443, public_host='node.example',
                      handshake='target.example', server_name='target.example')
        with patch('sbmanager.modules.node_manager.check_reality_target'):
            iid = configure(self.manager, self.engine, None, values, name='node', protocol='reality')
            before = self.store.read()['inbounds'][iid]['settings']
            configure(self.manager, self.engine, iid, values)
        self.assertEqual(before, self.store.read()['inbounds'][iid]['settings'])
        self.engine.keypair.assert_called_once()
