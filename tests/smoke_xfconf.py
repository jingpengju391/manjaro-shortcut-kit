"""Real xfconf round trip on a private bus and temporary configuration only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def child():
    sys.path.insert(0, str(ROOT))
    import shortcut_kit as kit
    state = Path(os.environ['XDG_STATE_HOME'])
    config = Path(os.environ['XDG_CONFIG_HOME'])
    bundle = ROOT / 'payload/user-shortcuts.json'
    clash_helper = Path.home() / '.local/bin/clash-club-show'
    kit.touchpads = lambda: ['Test:01 Touchpad']
    tapping = '/Test01_Touchpad/Properties/libinput_Tapping_Enabled'
    kit.set_value(tapping, '0', 'int', channel='pointers')
    kit.set_array_value('/panels', [1, 7], 'int')
    top = '/panels/panel-1/'
    kit.set_value(top + 'position', 'p=9;x=0;y=0', channel='xfce4-panel')
    panel = '/panels/panel-7/'

    def rgba():
        raw = kit.query(panel + 'background-rgba', channel='xfce4-panel')
        return [float(v) for v in raw.splitlines()[1:] if v.strip()]

    kit.set_value(panel + 'position', 'p=8;x=0;y=0', channel='xfce4-panel')
    kit.set_value(panel + 'autohide-behavior', '0', 'uint', channel='xfce4-panel')
    kit.set_value(panel + 'background-style', '0', 'uint', channel='xfce4-panel')
    kit.set_array_value(panel + 'background-rgba', [0.1, 0.2, 0.3, 1.0])
    kit.set_value('/general/zoom_desktop', 'true', 'bool', channel='xfwm4')
    preview = kit.import_bundle(bundle, conflict='replace', dry_run=True, state_root=state/'backups')
    assert ('xfwm4:/general/zoom_desktop', 'false') in preview[0]
    assert ('pointers:' + tapping, '1') in preview[0]
    assert ('xfce4-panel:' + panel + 'autohide-behavior', '2') in preview[0]
    assert rgba() == [0.1, 0.2, 0.3, 1.0]
    assert kit.query(tapping, channel='pointers') == '0'
    assert preview[2] is None
    assert not clash_helper.exists()
    assert not (state/'backups').exists()
    assert kit.query('/general/zoom_desktop', channel='xfwm4') == 'true'
    changes, skipped, backup = kit.import_bundle(bundle, conflict='replace', state_root=state/'backups')
    assert not skipped, skipped
    assert len(changes) == len(kit.read_bundle(bundle)['shortcuts']) + 6
    assert kit.query(tapping, channel='pointers') == '1'
    assert kit.query(panel + 'autohide-behavior', channel='xfce4-panel') == '2'
    assert kit.query(panel + 'background-style', channel='xfce4-panel') == '1'
    assert rgba() == [0.85, 0.05, 0.05, 0.0]
    assert kit.query(top + 'autohide-behavior', channel='xfce4-panel') is None
    assert kit.panel_settings(live=True) == kit.read_bundle(bundle)['xfce4_panel_settings']
    assert kit.query('/general/zoom_desktop', channel='xfwm4') == 'false'
    assert kit.xfwm4_settings(config/'shortcuts.xml', live=True) == {'zoom_desktop': False}
    assert kit.query('/commands/custom/<Primary><Alt>t') == 'exo-open --launch TerminalEmulator'
    assert kit.query('/commands/custom/<Primary><Alt>c') == str(clash_helper)
    assert os.access(clash_helper, os.X_OK)
    assert clash_helper.read_bytes() == (ROOT / 'payload/clash-club-show').read_bytes()
    assert kit.query('/commands/custom/<Primary><Alt>q') == str(Path.home() / '.local/bin/qq-show')
    assert kit.query('/commands/custom/<Primary><Alt>w') == str(Path.home() / '.local/bin/wechat-show')
    assert kit.query('/commands/custom/<Super>e') == 'thunar'
    assert kit.query('/commands/custom/override') == 'true'
    assert (config/'autostart/xcape.desktop').is_file()
    assert kit.import_bundle(bundle, state_root=state/'backups')[2] is None
    # Reproduce the destination machine: migration keys already exist alongside
    # the destination's F9/F10 defaults. A repeat install must repair this too.
    kit.set_value('/xfwm4/custom/<Alt>F10', 'maximize_window_key')
    kit.set_value('/xfwm4/custom/<Alt>F9', 'hide_window_key')
    changes, skipped, repair = kit.import_bundle(bundle, conflict='replace', state_root=state/'backups')
    assert not skipped
    assert kit.query('/xfwm4/custom/<Alt>F10') is None
    assert kit.query('/xfwm4/custom/<Alt>F9') is None
    assert kit.query('/xfwm4/custom/<Alt>Up') == 'maximize_window_key'
    assert kit.query('/xfwm4/custom/<Alt>Down') == 'hide_window_key'
    assert kit.import_bundle(bundle, conflict='replace', state_root=state/'backups')[2] is None
    kit.restore(repair)
    assert kit.query('/xfwm4/custom/<Alt>F10') == 'maximize_window_key'
    assert kit.query('/xfwm4/custom/<Alt>F9') == 'hide_window_key'
    kit.reset('/xfwm4/custom/<Alt>F10')
    kit.reset('/xfwm4/custom/<Alt>F9')
    kit.restore(backup)
    assert kit.query(tapping, channel='pointers') == '0'
    assert kit.query(panel + 'autohide-behavior', channel='xfce4-panel') == '0'
    assert kit.query(panel + 'background-style', channel='xfce4-panel') == '0'
    assert rgba() == [0.1, 0.2, 0.3, 1.0]
    assert kit.query('/general/zoom_desktop', channel='xfwm4') == 'true'
    assert kit.query('/commands/custom/<Primary><Alt>t') is None
    assert kit.query('/commands/custom/<Primary><Alt>c') is None
    assert not clash_helper.exists()
    assert kit.query('/commands/custom/override') is None
    assert not (config/'autostart/xcape.desktop').exists()
    print('PASS: all bindings, terminal, Super, duplicate window actions, desktop zoom, bottom panel, tap to click, dry run, idempotency, backup and restore')


if __name__ == '__main__':
    if '--child' in sys.argv:
        child()
    else:
        with tempfile.TemporaryDirectory(prefix='shortcut-kit-smoke-') as folder:
            env = dict(os.environ, HOME=folder, XDG_CONFIG_HOME=folder+'/config', XDG_STATE_HOME=folder+'/state',
                       XDG_CACHE_HOME=folder+'/cache', XDG_CURRENT_DESKTOP='XFCE', XDG_SESSION_TYPE='x11')
            subprocess.run(['dbus-run-session', '--', sys.executable, __file__, '--child'], env=env, check=True)
            # xfconfd flushes its temporary XML asynchronously when its private bus exits.
            time.sleep(1)
