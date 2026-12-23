# hoyo-usm

[English](README.en.md) | 简体中文

对 **原神（gi）/ 星穹铁道（hsr）/ 绝区零（zzz）** 的过场动画（CRI USM 容器）进行
**无损解密并导出**的本地工具，提供图形界面（GUI）与命令行（CLI）两种使用方式。
只读取本机已有的游戏文件，完全离线运行。

## 密钥覆盖

对历史 USM 视频的密钥覆盖（统计口径：各游戏 history 中**出现过的全部** USM 文件名，
含已被新版本从游戏目录删除的文件，与密钥库逐一比对）：

| 游戏 | 最新版本 | 视频总数 | 已有密钥 | 密钥覆盖 |
| --- | --- | ---: | ---: | ---: |
| 原神 | 7.3.0 | 392 | 390 | 99.5% |
| 崩坏：星穹铁道 | 4.8.0 | 1327 | 1319 | 99.4% |
| 绝区零 | 3.4.0 | 2726 | 2726 | 100% |
| **合计** | — | **4445** | **4435** | **99.8%** |

## 便携版（推荐）

`release/hoyo-usm-gui-portable-<版本>.zip` 是免安装的绿色版（由 `python packaging/build_release.py` 打包，内含 ffmpeg 与密钥快照）：

1. 解压到任意目录，双击 `hoyo-usm-gui.exe` 即可使用
2. 配置与导出产物都写在程序目录的 `config/` 下；删掉整个文件夹即完全卸载
3. 需要 WebView2 运行时（Windows 11 自带，Windows 10 一般也已安装）
4. 可选参数：`--browser` 浏览器模式、`--port=8788` 指定端口、`--no-open` 仅启动服务不开窗口

## 它做什么

- 解析 USM 容器，支持两代加密（旧版反馈 XOR 掩码 / 新版 AES-128-CTR）
- 视频流**原样复制**（codec copy），不重新编码、不损画质
- 音频（HCA / ADX）解码为 PCM 后封装为 **FLAC / WAV / AAC**，也可按原始码流旁路
- 多语言音轨：四轨全出（带 language 标签）或单轨输出
- 容器 **MP4 / MKV / WebM**，可按编码自动选择或手动指定
- 导出后可选 ffmpeg 全量解码校验
- 批量导出：按版本新增/更新筛选、按文件名通配、多进程并行，输出导出报告
- 外部文件（不在游戏目录里的 .usm）按内容 md5 反查原始路径与密钥

## 安装

依赖 Python 3.11+；导出需要 numpy / pycryptodome / cricodecs / ffmpeg。

```bash
pip install -e .
pip install -e ".[gui]"        # GUI 可选组：fastapi / uvicorn / pywebview
```

非 editable 安装（`pip install .`）时密钥快照会装到 `<prefix>/share/hoyo-usm/keys`，
程序会自动找到；也可以用 `--keys-dir` 或环境变量 `HOYO_USM_KEYS_DIR` 显式指定。

## 使用

### CLI

```bash
hoyo-usm check                        # 环境、密钥库、游戏目录自检
hoyo-usm status --game zzz            # 本地文件 × 密钥覆盖率
hoyo-usm list --game gi --mode new    # 版本变更清单
hoyo-usm list --game hsr --mode everything   # 磁盘全部 + 仅存在于历史（已删除）的文件
hoyo-usm probe <file.usm>             # 只读解析：容器结构 / 加密形态 / 导出管线
hoyo-usm export --game zzz --audio none          # 按模式批量导出
hoyo-usm export --game gi "C:\path\xxx.usm" --audio all   # 直接指定文件（可省 --game）

# GUI（本地 Web 服务 + 原生窗口；--browser 回退浏览器模式）
hoyo-usm gui
```

`--game` 取值：`gi`（原神）/ `hsr`（星穹铁道）/ `zzz`（绝区零）。

`--mode` 取值：`new` / `modified` / `changed`（前两者）/ `all` / `everything`
（导出侧等同 `all` —— 仅存在于历史、磁盘上已没有的文件无从导出，只在 `list` 里展示）。

导出默认**覆盖**同名旧产物；加 `--skip-existing` 则跳过已存在的目标。
每次批量导出的报告写到 `<输出目录>/_export_log_<游戏>_<时间戳>.json`，不会互相覆盖。

### GUI

`hoyo-usm gui` 启动本地服务（仅绑定 127.0.0.1）并打开应用窗口：

- **首启向导**：自动检测游戏目录（注册表 + 盘符扫描），路径即时校验
- **总览**：各游戏本地文件数、体积、可解密比例（按加密类型分段）、最新版本新增数
- **游戏文件**：虚拟滚动大表，即时搜索、版本 / 加密类型筛选、列排序、
  Shift 连选与键盘浏览，右侧详情面板显示视频 / 音轨 / 密钥 / 导出方式
- **导出任务**：实时进度与剩余时间、任务排队、历史持久化（重启可查）、逐文件结果与播放定位
- **外部文件**：窗口内直接拖入文件或文件夹，自动识别游戏与密钥，多游戏自动分任务
- **设置**：游戏目录 / ffmpeg / 输出目录（原生浏览对话框 + 校验）、密钥库更新与回滚、
  深 / 浅 / 跟随系统主题


## 密钥

密钥快照随仓库打包在 `keys/`（来源与统计见 `keys/PROVENANCE.md`），运行时零外部依赖。
游戏更新后可在 GUI 设置中拉取最新快照（自动备份，可回滚）；更新源默认就是本仓库
`keys/` 的 raw 目录，也可改成别的镜像。

## 开发

```bash
pip install -e . fastapi pytest ruff
ruff check .            # 静态检查
pytest -q               # 单元测试（合成数据，不需要真实游戏文件）

cd web && npm ci && npm run build   # 重建前端 → hoyo_usm/gui/dist（构建产物，不入库）
```

CI 会跑 `ruff check`、`pytest`，以及前端的 `vue-tsc` 类型检查与构建。
打包便携版前需先执行上面的 `npm run build`（`packaging/build_release.py` 会检查产物是否存在）。

## 免责声明

仅供个人学习与观看，请勿传播导出内容；本项目与 miHoYo / HoYoverse 无任何关联。

## 许可

MIT
