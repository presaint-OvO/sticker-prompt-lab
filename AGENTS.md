# 表情包 Prompt 调试交接

本仓库为生图管线提供经过人工确认的英文 Prompt。当前采用**手工调词、管线出图、用户看图定版**的方式。用户决定修改方向，Agent 负责精确改词、按要求出图对照、保存用户选中的版本。

## 接到下一条反馈时

1. 先看 `git status --short --branch`，确认所在分支和已有改动。读下表中的定版文件，定位用户点名的表情和版本。用户指定了某个本地候选时，从那个候选的原文开始。
2. **只改用户点名的部分。** 例如只补符号白底和灰影，就保留原来的大小、数量、位置、表情和人物描述。用户只要提示词时直接给出完整英文原文和修改点。需要出图时，每个目标按指定数量输出一组，交给用户判断。由用户决定下一轮方向，不自行扩展试验。
3. “先保留”“试一下”的版本留在本地。用户确认“定稿上传”“替换原版”后，将选中版本原样写回定版文件，见文末。用户已明确版本和操作时直接执行。

## 管线从本仓库取什么

| 阶段 | 定版文件 | 输入和用法 |
| --- | --- | --- |
| 照片 → 中性锚点 | [templates/anchor-final.json](templates/anchor-final.json) | 读取模型、修订号、推理设置、两段描述请求及 `neutral_prompt`。当前版本为 W6E。 |
| 中性锚点 → 表情 | [templates/expressions-final.json](templates/expressions-final.json) | 取 `expressions[英文键].prompt` 的完整字符串。用 `label` 展示中文名，用 `version` 追溯版本，`status` 为 `final`。 |

**生成 W6E** 时，对同一张裁切照片分别执行 `skin_prefix.request` 和 `appearance.request`。按 `prefix_pattern` 和 `flags` 匹配第一段开头，取完整匹配 `group(0)`，加上英文句点、空格和第二段原文，替换 `neutral_prompt` 中唯一的 `{person}`。未匹配按 `missing_prefix` 跳过并报告。图 1 提供人物外观，图 2 提供画风。锚点定版中的 `neutral_prompt_sha256` 对应填入人物描述前的 UTF-8 模板。

**生成表情** 时，先确认表情文件的 `anchor` 与锚点版本一致。同一人物的所有表情都从同一张已选中性图独立生成。每个表情版本对所有人物只用一份完整提示词，无占位符，不拼接人名、编号、旧模板或个案补丁。只调表情时复用已有锚点。

**发布边界**　提交本仓库只更新可供管线取用的版本。当前配套的 [portrait-sticker-qa](https://github.com/presaint-OvO/portrait-sticker-qa) 批处理从自身的 `pipeline/renderer/assets/neutral_prompt.txt` 和 `emotions.json` 读取配置。本地试图通过 `draw_stage` 直接传词。Git 推送不会自动部署到该管线。若另有接入任务，按管线原有英文键和顺序取 `expressions[kind].prompt`，核对 W6E 两段描述逻辑、资源校验值和实际运行记录。不要把带 `phase`、`anchor` 的整份 JSON 直接覆盖到 `emotions.json`。

## 当前进度和回看入口

截至 [3ae14d0](https://github.com/presaint-OvO/sticker-prompt-lab/commit/3ae14d0ee6cc737d7fa689c12709f09daa6d7f9a)，W6E 和 **15/15 个表情**均已确认，下一步等用户指定要调的细节。下表是交接时的快照，继续工作时以两个定版文件为准。同名版本在不同表情中独立，例如 `loving/C` 和 `confused/C`。

| 本机轮次 | 表情、英文键与版本 |
| --- | --- |
| `07-feedback` | 喜爱 `loving` C、困惑 `confused` A |
| `08-feedback` | 害羞 `shy` F、飞吻 `kissing` M、烦躁 `upset` P、惊讶 `surprised` E、害怕 `frightened` J |
| `09-feedback` | 思考 `thinking` I |
| `11-feedback` | 哭泣 `crying` T4i、兴奋 `excited` O49 |
| `12-feedback` | 感动 `emotionally_touched` L20 |
| `13-feedback` | 生气 `angry` N5z |
| `14-feedback` | 疲惫 `tired` C3、得意 `proud` C36o |
| `15-feedback` | 开心 `happy` H16r |

最近确认的细节可用于判断回归。生气保留咬牙嘴形，去掉嘴角两侧的皱纹。疲惫的白边沿 Z 字走，得意的淡黄四角菱形保留金色细边和贴纸白底。开心 H16r 从 H16 原文只把 `a faint shadow` 改成 `a soft gray shadow just outside the white edge`，保留原有闪光描述。旧试稿 H16o 的菱形偏大，数量也过于固定。

仓库内的 [历史候选](templates/expression-trials/)、[旧工作台](README.md#旧版工作台)、数据库和 `export.py` 快照用于追溯。日常手调无需启动 `start.ps1`、机审、自动改词或后台队列。旧判据与用户最新反馈冲突时，以用户指定的方向为准。

## 本地怎样复测

以下路径相对仓库根目录。Git 忽略 `.lab/`。新克隆可以直接读写定版 Prompt，**不会自带照片、锚点、试图脚本、模型或生成记录**。需要复现旧图时，使用已获授权的本地资料和配套运行环境。缺少旧候选时先查 Git 历史和可用记录，仍无法找到原文就说明缺口，避免凭版本号猜词。

- 本机轮次在 `.lab/expression-trials/<轮次>/`。先读 `<英文键>/record.json` 的 `prompts` 和 `runs`，再看对应的 `<版本>.txt`、`<人物编号>-<版本>.png`。近期轮次还保留 `sample.json`、`anchors/` 和 `runs/<key>/evidence/<英文键>/generation.json`。旧脚本写死了当轮基线和路径，只参考逻辑，另建目录保存新一轮。
- W6E 原图在 `.lab/anchor-trials/08-comparison/images/N09-W6E.png` 至 `N24-W6E.png`，以及 `.lab/anchor-trials/09-W6E/N25-anchor.png` 至 `N34-anchor.png`。分别核对各自 `record.json` 中的 `trials.W6E[编号].result_sha256` 和 `samples[编号].result_sha256`。
- 同人对照固定锚点、工作流、种子和画幅。最近两轮的十人组是 `N09 N10 N11 N14 N19 N21 N22 N24 N25 N29`。若用户要求随机抽样，重新抽取不同人物并记录编号，多组共用这批人。历史表情工作流使用种子 `822444379945758`，输出 `768 × 768`。
- 交付时标明版本和改动，给出完整提示词和所需原图。对照图按同人排列，必要时补充符号或五官局部图。检查目标细节及人物、发型、眼镜、胡须、服装、裁切是否变化，如实列出偏差。保留原始出图，避免修图或挑不同版本混成一组。

### 已配置机器上的单版试图示例

在 Windows 上使用 PowerShell 7，从本仓库根目录执行。[render.py](render.py) 默认从同级 `../portrait-sticker-qa` 加载管线，可用 `LAB_SOURCE` 指定路径。设置过 `LAB_DATA` 时，用该目录替代下文的 `.lab/`。先准备新目录 `.lab/expression-trials/<新轮次>/<英文键>/`，将待测完整提示词存为 UTF-8 无 BOM、无末尾换行的 `<新版本>.txt`，把选定的 W6E 原图放在该轮 `anchors/` 下。没有旧轮次脚本也可按以下示例调用。

~~~powershell
$qa = if ($env:LAB_SOURCE) { $env:LAB_SOURCE } else { '../portrait-sticker-qa' }
$runtime = (Get-Content (Join-Path $qa '.work/host.json') -Raw -Encoding utf8 | ConvertFrom-Json).runtime
$python = Join-Path $runtime '.venv/Scripts/python.exe'
~~~

下面的示例只在需要出图时执行。按任务替换 `trial, kind, version`，`anchors/` 里只放本次要生成的图片。先确认本机 8188 上的实例与该运行环境匹配。中断后可用相同输入和提示词重跑，已完成的图片会按哈希复用。改词时另开新轮次。

~~~powershell
@'
from pathlib import Path
import uuid
import render as lab
from generate_batch import ASSETS, comfy, draw_stage
from renderer.storage import fingerprint, sha, write

trial, kind, version = "NEW_ROUND", "happy", "NEW_VERSION"
root = lab.DATA / "expression-trials" / trial
out = root / kind
prompt = (out / (version + ".txt")).read_bytes().decode("utf-8")
refs = sorted((root / "anchors").glob("*.png"))
assert refs and prompt and prompt == prompt.strip() and not prompt.startswith("\ufeff")
assert kind in lab.read(Path("templates/expressions-final.json"))["expressions"]
host = Path(lab.read(lab.QA / ".work/host.json")["runtime"]).resolve() / ".runtime/ComfyUI"
stats = comfy.api("/system_stats", timeout=4)
assert Path(stats["system"]["argv"][0]).resolve() == host / "main.py"
assert stats["devices"][0]["type"] == "cuda"
wf = ASSETS / "workflows/expression.json"
settings = lab.read(ASSETS / "presentation.json")
seed = lab.read(wf)["11"]["inputs"]["noise_seed"]
record = dict(kind=kind, anchor="W6E", seed=seed, workflow=sha(wf),
              prompts={version: prompt}, runs={})
sample = dict(sample=[p.stem for p in refs], workflow_seed=seed,
              anchors={p.stem: sha(p) for p in refs})
if (root / "sample.json").exists():
    assert lab.read(root / "sample.json") == sample
write(root / "sample.json", sample)
if (out / "record.json").exists():
    previous = lab.read(out / "record.json")
    assert dict(previous, runs={}) == record
    record = previous
for ref in refs:
    ident = ref.stem + "-" + version
    key = fingerprint([kind, sha(ref), prompt, sha(wf), sha(ASSETS / "workflows/cutout.json"), settings])
    folder = root / "runs" / key
    folder.mkdir(parents=True, exist_ok=True)
    tile = draw_stage(host, folder, "psqa/lab-" + uuid.uuid4().hex, kind, ref, prompt, settings, key)
    gen = lab.read(folder / "evidence" / kind / "generation.json")
    assert gen["status"] == "success" and gen["graph"]["5"]["inputs"]["text"] == prompt
    assert tile["reference_sha256"] == sha(ref)
    target = out / (ident + ".png")
    target.write_bytes((folder / (kind + ".png")).read_bytes())
    assert sha(target) == tile["output_sha256"]
    record["runs"][ident] = dict(key=key, anchor=sha(ref), output=sha(target),
                                 prompt=sha(out / (version + ".txt")))
    write(out / "record.json", record)
'@ | & $python -
~~~

## 定版与交付

1. 对照用户选中的版本、原始 TXT、试图记录和实际送入模型的 `graph["5"]["inputs"]["text"]`。若用户直接确认文本，就以确认的原文为准。定版时不再润色。
2. 表情只更新 [expressions-final.json](templates/expressions-final.json) 中目标键的 `version` 和 `prompt`，保留 `label` 和 `status: final`，同步 [README 版本清单](README.md#当前定版与人工选图)。若修改 W6E，另核对模板摘要、描述请求和全部表情的锚点兼容性。
3. 解析 JSON，核对 15 个键、未指定表情原文和锚点版本。运行 `git diff --check`，在已配置环境运行 `& $python -m unittest discover -s tests`。单元测试检查程序，出图效果由用户确认。
4. 用户要求上传时，检查差异并只提交本次确认的文件。当前目标为 `origin/main`。推送后用 `git ls-remote origin refs/heads/main` 核对提交号，回报版本及提交链接。照片、样图、运行记录、数据库、机器路径和凭据保留在本地。
