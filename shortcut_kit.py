#!/usr/bin/env python3
"""Migrate active Xfce shortcuts, Super tap and supported desktop preferences."""
import argparse
import datetime as dt
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

FORMAT_VERSION = 1
CHANNEL = 'xfce4-keyboard-shortcuts'
WM_CHANNEL = 'xfwm4'
POINTER_CHANNEL = 'pointers'
PANEL_CHANNEL = 'xfce4-panel'
GNOME_TOUCHPAD = 'org.gnome.desktop.peripherals.touchpad'
WM_BOOL_SETTINGS = ('zoom_desktop',)
GROUPS = ('commands', 'xfwm4')
CLASH_COMMAND = '${HOME}/.local/bin/clash-club-show'
DEFAULT_XML = Path('/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml')


def config_xml(home=None):
    home = Path(home or Path.home())
    base = Path(os.environ.get('XDG_CONFIG_HOME', str(home / '.config')))
    return base / 'xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml'


def normalize_key(key):
    """Xfce may serialize equivalent modifier names/orders differently."""
    names = {'<Control>': '<Primary>', '<Primary>': '<Primary>', '<Alt>': '<Alt>',
             '<Shift>': '<Shift>', '<Super>': '<Super>'}
    modifiers = []
    rest = key
    for token in re.findall(r'<[^>]+>', key):
        rest = rest.replace(token, '', 1)
        modifiers.append(names.get(token, token))
    order = {'<Primary>': 0, '<Alt>': 1, '<Shift>': 2, '<Super>': 3}
    return ''.join(sorted(set(modifiers), key=lambda x: order.get(x, 99))) + rest


def node_map(xml_path, section='custom', raw_keys=False):
    """Return direct shortcut properties from the requested Xfce section."""
    root = ET.parse(xml_path).getroot()
    result = {}
    for group in GROUPS:
        parent = root.find("./property[@name='%s']/property[@name='%s']" % (group, section))
        if parent is None:
            continue
        for node in parent.findall('property'):
            # `override` controls Xfce's fallback behavior, not a shortcut.
            if node.get('name') == 'override' or node.get('type') != 'string':
                continue
            key = node.get('name') if raw_keys else normalize_key(node.get('name'))
            result[(group, key)] = node.get('value', '')
    return result


def user_shortcuts(current, system):
    """Bindings whose value differs from Xfce's packaged defaults."""
    current_map = node_map(current, 'custom')
    raw_map = node_map(current, 'custom', raw_keys=True)
    # Packaged Xfce defaults live under `default`, not `custom`.
    system_map = node_map(system, 'default')
    return [
        {'group': group, 'key': next(raw for (raw_group, raw), raw_value in raw_map.items()
                                     if raw_group == group and raw_value == value and normalize_key(raw) == key), 'command': value}
        for (group, key), value in sorted(current_map.items())
        if system_map.get((group, key)) != value
    ]


def portable(command, home):
    return command.replace(str(home), '${HOME}')


def native(command, home):
    return command.replace('${HOME}', str(home))


def active_shortcuts(current, system):
    """Honor custom/override: do not resurrect defaults the user disabled."""
    root = ET.parse(current).getroot()
    result = []
    for group in GROUPS:
        custom = root.find("./property[@name='%s']/property[@name='custom']" % group)
        override = custom.find("property[@name='override']") if custom is not None else None
        source = current if override is not None and override.get('value') == 'true' else system
        section = 'custom' if source == current else 'default'
        for (provider, key), command in node_map(source, section, raw_keys=True).items():
            if provider == group:
                result.append({'group': group, 'key': key, 'command': command})
    return sorted(result, key=lambda x: (x['group'], x['key']))


def state_directory(home):
    return Path(os.environ.get('XDG_STATE_HOME', str(home / '.local/state'))) / 'manjaro-shortcut-kit/backups'


def super_autostart(home):
    config = config_xml(home).parents[3]
    path = config / 'autostart/xcape.desktop'
    if path.is_file():
        content = path.read_text()
        if "Exec=xcape -e 'Super_L=Alt_L|F1'" in content and 'Hidden=true' not in content:
            return 'Super_L=Alt_L|F1'
    return None


def xfwm4_settings(current, live=False):
    """Export supported preferences; live xfconf avoids stale, unflushed XML."""
    settings = {}
    if live and shutil.which('xfconf-query'):
        for name in WM_BOOL_SETTINGS:
            value = query('/general/' + name, channel=WM_CHANNEL)
            if value is not None:
                if value not in ('true', 'false'):
                    raise RuntimeError('Xfwm 布尔设置值无效：' + name)
                settings[name] = value == 'true'
    else:
        path = Path(current).with_name('xfwm4.xml')
        if path.is_file():
            root = ET.parse(path).getroot()
            for name in WM_BOOL_SETTINGS:
                node = root.find("./property[@name='general']/property[@name='%s']" % name)
                if node is not None:
                    if node.get('type') != 'bool' or node.get('value') not in ('true', 'false'):
                        raise RuntimeError('Xfwm 布尔设置值无效：' + name)
                    settings[name] = node.get('value') == 'true'
    return settings


def export_bundle(output, current=None, system=DEFAULT_XML, home=None, scope='all'):
    home = Path(home or Path.home())
    live = current is None
    current = Path(current or config_xml(home))
    system = Path(system)
    if not current.is_file():
        raise RuntimeError('找不到当前 Xfce 快捷键配置：' + str(current))
    if not system.is_file():
        raise RuntimeError('找不到 Xfce 系统默认配置，拒绝导出以免把系统快捷键误带走：' + str(system))
    bindings = active_shortcuts(current, system) if scope == 'all' else user_shortcuts(current, system)
    bundle = {
        'format_version': FORMAT_VERSION,
        'desktop': 'xfce',
        'scope': scope,
        'super_tap': super_autostart(home),
        'enable_tap_to_click': True,
        'xfwm4_settings': xfwm4_settings(current, live=live),
        'xfce4_panel_settings': panel_settings(current, live=live),
        'created_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'shortcuts': [{**entry, 'command': portable(entry['command'], home)} for entry in bindings],
    }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + '\n')
    return bundle


def read_bundle(path):
    data = json.loads(Path(path).read_text())
    if data.get('format_version') != FORMAT_VERSION or data.get('desktop') != 'xfce':
        raise RuntimeError('不是受支持的 Xfce 快捷键迁移文件。')
    if not isinstance(data.get('enable_tap_to_click', False), bool):
        raise RuntimeError('enable_tap_to_click 必须是布尔值。')
    items = data.get('shortcuts')
    if not isinstance(items, list) or any(not isinstance(x, dict) or x.get('group') not in GROUPS or not isinstance(x.get('key'), str) or not isinstance(x.get('command'), str) for x in items):
        raise RuntimeError('快捷键迁移文件格式无效。')
    settings = data.get('xfwm4_settings', {})
    if not isinstance(settings, dict) or any(name not in WM_BOOL_SETTINGS or not isinstance(value, bool) for name, value in settings.items()):
        raise RuntimeError('Xfwm 桌面设置格式无效，仅支持布尔型 zoom_desktop。')
    panel = data.get('xfce4_panel_settings', {})
    if not isinstance(panel, dict) or (panel and not valid_panel_settings(panel)):
        raise RuntimeError('Xfce 面板设置格式无效。')
    return data


def query(path, channel=CHANNEL):
    result = subprocess.run(['xfconf-query', '-c', channel, '-p', path], capture_output=True, text=True)
    return result.stdout.rstrip('\n') if result.returncode == 0 else None


def set_array_value(path, values, value_type='double', channel=PANEL_CHANNEL):
    command = ['xfconf-query', '-c', channel, '-p', path, '--create', '--force-array']
    for value in values:
        command.extend(['-t', value_type, '-s', str(value)])
    subprocess.run(command, check=True)


def valid_panel_settings(panel):
    if set(panel) != {'autohide_behavior', 'background_style', 'background_rgba'}:
        return False
    rgba = panel['background_rgba']
    return (all(type(panel[key]) is int and panel[key] in (0, 1, 2)
                for key in ('autohide_behavior', 'background_style'))
            and isinstance(rgba, list) and len(rgba) == 4
            and all(type(x) in (int, float) and 0 <= x <= 1 for x in rgba))


def panel_properties():
    """Read scalar and array properties together, with locale-independent decimals."""
    output = subprocess.check_output(
        ['xfconf-query', '-c', PANEL_CHANNEL, '-p', '/panels', '-lv'],
        text=True, env=dict(os.environ, LC_ALL='C'))
    return dict(line.split(None, 1) for line in output.splitlines()
                if line.startswith('/panels') and len(line.split(None, 1)) == 2)


def bottom_panels(props):
    # /panels holds either a legacy count or an explicit list of active IDs.
    active = props.get('/panels', '')
    if active.isdecimal():
        ids = range(int(active))
    elif re.fullmatch(r'\[\d+(?:,\s*\d+)*\]', active):
        ids = [int(n) for n in active[1:-1].split(',')]
    else:
        return
    for panel_id in ids:
        base = f'/panels/panel-{panel_id}/'
        position = props.get(base + 'position', '').split(';', 1)[0]
        # xfce4-panel/panel/panel-window.c SnapPosition: SE, SW, SC, S.
        if position in ('p=4', 'p=8', 'p=10', 'p=12') and props.get(base + 'mode', '0') == '0':
            yield base


def read_panel(props, base):
    """Keep absent settings distinct from explicit values for restore."""
    try:
        result = {}
        for key in ('autohide-behavior', 'background-style', 'background-rgba'):
            raw = props.get(base + key)
            value = None if raw is None else json.loads(raw)
            result[key.replace('-', '_')] = value
        defaults = {'autohide_behavior': 0, 'background_style': 0, 'background_rgba': [0, 0, 0, 1]}
        if valid_panel_settings({k: defaults[k] if v is None else v for k, v in result.items()}):
            return result
    except ValueError:
        pass
    raise RuntimeError('无法读取 Xfce 任务栏设置：' + base)


def panel_settings(current=None, live=False):
    """Export the first active bottom panel, without copying its ID or layout."""
    if live and shutil.which('xfconf-query'):
        props = panel_properties()
    else:
        path = Path(current).with_name('xfce4-panel.xml')
        if not path.is_file():
            return {}
        panels = ET.parse(path).getroot().find("./property[@name='panels']")
        if panels is None:
            return {}

        def xml_value(node):
            if node.get('type') == 'array':
                return '[' + ','.join(v.get('value', '') for v in node.findall('value')) + ']'
            return node.get('value', '')

        props = {'/panels': xml_value(panels)}
        for panel in panels.findall('property'):
            for node in panel.findall('property'):
                props[f"/panels/{panel.get('name')}/{node.get('name')}"] = xml_value(node)
    for base in bottom_panels(props):
        settings = read_panel(props, base)
        if None not in settings.values():
            return settings
    return {}


def set_value(path, value, value_type='string', channel=CHANNEL):
    subprocess.run(['xfconf-query', '-c', channel, '-p', path, '--create', '-t', value_type, '-s', value], check=True)


def reset(path, channel=CHANNEL):
    subprocess.run(['xfconf-query', '-c', channel, '-p', path, '--reset'], check=True)


def window_bindings():
    """Read live properties: xfconfd's XML may not have been flushed yet."""
    paths = subprocess.check_output(['xfconf-query', '-c', CHANNEL, '-l'], text=True).splitlines()
    prefix = '/xfwm4/custom/'
    result = {}
    for path in paths:
        if path.startswith(prefix) and '/' not in path[len(prefix):] and path != prefix + 'override':
            value = query(path)
            if value is not None:
                result[path] = value
    return result


def desktop():
    name = os.environ.get('XDG_CURRENT_DESKTOP', '').upper()
    if 'GNOME' in name:
        return 'gnome'
    if 'KDE' in name or 'PLASMA' in name:
        return 'kde'
    if 'XFCE' in name:
        return 'xfce'
    raise RuntimeError('无法识别桌面；请在已登录的 Xfce、GNOME 或 KDE 桌面运行。')


def gsettings(*args):
    return subprocess.check_output(['gsettings', *args], text=True).strip()


def touchpads():
    """Use currently attached input devices, never stale Xfce pointer profiles."""
    try:
        devices = subprocess.check_output(
            ['udevadm', 'info', '--export-db', '--subsystem-match=input',
             '--property-match=ID_INPUT_TOUCHPAD=1'], text=True, errors='replace',
            stderr=subprocess.PIPE)
    except (OSError, subprocess.CalledProcessError):
        print('触摸板：无法通过 udev 检测设备，跳过轻触点击。')
        return []
    names = set()
    for device in devices.split('\n\n'):
        lines = device.splitlines()
        if 'E: ID_INPUT_TOUCHPAD=1' not in lines:
            continue
        # Only the parent input record has NAME. Its event/mouse nodes repeat the tag.
        for line in lines:
            if line.startswith('E: NAME='):
                name = line.removeprefix('E: NAME=').strip('"')
                if name:
                    names.add(name)
    if not names:
        print('触摸板：未检测到触摸板，跳过轻触点击。')
    return sorted(names)


def xfce_tapping_paths():
    devices = touchpads()
    if devices and os.environ.get('XDG_SESSION_TYPE') == 'wayland':
        print('触摸板：Xfce Wayland 由合成器管理输入，跳过轻触点击。')
        return []
    # Match xfsettingsd's device-name conversion for the pointers channel.
    keys = {re.sub(r'[^a-zA-Z0-9_-]', '', name.replace(' ', '_')) for name in devices}
    return [f'/{key}/Properties/libinput_Tapping_Enabled' for key in sorted(keys) if key]


def import_gnome(bundle_path, conflict='skip', dry_run=False, home=None, state_root=None):
    """Install command shortcuts through GNOME's supported custom-keybinding API."""
    if not shutil.which('gsettings') or not shutil.which('dconf'):
        raise RuntimeError('GNOME 导入需要 gsettings 和 dconf。')
    schema = 'org.gnome.settings-daemon.plugins.media-keys'
    schemas = gsettings('list-schemas').splitlines()
    if schema not in schemas:
        raise RuntimeError('此 GNOME 未提供自定义全局快捷键接口。')
    bundle = read_bundle(bundle_path)
    home = Path(home or Path.home())
    base = '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/'
    paths = ast.literal_eval(gsettings('get', schema, 'custom-keybindings').removeprefix('@as '))
    existing = {p: ast.literal_eval(gsettings('get', 'org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:' + p, 'binding')) for p in paths}
    changes, skipped, backup = [], [], []
    for name, value in bundle.get('xfwm4_settings', {}).items():
        skipped.append(('xfwm4:/general/' + name, '此桌面设置仅适用于 Xfce', str(value).lower()))
    if bundle.get('xfce4_panel_settings'):
        skipped.append(('xfce4-panel:/panels', '此桌面设置仅适用于 Xfce', '底部任务栏透明并自动隐藏'))
    for item in bundle['shortcuts']:
        if item['group'] != 'commands':
            skipped.append((item['key'], 'GNOME 尚未支持此 Xfwm 动作', item['command']))
            continue  # Xfwm action names have no safe GNOME equivalent.
        key = item['key'].replace('<Primary>', '<Control>')
        ident = hashlib.sha256((item['group'] + '\0' + item['key']).encode()).hexdigest()[:16]
        path = base + 'manjaro-shortcut-kit-' + ident + '/'
        command = native(item['command'], home)
        if item['command'] == CLASH_COMMAND or command and command.split(maxsplit=1)[0] in {'xfce4-popup-whiskermenu', 'xfce4-appfinder', 'xfce4-screenshooter', 'xfce4-session-logout', 'xfce4-taskmanager', 'xfce4-display-settings', 'xfdesktop', 'xflock4', 'thunar', 'xkill'}:
            skipped.append((key, '此命令依赖 Xfce/X11，尚未转换为 GNOME 原生动作', command))
            continue
        if command == 'exo-open --launch TerminalEmulator':
            executable = next((x for x in ('kgx', 'gnome-terminal', 'ptyxis') if shutil.which(x)), None)
            if executable is None:
                skipped.append((key, '未找到 GNOME 终端程序', command)); continue
            command = executable
        occupied = next((p for p, binding in existing.items() if binding == key and p != path), None)
        old_command = gsettings('get', 'org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:' + path, 'command') if path in paths else None
        if occupied or (old_command is not None and ast.literal_eval(old_command) != command and conflict == 'skip'):
            skipped.append((key, occupied or path, command)); continue
        if old_command is not None and ast.literal_eval(old_command) == command:
            continue
        for suffix in ('name', 'command', 'binding'):
            target = path + suffix
            backup.append({'path': target, 'value': subprocess.run(['dconf', 'read', target], capture_output=True, text=True).stdout.strip()})
        if path not in paths:
            backup.append({'path': base[:-1], 'value': subprocess.run(['dconf', 'read', base[:-1]], capture_output=True, text=True).stdout.strip()})
        changes.append((path, key, command))
    all_changes = changes.copy()
    tap_path = '/org/gnome/desktop/peripherals/touchpad/tap-to-click'
    enable_tapping = False
    if bundle.get('enable_tap_to_click') and touchpads():
        if GNOME_TOUCHPAD not in schemas or 'tap-to-click' not in gsettings('list-keys', GNOME_TOUCHPAD).splitlines():
            skipped.append((tap_path, '此 GNOME 不支持轻触点击', 'true'))
        elif gsettings('get', GNOME_TOUCHPAD, 'tap-to-click') == 'true':
            print('触摸板：轻触点击已开启。')
        elif gsettings('writable', GNOME_TOUCHPAD, 'tap-to-click') != 'true':
            skipped.append((tap_path, '轻触点击设置不可写', 'true'))
        else:
            old = subprocess.check_output(['dconf', 'read', tap_path], text=True).strip()
            backup.append({'path': tap_path, 'value': old})
            all_changes.append((tap_path, 'true'))
            enable_tapping = True
            print('触摸板：开启轻触点击。')
    if dry_run or not all_changes:
        return all_changes, skipped, None
    state_root = Path(state_root or state_directory(home))
    backup_path = state_root / dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f') / 'restore.json'
    backup_path.parent.mkdir(parents=True, exist_ok=False)
    backup_path.write_text(json.dumps({'format_version': FORMAT_VERSION, 'backend': 'gnome', 'entries': backup}, ensure_ascii=False, indent=2) + '\n')
    for path, key, command in changes:
        target_schema = 'org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:' + path
        for suffix, value in [('name', '迁移快捷键'), ('command', command), ('binding', key)]:
            subprocess.run(['gsettings', 'set', target_schema, suffix, repr(value)], check=True)
        if path not in paths: paths.append(path)
    if changes:
        subprocess.run(['gsettings', 'set', schema, 'custom-keybindings', repr(paths)], check=True)
    if enable_tapping:
        subprocess.run(['gsettings', 'set', GNOME_TOUCHPAD, 'tap-to-click', 'true'], check=True)
    return all_changes, skipped, backup_path


def import_bundle(bundle_path, conflict='skip', dry_run=False, home=None, state_root=None):
    if not shutil.which('xfconf-query'):
        raise RuntimeError('未安装 xfconf-query；此迁移包仅适用于 Xfce。')
    bundle = read_bundle(bundle_path)
    home = Path(home or Path.home())
    changes, skipped, backup = [], [], []
    setting_changes = []
    file_backup = []
    window_items = [item for item in bundle['shortcuts'] if item['group'] == 'xfwm4']
    actions = [item['command'] for item in window_items if item['command']]
    if len(actions) != len(set(actions)):
        raise RuntimeError('迁移包中同一 Xfwm 动作对应多个快捷键；请先为每个动作保留一个绑定。')
    current_windows = window_bindings() if window_items else {}
    removals = {}
    autostart = None
    clash_helper = None
    if bundle.get('super_tap'):
        if os.environ.get('XDG_SESSION_TYPE') == 'wayland':
            skipped.append(('Super_L', 'xcape 仅支持 X11', '打开应用菜单'))
        else:
            if not shutil.which('xcape'):
                raise RuntimeError('Win 单键需要 xcape，请先运行 sudo pacman -S --needed xcape，再重新导入。')
            autostart = config_xml(home).parents[3] / 'autostart/xcape.desktop'
            content = '[Desktop Entry]\nType=Application\nName=Win key menu\nExec=xcape -e \'Super_L=Alt_L|F1\'\nOnlyShowIn=XFCE;\nTerminal=false\nHidden=false\n'
            if autostart.is_symlink():
                raise RuntimeError('xcape.desktop 是符号链接，请先人工检查：' + str(autostart))
            old = autostart.read_text() if autostart.exists() else None
            if old is not None and "Exec=xcape -e 'Super_L=Alt_L|F1'" in old and 'Hidden=true' not in old:
                autostart = None
            elif old is not None and conflict == 'skip':
                skipped.append(('Super_L', '已有不同的 xcape 自启动配置', '打开应用菜单'))
                autostart = None
            else:
                file_backup.append({'path': str(autostart), 'value': old})
    for item in bundle['shortcuts']:
        path = '/%s/custom/%s' % (item['group'], item['key'])
        wanted, existing = native(item['command'], home), query(path)
        duplicates = {old_path: value for old_path, value in current_windows.items()
                      if wanted and value == wanted and old_path != path} if item['group'] == 'xfwm4' else {}
        if duplicates and conflict == 'skip':
            skipped.append((path, '同一窗口动作已有绑定：' + ', '.join(duplicates), wanted))
            continue
        if existing is not None and existing != wanted and conflict == 'skip':
            skipped.append((path, existing, wanted))
            continue
        if item['group'] == 'commands' and item['command'] == CLASH_COMMAND:
            if os.environ.get('XDG_SESSION_TYPE') == 'wayland':
                skipped.append((path, 'Clash Club 窗口切换仅支持 X11', wanted))
                continue
            target = Path(wanted)
            if target.is_symlink():
                raise RuntimeError('clash-club-show 是符号链接，请先人工检查：' + wanted)
            script = Path(__file__).with_name('payload').joinpath('clash-club-show').read_text()
            previous = target.read_text() if target.exists() else None
            if previous != script or not os.access(target, os.X_OK):
                if previous is not None and conflict == 'skip':
                    skipped.append((path, '已有不同或不可执行的 Clash Club 脚本', wanted))
                    continue
                clash_helper = target
                mode = target.stat().st_mode & 0o777 if previous is not None else None
                file_backup.append({'path': wanted, 'value': previous, 'mode': mode})
        removals.update(duplicates)
        if existing == wanted and not duplicates:
            continue
        # Reapply even an unchanged desired binding after removing its duplicates,
        # so the running window manager receives a shortcut-added notification.
        changes.append((path, wanted))
        backup.append({'path': path, 'value': existing})
    saved_paths = {entry['path'] for entry in backup}
    for path, value in removals.items():
        if path not in saved_paths:
            backup.append({'path': path, 'value': value})
        print('移除重复窗口绑定：%s → %s' % (path, value))
    for path, value in changes:
        print('快捷键：%s → %s' % (path, value))
    overrides = []
    for group in sorted({path.split('/')[1] for path, _ in changes}):
        path = '/' + group + '/custom/override'
        old = query(path)
        if old != 'true':
            backup.append({'path': path, 'value': old, 'type': 'bool'})
            overrides.append(path)
    for name, value in bundle.get('xfwm4_settings', {}).items():
        path, wanted = '/general/' + name, str(value).lower()
        old = query(path, channel=WM_CHANNEL)
        if old not in (None, 'true', 'false'):
            raise RuntimeError('目标 Xfwm 布尔设置值无效：' + path)
        if old == wanted:
            continue
        if old is not None and conflict == 'skip':
            skipped.append(('xfwm4:' + path, old, wanted))
            continue
        setting_changes.append((WM_CHANNEL, path, wanted, 'bool'))
        backup.append({'channel': WM_CHANNEL, 'path': path, 'value': old, 'type': 'bool'})
        print('桌面设置：xfwm4:%s → %s' % (path, wanted))
    panel = bundle.get('xfce4_panel_settings', {})
    if panel:
        props = panel_properties()
        bases = list(bottom_panels(props))
        if not bases:
            skipped.append((PANEL_CHANNEL, '未找到底部水平面板', '任务栏外观与隐藏方式'))
        for base in bases:
            original = read_panel(props, base)
            for key in ('background_rgba', 'background_style', 'autohide_behavior'):
                path = base + key.replace('_', '-')
                old, wanted = original[key], panel[key]
                if old == wanted:
                    continue
                value_type = 'double-array' if key == 'background_rgba' else 'uint'
                if value_type == 'uint':
                    old = str(old) if old is not None else None
                    wanted = str(wanted)
                setting_changes.append((PANEL_CHANNEL, path, wanted, value_type))
                backup.append({'channel': PANEL_CHANNEL, 'path': path, 'value': old, 'type': value_type})
                print('任务栏：%s → %s' % (path, wanted))
    if bundle.get('enable_tap_to_click'):
        for path in xfce_tapping_paths():
            old = query(path, channel=POINTER_CHANNEL)
            if old == '1':
                print('触摸板：%s 轻触点击已开启。' % path.split('/')[1])
                continue
            if old not in (None, '0'):
                skipped.append(('pointers:' + path, '轻触点击设置值无效：' + old, '1'))
                continue
            setting_changes.append((POINTER_CHANNEL, path, '1', 'int'))
            backup.append({'channel': POINTER_CHANNEL, 'path': path, 'value': old, 'type': 'int'})
            print('触摸板：%s → 开启轻触点击' % path.split('/')[1])
    all_changes = changes + [(channel + ':' + path, value) for channel, path, value, _ in setting_changes]
    if clash_helper:
        print('Clash Club：安装窗口切换脚本 ' + str(clash_helper))
        all_changes.append((str(clash_helper), 'clash-club-show'))
    if autostart:
        print('Win 单键：安装 xcape 自启动（下次登录生效）')
    if dry_run:
        return all_changes, skipped, None
    if not all_changes and not file_backup:
        return all_changes, skipped, None
    state_root = Path(state_root or state_directory(home))
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup_path = state_root / stamp / 'restore.json'
    backup_path.parent.mkdir(parents=True, exist_ok=False)
    backup_path.write_text(json.dumps({'format_version': FORMAT_VERSION, 'entries': backup, 'files': file_backup}, ensure_ascii=False, indent=2) + '\n')
    print('修改前备份：' + str(backup_path), flush=True)
    if clash_helper:
        clash_helper.parent.mkdir(parents=True, exist_ok=True)
        clash_helper.write_text(script)
        clash_helper.chmod(0o755)
    if autostart:
        autostart.parent.mkdir(parents=True, exist_ok=True)
        autostart.write_text(content)
    for path in removals:
        reset(path)
    for path, value in changes:
        if path in current_windows and current_windows[path] == value and path not in removals:
            reset(path)
        set_value(path, value)
    for path in overrides:
        set_value(path, 'true', 'bool')
    for channel, path, value, value_type in setting_changes:
        if value_type == 'double-array':
            set_array_value(path, value, channel=channel)
        else:
            set_value(path, value, value_type, channel=channel)
    return all_changes, skipped, backup_path


def restore(restore_file, dry_run=False):
    data = json.loads(Path(restore_file).read_text())
    if data.get('format_version') != FORMAT_VERSION or not isinstance(data.get('entries'), list):
        raise RuntimeError('恢复文件格式无效。')
    if dry_run:
        return len(data['entries']) + len(data.get('files', []))
    for item in data.get('files', []):
        path = Path(item['path'])
        if path.is_symlink():
            raise RuntimeError('恢复目标已变为符号链接：' + str(path))
        if item['value'] is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(item['value'])
            if item.get('mode') is not None:
                path.chmod(item['mode'])
    for item in reversed(data['entries']):
        if data.get('backend') == 'gnome':
            command = ['dconf', 'reset', item['path']] if not item['value'] else ['dconf', 'write', item['path'], item['value']]
            subprocess.run(command, check=True)
        else:
            channel_args = {'channel': item['channel']} if 'channel' in item else {}
            if item['value'] is None:
                reset(item['path'], **channel_args)
            elif item.get('type') == 'double-array':
                values = item['value']
                if isinstance(values, str):
                    try:
                        values = json.loads(values)
                    except json.JSONDecodeError:
                        values = [float(v) for v in values.splitlines()[1:] if v.strip()]
                set_array_value(item['path'], values, channel=item['channel'])
            else:
                set_value(item['path'], item['value'], item.get('type', 'string'), **channel_args)
    return len(data['entries'])


def main():
    parser = argparse.ArgumentParser(description='迁移当前全局快捷键、Win 单键及受支持的 Xfce 桌面设置。')
    sub = parser.add_subparsers(dest='action', required=True)
    exp = sub.add_parser('export', help='从当前电脑导出用户快捷键')
    exp.add_argument('--output', required=True)
    exp.add_argument('--scope', choices=('all', 'custom'), default='all', help='默认 all：全部生效绑定；custom：仅差异')
    exp.add_argument('--current', help='用于测试或手动指定当前配置 XML')
    exp.add_argument('--system', default=str(DEFAULT_XML), help='系统默认配置 XML')
    imp = sub.add_parser('import', help='导入迁移文件')
    imp.add_argument('bundle')
    imp.add_argument('--conflict', choices=('skip', 'replace'), default='skip')
    imp.add_argument('--dry-run', action='store_true')
    imp.add_argument('--state-root')
    res = sub.add_parser('restore', help='恢复某次导入前的状态')
    res.add_argument('restore_file')
    res.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        if args.action == 'export':
            data = export_bundle(args.output, args.current, args.system, scope=args.scope)
            print('已导出 %d 条全局快捷键、%d 项桌面设置：%s；Win 单键：%s' % (len(data['shortcuts']), len(data.get('xfwm4_settings', {})), args.output, data.get('super_tap') or '无'))
        elif args.action == 'import':
            target = desktop()
            if target == 'gnome':
                changes, skipped, backup = import_gnome(args.bundle, args.conflict, args.dry_run, state_root=args.state_root)
            elif target == 'kde':
                raise RuntimeError('KDE Plasma 自动导入尚未实现；本次未迁移任何快捷键。')
            else:
                changes, skipped, backup = import_bundle(args.bundle, args.conflict, args.dry_run, state_root=args.state_root)
            print(('演练：将写入' if args.dry_run else '已写入') + ' %d 项快捷键/桌面设置；跳过 %d 项（冲突或不支持）。' % (len(changes), len(skipped)))
            if backup: print('恢复文件：' + str(backup))
            for path, old, new in skipped: print('未迁移：%s（原因/当前：%s；迁移：%s）' % (path, old, new))
        else:
            print(('演练：' if args.dry_run else '') + '已恢复 %d 项快捷键/桌面设置。' % restore(args.restore_file, args.dry_run))
    except (RuntimeError, OSError, subprocess.CalledProcessError, json.JSONDecodeError, ET.ParseError) as error:
        raise SystemExit('操作失败：' + str(error))


if __name__ == '__main__':
    main()
