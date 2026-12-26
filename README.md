# Bambu Stack Print · 拓竹智能堆叠打印

把多个 STEP、STP、STL 或毫米 3MF 零件交给 Codex，先确认拓竹机型与打印板，再规划一盘排版，调用本机 Bambu Studio 复切。输出可编辑的 3MF、排版图和检查记录。不会把打印任务发给设备。

> 一盘放不下时，先看零件能否换方向或嵌套。只有形状合适时才叠放。单个零件本身超出打印空间，需要另行处理。

![七件三孔环排版示例](examples/layout.png)

图中编号按从下到上的顺序排列。橙色方块是擦料塔。示例由脚本生成，不需要下载外部模型。

## 在 Codex 中使用

把本仓库安装到 Codex 的 skills 目录。Windows PowerShell 示例使用 Python 3.12 和已安装的 Bambu Studio。

```powershell
$root = Join-Path $HOME '.codex'
$skill = Join-Path $root 'skills/bambu-stack-print'
$runtime = Join-Path $root 'bambu-stack-print-runtime'
git clone https://github.com/Chan157502/bambu-stack-print.git $skill
py -3.12 -m venv $runtime
$python = Join-Path $runtime 'Scripts/python.exe'
& $python -m pip install -r "$skill/requirements.txt"
```

在新会话中附上模型并输入

> 用 $bambu-stack-print 把这些 STEP 尽量排进一盘，切好片让我看。

Skill 会先问机型和板型。双喷头还会核对各喷嘴的直径和材料。也可以一次写全，例如“X2D，增稳低温板，双 0.4，左 PLA Basic，右 Support for PLA”。

## 先试一个独立示例

在上述 PowerShell 会话的空工作目录执行。若 Studio 安装在其他位置，传入 --studio 或设置 BAMBU_STUDIO 环境变量。

```powershell
& $python "$skill/scripts/demo.py" demo
& $python "$skill/scripts/stack.py" demo/X2D.json --out check --plan
& $python "$skill/scripts/stack.py" demo/X2D.json --out result
```

换成 demo/P2S.json 可测试单喷头。输出目录必须是新目录。直接用 Bambu Studio 打开 result/plate.3mf，保留项目预设与排版，切片确认分隔层。layout.png 和 plan.json 对应各组零件，audit.json 记录后台复切结果。输入 3MF 时仅读取几何，不复用嵌入式打印指令。

| 七个示例环 | P2S 单喷头 | X2D 双喷头 |
|---|---|---|
| 分离方式 | 每组外缘 4 个可断连接点 | 两层 Support for PLA |
| 层高 | 0.20 mm | 0.20 mm |
| 分隔层 | 第 16 层 | 第 16、17 层 |
| 总层数 | 31 | 32 |

以上是 Windows 上 Bambu Studio 2.9.2.62 的离线切片测试。单喷头方案会触发悬空提示，需要检查实际断点、跨度和下垂。两种方案都建议先试印一组，评估粘连、精度及可分离性。

## 边界

- 适合接触面较宽、厚度一致的扁平零件。规划器尝试平铺、旋转、嵌套和有限深度的同厚堆叠，不保证任意模型都能一盘打印。
- 当前按标准流量预设处理。其他机型、软件版本、耗材、非标准喷嘴及复杂装配须复核。断点位置不会自动识别所有装配禁区。
- 生成和复切使用本地 Studio。遇到空层、喷嘴分配错误或碰撞时先修正再使用。预览检查与实物测试分开记录。
- [作业参数](references/workflow.md) · [桌面验收](references/desktop.md) · [Skill 入口](SKILL.md)

独立社区项目，与 Bambu Lab 无隶属关系。MIT 许可证只适用于本仓库的原创内容。软件、材料预设和第三方依赖分别遵循原许可。
