# Manjaro Shortcut Kit · 全局快捷键迁移包

默认迁移当前 Xfce 桌面全部生效的全局快捷键，包括系统默认键、用户修改/新增的键、窗口管理器绑定和左 Win 单键菜单。旧版仅保存与默认值不同的项目，漏掉了 Ctrl+Alt+T、Win+E、Win+R 等；现在已取消该过滤。

## 新电脑安装 / 更新

在已经登录的 Xfce 图形桌面运行（不要 sudo 整个安装器）：

```bash
git clone https://github.com/jingpengju391/manjaro-shortcut-kit.git
cd manjaro-shortcut-kit
bash install.sh --check
bash install.sh --replace
```

已有项目先执行 `git pull --ff-only`。`--replace` 将迁移包中的按键设为旧电脑的对应动作，修改前自动备份。对 Xfwm 窗口动作，还会清理目标电脑上同一动作的旧绑定；其他无关绑定保留。省略该参数会保留目标电脑已占用的按键及同动作旧绑定，并逐项报告冲突。

### 触摸板轻触点击

运行 `bash install.sh` 时，安装器通过 `udevadm` 检测当前连接的触摸板。有触摸板就自动开启轻触点击，无需 `--replace`。单指轻点即可单击，原来的物理按压仍可使用。没有触摸板、设备检测失败或已经开启时，跳过此项。普通鼠标和其他触摸板偏好保持不变。

在 Xfce/X11 上，安装器为每个检测到的触摸板保存 libinput 设置。在 GNOME 上，安装器使用系统的 `tap-to-click` 设置。Xfce Wayland 会跳过此项。使用 `bash install.sh --check` 可预览检测结果，`bash install.sh --restore` 可恢复上次导入前的设置。

项目自带和新导出的迁移文件都默认包含 `"enable_tap_to_click": true`，不记录源电脑的设备名。设为 `false` 或使用缺少该字段的旧迁移文件时，安装器保留目标电脑原有的轻触点击设置。

### 底部任务栏

项目默认迁移当前电脑的底部 Xfce 面板样式。底部任务栏会始终自动隐藏，背景完全透明，面板中的图标和插件保持不变。安装器只处理目标电脑现有的底部面板，不会改动顶部或侧边面板。设置会进入备份，`--restore` 可恢复原来的隐藏方式和背景颜色。

### 关闭 Alt + 滚轮的整屏缩放

当前快照还记录了 `xfwm4` 通道的 `/general/zoom_desktop=false`。它是窗口管理器的桌面设置，不是键盘绑定；应用后 `Alt + 滚轮` 不再放大整个屏幕，普通滚动和应用内部缩放不受影响。

运行 `bash install.sh --check --replace` 可预览，再用 `bash install.sh --replace` 应用。该设置立即生效并持久保存，修改前的值会随其他配置备份，`--restore` 可恢复。未加 `--replace` 时，如果目标电脑已明确开启缩放，会保留原值并报告冲突。

后续导出会同步读取当前桌面缩放设置；旧迁移文件缺少 `xfwm4_settings` 时不会改动目标电脑的缩放偏好。GNOME 会报告此设置不支持，不会尝试写入 Xfce 配置。

### 修复 Alt+↑/↓ 无效

旧版本合并配置后，可能同时留下 Alt+F10 和 Alt+↑（最大化／还原）、Alt+F9 和 Alt+↓（最小化）。Xfwm 每个动作只使用一个绑定，因此重复配置可能使方向键失效。新版通过实时 xfconf 查询发现重复项，备份后移除旧键，并重新注册迁移键。即使方向键的配置原本已经存在，也会执行修复。

在目标电脑更新后运行：

```bash
git pull --ff-only
bash install.sh --check --replace
bash install.sh --replace
```

安装会通知正在运行的窗口管理器更新绑定；若仍无响应，注销并重新登录后再试。`bash install.sh --restore` 可恢复本次清理前的绑定。此修复针对同动作重复绑定，不代表其他 Alt 失效原因都已排除。

| 按键 | 源电脑动作 |
| --- | --- |
| Ctrl+Alt+T | 默认终端 |
| Win 单键（左 Super） | 应用菜单 |
| Win+E / Win+R | 文件管理器 / 运行程序 |
| Alt+Tab / Alt+Shift+Tab | 切换窗口 |
| Alt+Up / Alt+Down | 最大化与还原切换 / 最小化 |
| Print / Alt+Print / Shift+Print | 截图 / 窗口截图 / 区域截图 |
| Ctrl+Shift+A | Flameshot |
| Ctrl+Alt+C | Clash Club 托盘切换 |
| Ctrl+Alt+Q | QQ 托盘切换 |
| Ctrl+Alt+W | 微信托盘切换 |
| Ctrl+Alt+M / O / , / . | 音乐显示、播放暂停、上一首、下一首 |

完整的 83 条绑定见 `payload/user-shortcuts.json`，包含工作区切换和窗口移动快捷键。

在 Xfce/X11 上先用 `manjaro-app-bootstrap` 安装微信和 QQ，确认已部署 `~/.local/bin/wechat-show` 和 `~/.local/bin/qq-show`，再导入快捷键。按对应组合键会把前台窗口收回托盘，或把后台的原窗口唤到前台。应用未运行时会启动。

Clash Club 原生版也支持上述切换方式。请先安装 `clash-club` 和 `xdotool`，并确保系统有 `busctl`、`pgrep` 和 `flock`。导入时，安装器会在 Xfce/X11 上自动部署 `~/.local/bin/clash-club-show`。按 `Ctrl+Alt+C` 收回窗口不会退出应用或停止代理。`--restore` 会同时恢复本次改动的脚本和快捷键。

## Win 单键

源电脑使用 `~/.config/autostart/xcape.desktop` 将左 Super 映射为 Alt+F1。导出时识别此设置，导入时备份并安装自启动项；**重新登录后生效**，不会启动重复 xcape 进程。

若检查提示缺少 xcape，先安装：

```bash
sudo pacman -S --needed xcape
```

该机制只适用于 X11。Xfce Wayland 会明确报告无法迁移 Win 单键。

## 恢复

```bash
bash install.sh --restore
```

备份位于 `~/.local/state/manjaro-shortcut-kit/backups/`（支持 XDG_STATE_HOME），包含改动前的快捷键、触摸板轻触点击设置、受支持的 Xfwm 桌面设置和 xcape 自启动文件。恢复自启动文件后需重新登录。无实际改动的导入不会生成空备份。

## 刷新源电脑快照

```bash
python3 shortcut_kit.py export --output payload/user-shortcuts.json
python3 -m unittest discover -s tests -v
```

读取 Xfce 用户配置的 commands/custom、xfwm4/custom；当组未启用 custom/override 时才使用系统 default。不会把已被用户停用的默认键重新加入源快照。Win 单键设置也会检测并写入快照。桌面缩放优先读取实时 xfconf，避免磁盘 XML 尚未更新；指定 `--current` 时改读同目录下的 `xfwm4.xml`。若确实只需要旧版的差异快捷键导出，可指定 `--scope custom`，桌面缩放仍随快照保存。

## 桌面兼容范围

- **Xfce**：完整导入源快照的命令键、窗口管理器键及桌面缩放偏好；X11 支持源电脑的 Win 单键映射。
- **GNOME**：目前仅部分命令键可导入，Ctrl+Alt+T 会选择已安装的 GNOME 终端；Xfce 专属命令和窗口动作会逐项报告未支持。Win 单键保留 GNOME 原生行为。
- **KDE Plasma**：自动导入尚未实现，运行会明确停止。旧 README 提及的“KDE 导入助手”并不存在，不能认为已支持。

本次修复验证范围是 Xfce。GNOME/KDE 仍不能完整等价恢复所有 Xfce 动作。除 Clash Club 切换脚本外，迁移包不安装命令所需应用或脚本，微信、QQ、音乐、Flameshot 等仍需单独安装。应用内部的编辑器快捷键不属于桌面全局键，不在此包范围内。
