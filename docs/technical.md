# 技术方案文档（Technical）

> 定义技术选型、架构与关键实现。原则：简单可靠、稳定推进、少依赖。

## 1. 技术选型

| 项 | 选择 | 说明 |
|----|------|------|
| 语言 | Python 3.14 | 环境已装（3.14.6） |
| GUI 框架 | PySide6 (Qt6) 6.11.2 | 跨版本稳定 ABI（cp310-abi3） |
| 剪贴板监听 | `QClipboard.dataChanged` 信号 | Qt 原生通知，无需轮询，不漏、省资源 |
| 图片存储 | `QImage` 转 PNG 存 `data/images/` | Qt 原生，JSON 只存文件名 |
| 图片 OCR | `rapidocr_onnxruntime`（ONNX Runtime + PP-OCR 模型） | 自带中英文模型、离线识别、纯 pip 无外部二进制 |
| 数据存储 | JSON 文件（`data/history.json` + `data/settings.json`） | 无数据库依赖 |
| 托盘 | `QSystemTrayIcon` | Qt 内置 |
| 全局快捷键 | `GetAsyncKeyState` 轮询（ctypes，50ms 边沿触发） | 零第三方依赖，稳定可靠 |
| 开机自启 | `winreg` 写注册表 Run 键 | Python 内置 |
| 打包 | PyInstaller → .exe | M8 |

> 历史：原计划 Electron，因环境下载的 Electron 二进制损坏（实为 Node、`require('electron')` 失效）而放弃，详见 devlog。

## 2. 架构（模块划分）

```
main.py                 # 入口：QApplication、主窗口、托盘、生命周期
app/
├── ui.py               # 主窗口 + 卡片列表 + 搜索/筛选/设置界面
├── frosted.py          # 自绘毛玻璃底图（截屏 → 缩小模糊 → 按窗口位置裁取 + 主题薄层）
├── clipboard_watcher.py# 连接 dataChanged 信号，读取文字/图片，去重
├── store.py            # JSON 读写、设置、过期清理、条数上限
├── stats.py            # 使用统计（按天记录新增文字/图片条数，独立 stats.json）
├── ocr.py              # 后台线程串行 OCR，结果经 Qt 信号回传
├── paste.py            # 复制回剪贴板 / 自动粘贴（模拟 Ctrl+V）
├── hotkey.py           # 全局快捷键 Ctrl+Shift+V（GetAsyncKeyState 轮询）
├── autostart.py        # 开机自启（写注册表 Run 键）
├── paths.py            # 资源/数据路径（区分开发与打包；支持自定义数据目录）
├── datadir.py          # 数据目录占用统计与迁移校验
├── single_instance.py  # 单实例保护（命名互斥量）+ 二次启动唤起
└── win32.py            # Windows 原生辅助（窗口强制置前、深色标题栏）
assets/                 # 应用/托盘图标
twin/                   # 数字分身个人主页（单文件 HTML，托盘入口打开）
data/                   # 运行时生成：history.json / settings.json / images/
```

## 3. 数据结构（history.json）

```json
{
  "version": 1,
  "items": [
    {
      "id": "时间戳+随机串",
      "type": "text" | "image",
      "text": "文字内容（type=text 时有值）",
      "imageFile": "images/xxxx.png（type=image 时有值）",
      "hash": "图片 PNG 内容的 SHA-256（type=image 时用于去重）",
      "ocrText": "OCR 识别出的图中文字（type=image 时，可空字符串）",
      "ocrDone": true,
      "createdAt": 1730000000000,
      "pinned": false
    }
  ]
}
```

设置（settings.json）：`retentionDays`（默认 30）、`pasteMode`（"copy" | "autopaste"）、`autoStart`、`theme`（默认 "pink"）、`frosted`（默认 `true`）。

## 4. 关键实现

### 4.1 剪贴板监听
- 连接 `QGuiApplication.clipboard().dataChanged` 信号。
- 回调里依次尝试 `clipboard.image()`（图片）与 `clipboard.text()`（文字）。
- 与「最新一条」比对去重：相同则仅更新时间，不同则新增。
- 空内容忽略。
- 暂停记录（`watcher.set_paused(True)`）时，回调在读取剪贴板前直接返回；暂停时若存在「忽略下一次」标记会一并清除，恢复后第一次复制正常记录。

### 4.2 过期清理
- `cleanup()`：删除 `!pinned && age > retentionDays` 的条目及其图片文件。
- `retentionDays <= 0` 表示**永久保留**，跳过按时间清理（条数上限仍生效）。
- 触发：应用启动时 + `QTimer` 每小时一次。

### 4.3 自动粘贴（M7）
- 复制回剪贴板后，隐藏窗口，用 `ctypes` 调 `keybd_event` 模拟 `Ctrl+V`。
- 默认「复制回剪贴板」，零风险。

### 4.4 多选批量删除
- 主窗口顶部「多选」开关进入多选模式：卡片左下角出现 `QCheckBox`，点击卡片主体切换勾选（不再复制）。
- 操作条提供「全选（仅可见项）/ 删除选中 (N) / 取消」；删除前弹确认框。
- `store.remove_items(ids)`：批量删除并同步删除图片文件，只 `_save()` 一次。

### 4.5 图片检索（OCR）
- 图片入库后，`OcrService`（`app/ocr.py`）在后台线程用 RapidOCR 识别图中文字，结果写入 `ocrText` 并标记 `ocrDone=true`（空结果也标记，避免反复识别；**识别失败则不标记，下次启动重试**）。
- 历史图片（无 `ocrDone` 字段）在启动 `load_items` 时自动回填识别。
- OCR 串行执行：单后台线程 + `queue.Queue`，模型懒加载（首次调用才初始化），避免并发加载多份模型。
- 识别结果经 Qt 信号 `result_ready(item_id, text)` 跨线程回传主线程，更新 store 与对应卡片。
- 搜索时图片按 `ocrText` 子串匹配（不区分大小写，与文字同规则）。

### 4.6 条数上限
- 历史最多保留 `MAX_ITEMS = 500` 条（`app/store.py` 常量）。
- 超过上限时 `_trim_to_cap()` 从最旧往新删除**非置顶**条目（含图片文件），置顶项豁免。

### 4.7 导出 / 导入（本地备份）
- 导出：`store.export_to_file(path)` 生成单个 JSON 文件，结构 `{app, version, exportedAt, items}`；图片条目的 `imageData` 为 PNG 的 base64。
- 导入：`store.read_backup(path)` 解析校验（不改 store），`store.apply_import(items, replace)` 写入；图片从 base64 解码写回 `images/` 并重新生成文件名与 hash；`replace=True` 时先 `clear()`。
- 合并导入按内容去重：文字按 `text`、图片按 `hash`。
- 入口：设置面板底部「导出历史 / 导入历史」，`QFileDialog` 选路径，导入时 `QMessageBox` 让用户选合并/覆盖。

### 4.8 主题
- 5 个预设主题定义在 `app/ui.py` 的 `THEMES` 字典（pink/white/blue/green/dark），每个含 9 个色槽；`build_style(palette)` 用色槽生成 QSS。
- 当前主题存于 `settings.json` 的 `theme`（默认 `pink`）；`get_palette(key)` 对未知 key 回退 pink。
- 主题切换：设置面板选主题 → `store.set_theme` 落盘 → `MainWindow.apply_theme()` 重新 `setStyleSheet`。

### 4.9 工程：打包脚本与单元测试
- 打包：`build.py` 一键完成 taskkill 旧实例 → `PyInstaller` → 校验产物（解决旧 exe 占用导致的 PermissionError）。
- 测试：`tests/`（`unittest`，stdlib 无新依赖），`python -m unittest discover -s tests -v` 运行；覆盖 store 去重/清理/条数上限/导入导出/设置持久化，及 ui 主题/搜索匹配/时间格式化。

### 4.10 毛玻璃（自绘模糊）
- 背景由 `app/frosted.py` 自绘，**不使用** Win32 亚克力/云母：实测本机 Win11 上 `SetWindowCompositionAttribute` 与 `DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE)` 均退化为不透明纯色（Mica ≈ #F3F3F3、Acrylic ≈ #D3D3D3），无法透出背景。
- Qt6 的 `WA_TranslucentBackground` 只对无边框窗口生效；为保留原生标题栏（方案明确不做无边框），改为让中央控件自己画背景，窗口本身保持不透明。
- 流程：
  1. `MainWindow._capture_backdrop()` 用 `QScreen.grabWindow(0, x, y, w, h)` 只截**毛玻璃区域**（窗口客户区，逻辑坐标，实测约 8ms；整屏截取约 39ms）；**毛玻璃开启时**用 `win32.set_capture_exclusion()`（`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`）把自身排除出屏幕截图，因此**窗口可见时也能重截**，不会把自己截进底图；**毛玻璃关闭时不排除**（系统截图/录屏/屏幕共享能正常拍到本窗口——早期无条件排除导致用户系统截图里窗口「消失」，2026-11-16 修复，开关切换时实时设置/撤销，Win11 实测 set→unset→set 均成功）。老系统上该调用失败时，退回「只在窗口不可见时截图」并关闭实时刷新。
  2. `blur_pixmap()` 把截图缩小到 1/14（`BLUR_DIVISOR`），绘制时由 `QPainter` 平滑放大回原尺寸，等价于廉价高斯模糊。
  3. `FrostedRoot.paintEvent` 用 `mapToGlobal` 求窗口当前全局位置，从模糊图里裁出对应区域铺满窗口，再叠加主题色半透明薄层 `frost_tint(palette)`（`FROST_ALPHA = 172`）。
- 重截时机：
  - **窗口可见期间每 200ms 一次**（`_live_timer`，约 5 帧/秒；单次约 8ms，折合约 4% 单核，只在窗口打开时消耗），窗口隐藏即停；
  - **拖动窗口期间**：`moveEvent` 首次移动调 `_begin_drag()`，改用**整屏底图**（拖动开始时的桌面），绘制时按窗口全局位置裁取——窗口怎么移动，裁取都落在截图范围内，不会越界/跳动；停止移动 180ms 后 `_end_drag()` 切回「区域截图 + 实时刷新」。拖到另一块屏时重新截该屏整屏。
  - 窗口显示（`show_window()`）；
  - 窗口被拖到另一块屏幕、或屏幕分辨率/缩放比变化 —— `moveEvent` 里比较 `QApplication.screenAt(窗口中心)` 与上次截图所属屏幕的 `screen` 对象、`geometry()`、`devicePixelRatio()`；
  - 窗口重新获得焦点 —— **`QWidget` 没有 `windowActivateEvent` 虚函数**，必须在 `MainWindow.event()` 里拦 `QEvent.WindowActivate`（早期写成同名方法，从未被调用，导致换背景不刷新）；1.5 秒节流。
  - 系统壁纸变化 —— `app/frosted.py` 的 `WallpaperWatcher`（`QAbstractNativeEventFilter`）监听 `WM_SETTINGCHANGE` + `SPI_SETDESKWALLPAPER`，收到即重截，因此 Windows 自动轮换壁纸也能跟上。
- 兜底：没有底图、或裁取区域超出底图范围（跨屏拖动的瞬间）时，先铺一版**不透明主题底色**（`set_fallback(主题 bg)`）再叠模糊层与薄层，不会出现空白/黑块。
- QSS 只保留**一层**不透明表面（卡片/搜索框等控件用 `rgba`），避免多层半透明叠加后合成接近不透明（早期 bug 的成因）。
- **弹窗（设置 / 确认框）不是毛玻璃窗口**：`QWidget` 的全局 `background: transparent` 会让它们变成全黑，因此单独给 `QDialog` / `QMessageBox` 指定 `background: 主题 bg` 的不透明底；单选框/复选框的自绘指示器与「确定」按钮（`#okBtn`）也按主题着色。
- `resizeEvent` / `moveEvent` 触发重绘，保证移动窗口时裁取的背景区域跟随。
- 开关：`settings.frosted`（默认 `True`）。关闭时 `FrostedRoot.set_enabled(False)` 只铺不透明主题底色，丢掉底图（释放内存），`_live_timer`、壁纸监听、所有截屏入口全部跳过；设置面板切换后经 `apply_theme()` 即时生效。
- 限制：底图按 200ms 周期刷新，不是逐帧同步（快速拖动背后窗口时会有约 0.2 秒延迟）；开销与窗口尺寸成正比，只在窗口可见时产生。
- 深色主题下同时调 `win32.set_dark_titlebar()`（`DWMWA_USE_IMMERSIVE_DARK_MODE`），让原生标题栏跟随。

### 4.11 使用统计
- `app/stats.py` 的 `Stats` 是**独立模块**：只读写 `data/stats.json`，不碰 history.json / settings.json，也不依赖 Qt。
- 文件结构：`{"version": 1, "days": {"YYYY-MM-DD": {"text": n, "image": n}}}`；写入用 `.tmp` + `os.replace` 原子替换，只保留最近 365 天（`KEEP_DAYS`）。
- 记录时机：`MainWindow.add_item()`（watcher 发来的「新增」信号；去重返回 `added=False` 时不经过这里，因此不会重复计数），按条目类型 `stats.record("text" | "image")`。
- 展示：设置面板「使用统计」一节显示 `Stats.summary()`（今日文字/图片、累计条数、统计天数）。
- 容错：`stats.json` 缺失或损坏时按空统计处理，不影响主程序启动。

### 4.12 键盘导航
- `MainWindow.keyPressEvent` 统一处理 `↑`/`↓`/`Enter`/`Delete`/`Esc`/`Ctrl+F`。
- 焦点策略：`MainWindow` 为 `StrongFocus`，`QScrollArea` 与列表容器为 `NoFocus`，避免方向键被滚动区吞掉；`Card` 保持不抢焦点，点击后窗口仍有焦点。
- 选中态：卡片动态属性 `selected=true`，QSS `QFrame#card[selected="true"]` 用强调色描边；切换时 `unpolish`/`polish` 触发重绘。
- 可选项 = 按布局顺序排列的可见卡片；搜索/筛选使选中项隐藏时自动清除选中。
- 搜索框安装事件过滤器：`↓` 焦点跳入列表并选中第一条，`Enter` 直接使用选中项。
- `show_window()` 时若没有选中项，自动选中第一条可见卡片，回车即可使用。

### 4.13 设置面板保存不卡顿
- 关闭设置面板时**只做真正有变化的刷新**：未改动直接返回，不写盘、不重设 QSS、不重建卡片列表。
- 换主题 → `apply_theme()` 重设整窗 QSS（实测 300 条文字卡片约 0.5s，属于真实变化）；仅开关毛玻璃 → 只调 `_apply_frosted_setting()`，不碰 QSS 与卡片。
- 保留天数变化（`set_retention_days` 内含 `cleanup()`，可能删掉过期项）或面板内导入过历史 → `reload()` 重建列表（实测 300 条约 0.6s）。
- 早期实现每次关面板都无条件 `apply_theme() + reload()`，两项合计 1s+，即用户反馈的「设置完卡一下」。

### 4.14 数据安全与暂停记录
- **损坏留档**：`Store._load()` 解析失败（`JSONDecodeError` / 结构不是 `{items: [...]}` / `OSError`）时，把原文件 `os.replace` 成 `data/history.broken-YYYYMMDD-HHMMSS.json`，本次返回空列表，并把说明追加到 `store.startup_warnings`；`main.py` 启动后据此弹一次提示（`--hidden` 启动则走托盘气泡）。`settings.json` 损坏同理（`settings.broken-*`），按默认设置继续。
- **每日自动备份**：`Store._backup_daily()` 在加载历史前执行。仅当 `history.json` 存在且能解析时才复制到 `data/backups/history-YYYY-MM-DD.json`（当天已有则跳过），按文件名排序只保留最近 `BACKUP_KEEP = 7` 份。损坏的文件不备份，避免挤掉正常备份。
- **孤儿图片清理**：`Store._remove_orphan_images()` 仅在历史成功加载时执行；把 `imageFile` 规范化后与实际 `images/*.png` 对比，删除未被引用的文件。历史损坏时整体跳过，保证图片可用于手工恢复。
- **写盘兜底**：`_save()` / `_save_settings()` 捕获 `OSError` 等，清理 `.tmp`，写入 `store.last_error` 并调用可选回调 `store.on_error(msg)`；`main.py` 把它接到状态栏 + 托盘气泡。同一错误 60 秒内只回调一次，避免反复复制的场景刷屏。
- **暂停记录**：`ClipboardWatcher.set_paused(True/False)`，`_on_data_changed` 在忽略自触发标记之后、读取剪贴板之前直接返回。托盘「记录」子菜单有两个可勾选动作（30 分钟 / 直到重启），互斥；30 分钟用单次 `QTimer` 自动恢复，两者都通过 `_sync_pause_ui()` 同步勾选状态与托盘提示。暂停状态只存在内存中，不写设置。

### 4.15 撤销删除 / 搜索分词 / 文本渲染（P2）
- **撤销删除**：`Store.take_items(ids)` 从历史移除并返回条目，但**暂不删除图片文件**；`MainWindow` 把它放进 5 秒的待删除区，状态栏右侧显示「撤销删除 (N)」按钮。到点后 `store.purge_items()` 真正删除图片；点撤销则 `store.restore_items()` 按 id 去重放回，并**只为恢复的条目新建卡片**、按排序键插入，不 `reload()` 整个列表（否则会重新解码所有图片）。新的删除会先把上一批立即落定。这样撤销后图片仍然可用，不需要额外的回收站目录。
- **筛选只切换变化项**：`_apply_filter()` 比较每张卡片的目标可见性与当前 `isHidden()`，只对需要切换的卡片调用 `setVisible`。此前对 300 张卡片无条件 `setVisible(True)` 会触发整页重排（实测约 87ms/次，撤销和搜索都受影响）；优化后撤销约 5ms、搜索按键约 1ms。
- **撤销倒计时**：待删除区额外持有 `deadline`（`time.monotonic() + 5`）和一个 200ms 的 `QTimer`，每次 tick 用 `ceil(deadline - now)` 更新按钮文字「撤销删除 (Ns)」与状态栏「已删除 N 条，S 秒内可撤销」。倒计时用绝对时间计算，不会因定时器抖动漂移；到点后单次定时器执行落定并清除状态栏消息。
- **删除入口统一**：单条删除、批量删除、一键清空都走 take → 延迟 purge；崩溃时未落定的图片会在下次启动被孤儿清理回收。
- **搜索分词**：搜索词按空白拆成多个关键词，`_matches()` 要求**全部命中**（AND），每个关键词仍是子串匹配、不区分大小写。
- **纯文本渲染**：卡片文字 `QLabel` 显式 `setTextFormat(Qt.PlainText)`。QLabel 默认 `AutoText`，复制来 `<b>`、`<a>` 这类内容会被当成富文本渲染，导致显示错乱。
- **保留期扩展**：设置面板在 7/15/30 之外增加「永久保留」（存 `0`）和「自定义」（`QSpinBox`，1–3650 天）；`selected_days()` 返回实际天数或 `0`。
- **剪贴板忽略标志兜底**：`ClipboardWatcher` 的 `_ignore_next` 增加 1 秒单次定时器。若「复制回剪贴板」写入的内容与剪贴板现有内容相同、系统未发 `dataChanged`，标志会在 1 秒后自动清除，不会吞掉用户下一次真实复制。

### 4.16 可配置数据目录（M22）
- **指针文件**：`settings.json` 本身位于数据目录内，不能用来记录数据目录位置。因此指针独立放在 `%APPDATA%\ClipboardHistory\location.json`，内容 `{"dataDir": "D:\\...\\ClipboardHistory"}`，原子写入。
- `app/paths.py`：`default_data_dir()`（打包版 `%APPDATA%\ClipboardHistory\data`，开发版项目 `data/`）、`configured_data_dir()`（读取指针，损坏/缺失返回 `None`）、`data_dir()`（配置优先）、`set_data_dir()`（自定义写指针，设为默认则删除指针）。`Store.DATA_DIR` 在导入时求值，因此切换目录后需重启生效。
- `app/datadir.py`：
  - `usage(path)` 统计总字节/文件数/图片数/备份份数，`describe_usage()` 生成设置面板的一行说明。
  - `migrate(src, dst, overwrite=False)` 用 `shutil.copytree(dirs_exist_ok=True)` 复制全部内容，再按相对路径逐个比对文件大小；校验失败抛 `OSError`。拒绝相同目录、互相包含的目录；目标已有 `history.json` 且未确认覆盖时抛 `TargetNotEmptyError`。**不删除源目录**，避免指针写入失败造成数据丢失。
- **设置面板**：「存储」一节显示目录路径与占用，`选择文件夹…` 时先探针写入验证可写；确认后由 `MainWindow._change_data_dir()` 迁移 → 写指针 → 提示 → `QApplication.quit()`。迁移放在设置保存流程最后，确保其它设置（含刚写入的 settings.json）一并复制到新目录。
- **启动兜底**：`Store.__init__` 对 `os.makedirs(data_dir)` 捕获 `OSError`（如外接盘未插入），临时改用默认目录并写入 `startup_warnings`，由 `main.py` 启动后提示。
- 不新增第三方依赖。

### 4.17 数字分身集成（M23）
- **页面**：`twin/index.html` 单文件 HTML（样式/脚本/头像 base64 全内嵌，离线可用）。版式为「极简纸境」报纸大版式（2026-11-12 替换，原深蓝 Hero 版）：报头 + 左栏档案侧记 + 右栏聊天室，朱砂红点缀。字体走 Google Fonts（Cinzel / Noto Serif SC / Inconsolata / Inter），`media="print"` 非阻塞加载、失败自动回退系统字体（国内网络不卡首屏）。聊天为本地关键词知识库，按命中数打分取最优，ASCII 关键词按单词边界匹配避免 `hi` 命中 `which`。
- **路径**：`app/paths.py` 的 `twin_page_path(dst_dir=None)` —— 返回 `data_dir()/twin.html`，
  **每次调用都把 `resource_path("twin/index.html")` 覆盖复制过去**。早期实现是「缺失才复制、存在不覆盖」，
  2026-11-12 实际踩坑：用户数据目录在 `D:\ClipboardHistory Data`，里面残留 11-11 的旧版副本，
  换新版页面后托盘打开的仍是旧页。现改为始终同步，副本只提供稳定路径（也避免打包版 `_MEIPASS`
  临时目录被清理后浏览器刷新 404）；定制页面 = 改源文件后重新打包。复制失败抛 `OSError` 由调用方提示。
- **入口**：`main.py` 托盘菜单在「记录」子菜单之后、分隔线之前加「数字分身」，触发时 `QDesktopServices.openUrl(QUrl.fromLocalFile(twin_page_path()))` 用系统默认浏览器打开；打开失败（文件缺失/复制失败）弹 `QMessageBox` 提示，不崩溃。
- **打包**：`ClipboardHistory.spec` 的 `_datas` 加 `('twin/index.html', 'twin')`，与 `assets/icon.png` 同套路；`resource_path` 在打包版解析到 `_MEIPASS/twin/index.html`。
- 不新增第三方依赖（`QDesktopServices` 为 Qt 内置）。

## 5. 目录结构
见上「架构」小节 + `docs/`、`devlog/`、`CLAUDE.md`、`build.py`、`tests/`。
