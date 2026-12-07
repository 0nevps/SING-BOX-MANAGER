"""sing-box 1.14 server configuration generated exclusively from business state."""
from sbmanager.security import ValidationError


def build(state, acme_directory='/var/lib/sbmanager/acme'):
    config = {'log': {'level': 'warn', 'timestamp': True}, 'inbounds': [],
              'outbounds': [{'type': 'direct', 'tag': 'direct'}],
              'route': {'rules': [], 'final': 'direct'}}
    ipv4_only = state.get('direct_ipv4_only', False) and bool(state['inbounds'])
    if ipv4_only:
        config['dns'] = {'servers': [{'type': 'local', 'tag': 'local-dns'}]}
        config['outbounds'].append({'type': 'direct', 'tag': 'direct-ipv4',
            'domain_resolver': {'server': 'local-dns', 'strategy': 'ipv4_only'}})
    for key, profile in state['egress'].items():
        from sbmanager.egress.registry import driver
        config['outbounds'].append(driver(profile['protocol']).build_outbound(profile))
    domains = sorted({i['settings']['server_name'] for i in state['inbounds'].values()
                      if i['protocol'] not in ('reality', 'snell') and i.get('settings')})
    if domains:
        config['certificate_providers'] = [{'type': 'acme', 'tag': 'managed-acme', 'domain': domains,
            'data_directory': acme_directory, 'provider': 'letsencrypt', 'disable_tls_alpn_challenge': True}]
    ports = set()
    for key, inbound in state['inbounds'].items():
        settings = inbound.get('settings')
        if not settings:
            raise ValidationError(f'节点 {inbound["name"]} 还没有设置地址和端口。请到“节点管理 > 设置地址和端口”完成设置')
        protocol = inbound['protocol']
        port = settings.get('port')
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValidationError('节点端口不正确。请到“节点管理 > 设置地址和端口”填写 1–65535 之间的整数')
        transport = 'udp' if protocol == 'hysteria2' else 'tcp'
        if domains and transport == 'tcp' and port == 80:
            raise ValidationError('存在需要 ACME 证书的节点时，TCP 80 端口必须保留给证书验证。请到“节点管理 > 修改节点”更换其他端口')
        if (transport, port) in ports:
            raise ValidationError('有多个节点使用了相同的 TCP 或 UDP 端口。请到“节点管理 > 设置地址和端口”为它们设置不同端口')
        ports.add((transport, port))
        node = {'type': protocol if protocol in ('hysteria2', 'anytls', 'snell') else 'vless',
                'tag': key, 'listen': settings.get('listen', '::'), 'listen_port': port}
        users = []
        for uid, user in state['users'].items():
            if not user['enabled'] or key not in user['grants']:
                continue
            secret = user['grants'][key]
            route_match = {'inbound': [key]}
            if protocol == 'snell':
                node.update(version=5, psk=secret)
            else:
                entry = {'name': uid}
                if protocol in ('hysteria2', 'anytls'):
                    entry['password'] = secret
                else:
                    entry['uuid'] = secret
                    if protocol == 'reality':
                        entry['flow'] = 'xtls-rprx-vision'
                users.append(entry)
                route_match['auth_user'] = [uid]
            binding = state['bindings'].get(f'{uid}:{key}')
            target = binding['active'] if binding else None
            if target is not None:
                if target not in state['egress']:
                    raise ValidationError('用户设置的出口已不存在。请到“出口管理 > 切换用户出口”选择有效出口或直连')
                if not state['egress'][target]['settings']['udp']:
                    config['route']['rules'].append({**route_match,
                                                    'network': 'udp', 'action': 'reject'})
                config['route']['rules'].append({**route_match,
                                                'action': 'route', 'outbound': target})
        if protocol == 'snell' and 'psk' not in node:
            continue
        if ipv4_only:
            # Proxy bindings above terminate routing before these direct-only rules.
            config['route']['rules'].extend([
                {'inbound': [key], 'ip_version': 6, 'action': 'reject'},
                {'inbound': [key], 'action': 'route', 'outbound': 'direct-ipv4'},
            ])
        if protocol != 'snell':
            tls = {'enabled': True, 'server_name': settings['server_name']}
            node.update(users=users, tls=tls)
            if protocol == 'reality':
                tls['reality'] = {'enabled': True, 'handshake': {'server': settings['handshake'],
                                   'server_port': settings.get('handshake_port', 443)},
                                  'private_key': settings['private_key'], 'short_id': [settings['short_id']]}
            else:
                tls['certificate_provider'] = 'managed-acme'
                if protocol == 'cloudflare_ws':
                    node['transport'] = {'type': 'ws', 'path': settings['path']}
        config['inbounds'].append(node)
    from sbmanager.core.forwarding import build_forwards
    for node in build_forwards(state):
        config['inbounds'].append(node)
        config['route']['rules'].append({'inbound': [node['tag']], 'action': 'route', 'outbound': 'direct'})
    if not config['inbounds'] and not state['inbounds'] and not (state.get('deployed') and 'forwards' in state):
        raise ValidationError('还没有可用的节点或端口转发。请先添加节点或端口转发规则')
    return config
