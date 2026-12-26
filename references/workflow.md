# 运行方法

脚本目录以 Skill 的根目录为基准。建议使用 Windows x64、Python 3.12 和已安装的 Bambu Studio。先检查 ~/.codex/bambu-stack-print-runtime/Scripts/python.exe，存在时直接作为下列 python 命令的解释器。其他环境在项目虚拟环境执行 python -m pip install -r requirements.txt。找不到 Studio 时指定 --studio 或设置 BAMBU_STUDIO 为本机可信可执行文件。脚本读取其相邻 resources/profiles/BBL 的系统配置，不需要联网、登录或读取打印机访问码。

从 machine、process、filament 对应的 JSON 文件名获取预设名（去掉 .json）。优先用完整匹配的本机预设。样例仅适用于 0.4 mm 标准流量喷嘴和 PLA，用户指定其他组合时核对支撑相容性、挤出机映射、温度、喷嘴变体及层高。高流量、换头系统或非对称直径需要专门适配和复核。内置板名 Supertack Plate 为增稳低温板，Textured PEI Plate 为纹理板，Hot Plate 为光面高温板，Cool Plate 为低温板，Engineering Plate 为工程板。新板材按本机预设扩充。

## 作业

写 UTF-8 的 job.json，输入路径相对于该文件。示例用两个 0.4 mm 喷头，1 供主料，2 供支撑料。

```json
{
  "machine": "Bambu Lab X2D 0.4 nozzle",
  "plate": "Supertack Plate",
  "material": "Bambu PLA Basic @BBL X2D 0.4 nozzle",
  "support": "Bambu Support For PLA @BBL X2D 0.4 nozzle",
  "heads": [1,2],
  "inputs": [{"path":"ring.step","copies":7}],
  "mode": "auto",
  "max_depth": 3
}
```

单喷头例子使用 Bambu Lab P2S 0.4 nozzle、Bambu PLA Basic @BBL P2S 和实际打印板，去掉 support 和 heads。可逐项设置 rotate 为绕 X、Y、Z 的角度数组，如 [0,0,0] 保持输入朝向。默认沿最薄轴平放，接触面大的一面朝下。STL 按 mm 解释，其他单位须核实。多体文件的 copies 适用于每个实体。3MF 仅建议输入普通毫米模型，复合装配、负体、修改器、已有支撑及多色模型需先核实源几何和数量，避免误把辅助体当成零件。

```shell
python scripts/stack.py job.json --out check-01 --plan
python scripts/stack.py job.json --out production-01
```

每次指定未存在的目录。先看分组和断点坐标，检查方向、图上是否遮挡，以及保护面的边缘。plan.json 的组内次序从底到顶，xy 为热床坐标，tabs_local_mm 是旋转和平移前的局部中心和角度。需要保护的面由操作者标识，无法保证断点合适时调整位置或换方案。verify/audit.3mf 是本地验算副本。交付重开的 plate.3mf，不把临时预设、切片指令或诊断目录打包。

## 参数起点

- 单喷头 tabs 使用一层空隙和 4 个连接点，默认 tabs 数组 [0.82,1.74,4] 依次表示径向宽、切向长（毫米）和数量。常见 PLA 试验范围 0.6–1.0 × 1.2–2.0 mm，3–6 个。布尔合并后检查上下外缘，避免断点过强。对非平面或大跨度应先做两件试印。悬空警告必须检查，空层、跨整层粘连、断点漏切不可接受。
- 双喷头 interface 默认留两层支撑料空间，0.2 mm 层高对应 0.4 mm 隔离。启用紧贴式普通支撑，界面使用指定辅料，上下 Z 间隙与界面线距为零，仅适用于可剥离材料组合。不要用相同 PLA 做零间隙界面。保持擦料塔并检查实际路径。多组同步同高可减少换头。
- flat 为自动选择的平铺结果。启发式默认同厚叠放，厚度要与层高匹配。平铺和断点默认关闭自动支撑，另有悬空结构须另行设计。对异形件在网格预览及实际切片中复核。取件冷却后逐组分离，清除残余材料再测孔。
