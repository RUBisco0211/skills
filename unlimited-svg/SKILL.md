---
name: unlimited-svg
description: 用本机已部署的 Unlimited-SVG MLX（Q8，Apple Silicon）把位图转成可编辑 SVG 矢量图——截图、logo、插图、流程图、折线图、扫描图都可以，支持批量。当用户要求"把这张图转成 SVG""矢量化""提取可编辑路径""批量转矢量图""image to svg"时使用。
version: 1.0.0
author: RUBisco0211
license: MIT
dependencies: [unlimited-svg-mlx, mlx]
platforms: [macos]
---

# Unlimited-SVG（本地图片转可编辑 SVG）

Baidu Unlimited-SVG 的 MLX 移植版，在本机 Metal GPU 上跑，离线、不上传图片。输出的是带语义分组的 SVG（`<g id="sky">`、`<g id="mountains">` 这类），不是自动描边的百万节点路径，适合再手改。

## 环境与工具

先校验一次，缺任何一项就按"常见问题"处理：

```bash
unlimited-svg-mlx --help >/dev/null && ls ~/SelfHosted/unlimited-svg-mlx/models/q8/config.json
```

| 工具 | 路径 | 用途 |
|------|------|------|
| unlimited-svg-mlx | `~/.local/bin/unlimited-svg-mlx` | 官方 CLI（pipx venv：`~/.local/pipx/venvs/unlimited-svg-mlx`，Python 3.12） |
| Q8 权重 | `~/SelfHosted/unlimited-svg-mlx/models/q8`（3.4GB） | 本地 checkpoint，必须靠 `--model-dir` 加载 |
| svgify.py | 本 skill 的 `scripts/svgify.py` | 批量包装：自动带本地模型、改名、校验、可选预览 |
| qlmanage | `/usr/bin/qlmanage` | 把 SVG 渲染成 PNG 供视觉自检（系统自带） |

本机部署细节（安装来源、重装命令）记在 `~/SelfHosted/unlimited-svg-mlx/README.md`；换机器需要先自建 pipx 安装 + 权重目录。

### 关键 1：永远带 `--precision q8 --model-dir ~/SelfHosted/unlimited-svg-mlx/models/q8`

不加 `--model-dir` 会去 HuggingFace/ModelScope 重新下载 3.4GB 权重；BF16（6.67GB）本机未下载，别用。`scripts/svgify.py` 已把这两个参数做成默认值，优先用它。

### 关键 2：路径按用户需求走，绝不写死

- **输入**：用户点名的文件、目录或 glob。用户只给了图没给位置，先问清楚（或从上下文推断：笔记附件目录、论文 `figures/`、项目 `assets/`）。
- **输出**：用户指定哪个目录就放哪个目录；没指定时放在**输入图同目录**的同名 `.svg`（svgify 的默认行为）。
- **禁止**把结果倒进 `~/SelfHosted/unlimited-svg-mlx/in|out/`——那两个目录只用于部署自检。
- 在用户的 vault / 项目里生成时，沿用该目录既有命名习惯，不要顺手新建无关子目录。

## 单张或少量的几张

```bash
python3 <SKILL_DIR>/scripts/svgify.py input.png                      # -> input.svg，落在原图旁边
python3 <SKILL_DIR>/scripts/svgify.py input.png -o ~/notes/attachments
python3 <SKILL_DIR>/scripts/svgify.py shot.png -o out/ --preview     # 额外产出 shot-preview.png
```

`<SKILL_DIR>` 指本 `SKILL.md` 所在目录，不要假设固定的家目录或 skill 搜索路径。

需要走官方 CLI 原生命令时（比如要 `generate` 的语义）：

```bash
unlimited-svg-mlx generate input.png -o output.svg \
  --precision q8 --model-dir ~/SelfHosted/unlimited-svg-mlx/models/q8
```

## 批量

```bash
# 整个目录（递归，只挑位图；自动跳过 *-preview.png 和自己产生的输出目录）
python3 <SKILL_DIR>/scripts/svgify.py ~/Desktop/scans -o ~/Desktop/scans/svg --batch-size 4

# glob + 指定输出目录
python3 <SKILL_DIR>/scripts/svgify.py "figures/*.png" -o figures/svg --batch-size 4
```

批量特性：

- 每批 `--batch-size` 张共享一次权重读取，比逐张快；单批内某张 token 超限会单独产出 `.partial.svg` 并计数为失败。
- 输出名统一成 `<stem>.svg`（官方 CLI 批量模式写的是 UUID 文件名，wrapper 会改回来）。
- 已存在同名文件时自动避让成 `<stem>-2.svg`，加 `--force` 才覆盖。
- 屏幕上一图一行：`输入 -> 输出  shape 数  体积`，末尾打印 `n/m succeeded`；退出码非 0 表示有失败项。

耗时参考（M2 16GB）：单张约 13s（含模型加载），4 张一批约 50s。

## 质量自检

1. **shape 数**：wrapper 会数 `path/circle/rect/...` 元素。`0 shapes` 或带 `[partial]` 标记说明生成被截断或失败，先加 `--max-tokens 40000` 重试，或提示用户图太复杂。
2. **视觉对齐**：加 `--preview` 后用 read 工具看图，比原图核对主要色块/文字块是否缺失、是否明显跑偏。
3. **viewBox 与留白**：模型按 2048×2048 全局视图输出坐标，图纸不是正方形时会带一圈灰底 padding。需要紧贴内容时，在 SVG 上改 `width/height/viewBox` 或告诉用户这是预期行为。
4. **文字**：模型输出的是形状而非 `<text>`，图中的文字会变成路径轮廓；要可编辑文字就别指望它，提前说明。

## 参数速查（svgify.py）

| 参数 | 默认 | 说明 |
|------|------|------|
| `-o/--output-dir` | 输入图同目录 | 输出目录 |
| `--model-dir` | `~/SelfHosted/unlimited-svg-mlx/models/q8` | 本地 checkpoint |
| `--precision` | `q8` | `bf16` 未下载 |
| `--batch-size` | `4` | 16GB 内存别超过 4 |
| `--max-tokens` | `30000` | 复杂图被截断时加大 |
| `--temperature` / `--seed` | `0` / 无 | 默认贪心，最稳 |
| `--full-head` | 关 | 用标准词表投影，更慢但更接近参考实现 |
| `--force` | 关 | 覆盖同名输出 |
| `--preview` | 关 | 生成 `<stem>-preview.png` |

## 常见问题

- **报 "Checkpoint not found"**：权重不在了。按需重下：`unlimited-svg-mlx fetch --precision q8 --source modelscope`（3.4GB，ModelScope 直连，该工具会主动剥离代理变量）。
- **报 "unlimited-svg-mlx not found"**：pipx 环境丢了。重装：`UV_INDEX_URL=https://pypi.org/simple pipx install --python python3.12 unlimited-svg-mlx`（必须用 PyPI 官方源，国内镜像未同步该包）。
- **内存吃紧 / 系统卡顿**：只用 Q8、`--batch-size` 降到 1~2，别并行跑多个实例。
- **Q8 与 BF16 差异**：Q8 会改变部分路径走向，形状数量与配色基本一致；要严格复现官方效果才需要 BF16。
- **归档**：每次生成另存一份在 `~/.local/share/unlimited-svg-mlx/generations/`，可以清理，不影响正式输出。
- **中断**：Ctrl-C 会保存 `.partial.svg`（可预览）与 `.partial.txt`（原始前缀），重跑更稳。
