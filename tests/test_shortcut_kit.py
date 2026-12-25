import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).parents[1]))
import shortcut_kit as kit


XML_HEAD = '<?xml version="1.0"?><channel name="xfce4-keyboard-shortcuts"><property name="commands"><property name="{section}">'
XML_TAIL = '</property></property><property name="xfwm4"><property name="{section}">{xfwm}</property></property></channel>'


def xml(commands, xfwm='', section='custom'):
    return XML_HEAD.format(section=section) + commands + XML_TAIL.format(xfwm=xfwm, section=section)


class ShortcutKitTests(unittest.TestCase):
    def setUp(self):
        patcher = patch('shortcut_kit.window_bindings', return_value={})
        self.windows = patcher.start()
        self.addCleanup(patcher.stop)

    @patch.dict('os.environ', {'XDG_SESSION_TYPE': 'x11'})
    @patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query')
    @patch('shortcut_kit.query')
    def test_clash_helper_conflict_and_restore(self, query, _which):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            helper = home / '.local/bin/clash-club-show'
            helper.parent.mkdir(parents=True)
            helper.write_text('custom script')
            helper.chmod(0o640)
            bundle = home / 'bundle.json'
            bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [
                {'group': 'commands', 'key': '<Primary><Alt>c', 'command': kit.CLASH_COMMAND}]}))
            query.return_value = str(helper)
            changes, skipped, backup = kit.import_bundle(bundle, home=home, state_root=home/'state')
            self.assertEqual((changes, len(skipped), backup), ([], 1, None))
            self.assertEqual(helper.read_text(), 'custom script')
            changes, skipped, backup = kit.import_bundle(bundle, 'replace', home=home, state_root=home/'state')
            self.assertEqual((len(changes), skipped), (1, []))
            self.assertTrue(helper.stat().st_mode & 0o100)
            kit.restore(backup)
            self.assertEqual(helper.read_text(), 'custom script')
            self.assertEqual(helper.stat().st_mode & 0o777, 0o640)

    def test_duplicate_window_action_replace_dry_run_skip_and_restore(self):
        up = '/xfwm4/custom/<Alt>Up'
        f10 = '/xfwm4/custom/<Alt>F10'
        unrelated = '/xfwm4/custom/<Alt>Tab'
        original = {up: 'maximize_window_key', f10: 'maximize_window_key',
                    unrelated: 'cycle_windows_key', '/xfwm4/custom/override': 'true'}
        for mode, dry_run in [('skip', False), ('replace', True), ('replace', False)]:
            with self.subTest(mode=mode, dry_run=dry_run), tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                bundle = folder/'bundle.json'
                bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [
                    {'group': 'xfwm4', 'key': '<Alt>Up', 'command': 'maximize_window_key'}]}))
                live = dict(original)
                self.windows.return_value = {up: live[up], f10: live[f10], unrelated: live[unrelated]}
                events = []
                def setter(path, value, value_type='string'):
                    events.append(('set', path))
                    live[path] = value
                def resetter(path):
                    events.append(('reset', path))
                    live.pop(path, None)
                with patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query'), \
                        patch('shortcut_kit.query', side_effect=live.get), \
                        patch('shortcut_kit.set_value', side_effect=setter), \
                        patch('shortcut_kit.reset', side_effect=resetter):
                    changes, skipped, backup = kit.import_bundle(bundle, mode, dry_run, state_root=folder/'state')
                    if mode == 'skip' or dry_run:
                        self.assertEqual(live, original)
                        self.assertEqual(events, [])
                        self.assertIsNone(backup)
                        self.assertFalse((folder/'state').exists())
                        self.assertEqual(bool(skipped), mode == 'skip')
                    else:
                        self.assertNotIn(f10, live)
                        self.assertEqual(live[up], 'maximize_window_key')
                        self.assertEqual(live[unrelated], original[unrelated])
                        self.assertLess(events.index(('reset', f10)), events.index(('set', up)))
                        kit.restore(backup)
                        self.assertEqual(live, original)

    def test_export_keeps_only_added_and_changed_bindings(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder); current, system, output = folder/'current.xml', folder/'system.xml', folder/'out.json'
            system.write_text(xml('<property name="&lt;Alt&gt;F2" type="string" value="default-run"/>', section='default'))
            current.write_text(xml('<property name="&lt;Alt&gt;F2" type="string" value="my-run"/><property name="&lt;Primary&gt;a" type="string" value="/tmp/home/bin/tool"/>', '<property name="&lt;Alt&gt;F4" type="string" value="close_window_key"/>'))
            data = kit.export_bundle(output, current, system, home='/tmp/home', scope='custom')
            self.assertEqual([(x['group'], x['key']) for x in data['shortcuts']], [('commands', '<Alt>F2'), ('commands', '<Primary>a'), ('xfwm4', '<Alt>F4')])
            self.assertEqual(data['shortcuts'][1]['command'], '${HOME}/bin/tool')
            self.assertEqual(json.loads(output.read_text())['format_version'], 1)

    @patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query')
    @patch('shortcut_kit.set_value')
    @patch('shortcut_kit.query')
    def test_import_skips_conflict_and_writes_backup(self, query, set_value, _which):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder); bundle = folder/'bundle.json'
            bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [
                {'group': 'commands', 'key': '<Primary>a', 'command': '${HOME}/tool'},
                {'group': 'xfwm4', 'key': '<Alt>F4', 'command': 'close_window_key'}]}))
            query.side_effect = ['other', None, 'true']
            changes, skipped, backup = kit.import_bundle(bundle, home=folder/'newhome', state_root=folder/'state')
            self.assertEqual(changes, [('/xfwm4/custom/<Alt>F4', 'close_window_key')])
            self.assertEqual(len(skipped), 1)
            self.assertTrue(backup.is_file())
            self.assertEqual(json.loads(backup.read_text())['entries'][0]['value'], None)
            set_value.assert_called_once_with('/xfwm4/custom/<Alt>F4', 'close_window_key')

    @patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query')
    @patch('shortcut_kit.query', return_value=None)
    def test_dry_run_does_not_create_backup(self, _query, _which):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder); bundle = folder/'bundle.json'
            bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [{'group': 'commands', 'key': 'F9', 'command': 'tool'}]}))
            changes, skipped, backup = kit.import_bundle(bundle, dry_run=True, state_root=folder/'state')
            self.assertEqual(len(changes), 1); self.assertFalse(skipped); self.assertIsNone(backup)

    def test_all_exports_defaults_and_super_combos_but_not_disabled_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            system, current = folder/'system.xml', folder/'current.xml'
            bindings = ('<property name="&lt;Primary&gt;&lt;Alt&gt;t" type="string" value="exo-open --launch TerminalEmulator"/>'
                        '<property name="&lt;Super&gt;e" type="string" value="thunar"/>')
            system.write_text(xml(bindings + '<property name="F9" type="string" value="disabled"/>', section='default'))
            current.write_text(xml(bindings + '<property name="override" type="bool" value="true"/>'))
            result = kit.export_bundle(folder/'out.json', current, system, home=folder)
            self.assertIs(result['enable_tap_to_click'], True)
            self.assertEqual({x['key'] for x in result['shortcuts']}, {'<Primary><Alt>t', '<Super>e'})
            self.assertEqual(result['scope'], 'all')
            current.write_text(xml(''))
            self.assertEqual(len(kit.active_shortcuts(current, system)), 3)

    @patch.dict('os.environ', {'XDG_SESSION_TYPE': 'x11'})
    @patch('shortcut_kit.shutil.which', return_value='/usr/bin/xcape')
    def test_super_tap_install_and_restore(self, _which):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with patch.dict('os.environ', {'XDG_CONFIG_HOME': str(folder/'config')}):
                bundle = folder/'bundle.json'
                bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [], 'super_tap': 'Super_L=Alt_L|F1'}))
                _, _, backup = kit.import_bundle(bundle, home=folder, state_root=folder/'state')
                path = folder/'config/autostart/xcape.desktop'
                self.assertIn("Exec=xcape -e 'Super_L=Alt_L|F1'", path.read_text())
                self.assertEqual(kit.super_autostart(folder), 'Super_L=Alt_L|F1')
                kit.restore(backup)
                self.assertFalse(path.exists())

    @patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query')
    @patch('shortcut_kit.set_value')
    @patch('shortcut_kit.query', return_value=None)
    def test_fresh_xfce_enables_custom_bindings(self, _query, setter, _which):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            bundle = folder/'bundle.json'
            bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': [{'group': 'commands', 'key': '<Primary><Alt>t', 'command': 'terminal'}]}))
            kit.import_bundle(bundle, state_root=folder/'state')
            setter.assert_any_call('/commands/custom/override', 'true', 'bool')


class PanelTests(unittest.TestCase):
    def test_only_active_horizontal_bottom_panels(self):
        props = {'/panels': '13'}
        for n in range(14):
            props[f'/panels/panel-{n}/position'] = f'p={n};x=0;y=0'
        props['/panels/panel-13/position'] = 'p=8;x=0;y=0'
        self.assertEqual(list(kit.bottom_panels(props)), [f'/panels/panel-{n}/' for n in (4, 8, 10, 12)])
        props['/panels'] = '[4,8,9,10]'
        props['/panels/panel-4/mode'] = '1'
        props['/panels/panel-8/mode'] = '2'
        self.assertEqual(list(kit.bottom_panels(props)), ['/panels/panel-10/'])


class XfwmSettingsTests(unittest.TestCase):
    def test_zoom_import_conflicts_dry_run_idempotency_and_restore(self):
        path = '/general/zoom_desktop'
        for original in (None, 'true', 'false'):
            for mode, dry_run in [('skip', False), ('replace', True), ('replace', False)]:
                with self.subTest(original=original, mode=mode, dry_run=dry_run), tempfile.TemporaryDirectory() as folder:
                    folder = Path(folder)
                    bundle = folder/'bundle.json'
                    bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce',
                                                  'shortcuts': [], 'xfwm4_settings': {'zoom_desktop': False}}))
                    live = {} if original is None else {(kit.WM_CHANNEL, path): original}
                    before = dict(live)

                    def getter(key, channel=kit.CHANNEL):
                        return live.get((channel, key))

                    def setter(key, value, value_type='string', channel=kit.CHANNEL):
                        self.assertEqual((channel, key, value_type), (kit.WM_CHANNEL, path, 'bool'))
                        live[(channel, key)] = value

                    def resetter(key, channel=kit.CHANNEL):
                        self.assertEqual(channel, kit.WM_CHANNEL)
                        live.pop((channel, key), None)

                    with patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query'), \
                            patch('shortcut_kit.query', side_effect=getter), \
                            patch('shortcut_kit.set_value', side_effect=setter) as write, \
                            patch('shortcut_kit.reset', side_effect=resetter):
                        changes, skipped, backup = kit.import_bundle(bundle, mode, dry_run, state_root=folder/'state')
                        conflict = original == 'true' and mode == 'skip'
                        self.assertEqual(bool(skipped), conflict)
                        if dry_run or original == 'false' or conflict:
                            self.assertEqual(live, before)
                            write.assert_not_called()
                            self.assertIsNone(backup)
                            self.assertFalse((folder/'state').exists())
                        else:
                            self.assertEqual(changes, [('xfwm4:' + path, 'false')])
                            self.assertEqual(live[(kit.WM_CHANNEL, path)], 'false')
                            entry = json.loads(backup.read_text())['entries'][0]
                            self.assertEqual(entry, {'channel': 'xfwm4', 'path': path, 'type': 'bool', 'value': original})
                            self.assertEqual(kit.import_bundle(bundle, state_root=folder/'state'), ([], [], None))
                            kit.restore(backup)
                            self.assertEqual(live, before)

    @patch('shortcut_kit.panel_properties', return_value={})
    def test_export_reads_live_zoom_instead_of_stale_xml(self, _panels):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            current, system = folder/'shortcuts.xml', folder/'system.xml'
            current.write_text(xml(''))
            system.write_text(xml('', section='default'))
            (folder/'xfwm4.xml').write_text('<channel name="xfwm4"><property name="general">'
                                          '<property name="zoom_desktop" type="bool" value="true"/>'
                                          '</property></channel>')
            with patch('shortcut_kit.config_xml', return_value=current), \
                    patch('shortcut_kit.super_autostart', return_value=None), \
                    patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query'), \
                    patch('shortcut_kit.query', return_value='false') as query:
                data = kit.export_bundle(folder/'live.json', system=system)
                self.assertEqual(data['xfwm4_settings'], {'zoom_desktop': False})
                query.assert_called_once_with('/general/zoom_desktop', channel='xfwm4')
                query.reset_mock()
                data = kit.export_bundle(folder/'offline.json', current=current, system=system)
                self.assertEqual(data['xfwm4_settings'], {'zoom_desktop': True})
                query.assert_not_called()

    def test_invalid_settings_rejected_before_writing(self):
        for settings in (None, [], {'zoom_desktop': 'false'}, {'zoom_desktop': 0}, {'unknown': False}):
            with self.subTest(settings=settings), tempfile.TemporaryDirectory() as folder:
                bundle = Path(folder)/'bundle.json'
                bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce',
                                              'shortcuts': [], 'xfwm4_settings': settings}))
                with self.assertRaisesRegex(RuntimeError, '桌面设置格式无效'):
                    kit.read_bundle(bundle)

    def test_legacy_bundle_leaves_desktop_settings_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder)/'bundle.json'
            bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce', 'shortcuts': []}))
            with patch('shortcut_kit.shutil.which', return_value='/usr/bin/xfconf-query'), \
                    patch('shortcut_kit.query') as query, patch('shortcut_kit.set_value') as write:
                self.assertEqual(kit.import_bundle(bundle, state_root=Path(folder)/'state'), ([], [], None))
                query.assert_not_called()
                write.assert_not_called()


@patch.dict('os.environ', {'XDG_SESSION_TYPE': 'x11'})
class TouchpadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bundle = self.root / 'bundle.json'
        self.bundle.write_text(json.dumps({'format_version': 1, 'desktop': 'xfce',
                                           'shortcuts': [], 'enable_tap_to_click': True}))
        which = patch('shortcut_kit.shutil.which', return_value='/usr/bin/tool')
        which.start()
        self.addCleanup(which.stop)

    @patch('shortcut_kit.subprocess.check_output')
    def test_only_current_udev_touchpads_have_paths(self, output):
        output.return_value = (
            'E: NAME="Mouse Touchpad"\nE: ID_INPUT_MOUSE=1\n\n'
            'E: NAME="Touchscreen"\nE: ID_INPUT_TOUCHSCREEN=1\n\n'
            'E: NAME="MSFT0001:01 06CB:CE44 Touchpad"\nE: ID_INPUT_TOUCHPAD=1\n\n'
            'E: NAME="SynPS/2 Synaptics TouchPad"\nE: ID_INPUT_TOUCHPAD=1\n\n'
            'E: NAME="SynPS/2 Synaptics TouchPad"\nE: ID_INPUT_TOUCHPAD=1\n\n'
            'E: DEVNAME=/dev/input/event3\nE: ID_INPUT_TOUCHPAD=1\n')
        self.assertEqual(kit.xfce_tapping_paths(), [
            '/MSFT000101_06CBCE44_Touchpad/Properties/libinput_Tapping_Enabled',
            '/SynPS2_Synaptics_TouchPad/Properties/libinput_Tapping_Enabled'])

    @patch('shortcut_kit.query')
    @patch('shortcut_kit.set_value')
    @patch('shortcut_kit.subprocess.check_output')
    def test_no_touchpad_or_unavailable_detection_does_nothing(self, output, write, query):
        output.return_value = 'E: NAME="Mouse"\nE: ID_INPUT_MOUSE=1\n'
        for error in (None, FileNotFoundError()):
            output.side_effect = error
            self.assertEqual(kit.import_bundle(self.bundle, state_root=self.root), ([], [], None))
        query.assert_not_called()
        write.assert_not_called()

    @patch.dict('os.environ', {'XDG_SESSION_TYPE': 'wayland'})
    @patch('shortcut_kit.touchpads', return_value=['Touchpad'])
    @patch('shortcut_kit.query')
    def test_xfce_wayland_leaves_pointers_alone(self, query, _devices):
        self.assertEqual(kit.import_bundle(self.bundle, state_root=self.root), ([], [], None))
        query.assert_not_called()

    @patch('shortcut_kit.touchpads', return_value=['A', 'B', 'C'])
    @patch('shortcut_kit.reset')
    @patch('shortcut_kit.set_value')
    @patch('shortcut_kit.query')
    def test_default_import_enables_disabled_and_unset_only_and_restores(self, query, write, reset, _devices):
        a, b = [f'/{name}/Properties/libinput_Tapping_Enabled' for name in 'AB']
        query.side_effect = ['0', None, '1'] * 2 + ['1'] * 3
        preview = kit.import_bundle(self.bundle, dry_run=True, state_root=self.root)
        self.assertEqual(preview, ([('pointers:' + a, '1'), ('pointers:' + b, '1')], [], None))
        write.assert_not_called()
        changes, skipped, backup = kit.import_bundle(self.bundle, state_root=self.root)
        self.assertEqual((changes, skipped), preview[:2])
        self.assertEqual(write.call_count, 2)
        for path in (a, b):
            write.assert_any_call(path, '1', 'int', channel='pointers')
        self.assertEqual(kit.import_bundle(self.bundle, state_root=self.root), ([], [], None))
        self.assertEqual(write.call_count, 2)
        kit.restore(backup)
        write.assert_called_with(a, '0', 'int', channel='pointers')
        reset.assert_called_once_with(b, channel='pointers')

    @patch('shortcut_kit.touchpads')
    def test_disabled_or_invalid_flag_never_probes_devices(self, devices):
        bundle = json.loads(self.bundle.read_text())
        bundle['enable_tap_to_click'] = False
        self.bundle.write_text(json.dumps(bundle))
        self.assertEqual(kit.import_bundle(self.bundle, state_root=self.root), ([], [], None))
        bundle['enable_tap_to_click'] = 'false'
        self.bundle.write_text(json.dumps(bundle))
        with self.assertRaisesRegex(RuntimeError, 'enable_tap_to_click'):
            kit.import_bundle(self.bundle, state_root=self.root)
        devices.assert_not_called()

    @patch('shortcut_kit.touchpads')
    @patch('shortcut_kit.gsettings')
    @patch('shortcut_kit.subprocess.check_output', return_value='false\n')
    @patch('shortcut_kit.subprocess.run')
    def test_gnome_checks_hardware_and_restores_tapping(self, run, read, settings, devices):
        schema = 'org.gnome.settings-daemon.plugins.media-keys'
        path = '/org/gnome/desktop/peripherals/touchpad/tap-to-click'
        settings.side_effect = lambda *args: {
            ('list-schemas',): schema + '\n' + kit.GNOME_TOUCHPAD,
            ('get', schema, 'custom-keybindings'): '[]',
            ('list-keys', kit.GNOME_TOUCHPAD): 'tap-to-click',
            ('get', kit.GNOME_TOUCHPAD, 'tap-to-click'): 'false',
            ('writable', kit.GNOME_TOUCHPAD, 'tap-to-click'): 'true',
        }[args]
        devices.return_value = []
        self.assertEqual(kit.import_gnome(self.bundle, state_root=self.root), ([], [], None))
        read.assert_not_called()
        devices.return_value = ['Touchpad']
        preview = kit.import_gnome(self.bundle, dry_run=True, state_root=self.root)
        self.assertEqual(preview, ([(path, 'true')], [], None))
        run.assert_not_called()
        _, _, backup = kit.import_gnome(self.bundle, state_root=self.root)
        run.assert_called_once_with(['gsettings', 'set', kit.GNOME_TOUCHPAD, 'tap-to-click', 'true'], check=True)
        kit.restore(backup)
        run.assert_called_with(['dconf', 'write', path, 'false'], check=True)
