# 飞镖气动数据集与 RL 仿真架构技术对接文档

> 版本：2026-12-08 快照  
> 用途：给其他 AI 模型或工程协作者提供可讨论的项目事实基础  
> 数据来源：当前目录下 `windtunn-main` 的 README、docs、OpenFOAM 工作区、气动表与验收报告  
> 架构口径：MuJoCo 物理与渲染；四片舵独立控制；主表 + 舵效表查表  
> 约束：本文只读整理，没有修改 `windtunn-main` 中任何文件，也没有创建备份

## 0. 给 AI 的摘要

1. 这是一个“CFD 产气动表，仿真器查表飞行，控制器输出舵角”的项目，不是风洞实测数据集。
2. 当前主表 `guidance_sim/aero/aero_table.csv` 有 **935 行**，对应 **V=10..20 m/s、α=−30..30°、β=−5..5°、δ=0**。
3. 当前舵效表 `delta_table_v5.csv` 有 **10 行**，锚点是 **V=20、α=0、β=0、四舵 ±10°**。
4. 主表和舵效表是分开的：先查 δ=0 基座，再加舵效增量。
5. 主表对应 **X 布局四板翼、四片尾舵镖体**，外形约 114.6 × 239.3 mm。仓库里的三角翼制导镖是另一条线，没有对应气动表。
6. 目标仿真环境是 **MuJoCo**，仿真步长 2 ms，物理与渲染统一由 MuJoCo 承担。
7. 控制动作是 **四片舵独立角 `δ1..δ4`**，行程 ±20°，速率限制 300°/s，一阶滞后 10 ms。
8. 气动来源是 **主表 + 舵效表**：基座用 `lookup_aero`，四舵增量用 `delta_forces_B`，两者相加。
9. 动导数 `Cmq/Cnr` 已标记为 `VOID_SOURCE_20261205`；接 RL 前应显式关闭或重新提取。
10. 质量 160 g 已确认；电控给出重心在距头端 13.3% 全长处，按当前几何换算 `com_B≈[+0.0990, 0, 0] m`；惯量仍是占位值。

最重要的结论：**气动数据已经可用，目标仿真架构已经明确为 MuJoCo + 四片舵 + 真表。下一步是按这个口径实现闭环，并补齐质量属性和数据边界。**


## 1. 仓库结构

| 路径 | 作用 |
|---|---|
| `windtunn-main/README.md` | 项目总览与交付状态 |
| `windtunn-main/docs/dataset_delivery.md` | 数据口径、限制、交接指南 |
| `windtunn-main/docs/ACCEPTANCE_1207.md` | 935 行主表验收报告 |
| `windtunn-main/docs/guidance_loop_dev_spec.md` | 制导闭环接口规格 |
| `windtunn-main/docs/control_approach_roadmap.md` | 经典基线、DAgger、残差 RL 路线 |
| `windtunn-main/docs/mujoco_alignment_questions.md` | MuJoCo 力注入与坐标约定 |
| `windtunn-main/guidance_sim/aero/` | 主表、旧表、舵效表、查表程序、阻尼 |
| `windtunn-main/openfoam/airframe-sweep/` | CFD 几何、扫气脚本、后处理、验收工具 |
| `windtunn-main/wt_jobs/` | 多机生产、采集、审计、看板 |
| `windtunn-main/wt_jobs/tri_dart/` | 三角翼制导镖的几何与压心分析，独立于主表 |

## 2. 端到端架构

```mermaid
flowchart TB
  A["CAD STEP / STL<br/>X 布局四板翼 + 四舵"] --> B["deflect_stl.py<br/>按真实铰链轴生成舵偏几何"]
  B --> C["OpenFOAM v12<br/>snappyHexMesh + simpleFoam k-ω SST"]
  C --> D["post_process.py<br/>风轴系数 + 力矩参考点平移"]
  D --> E["aero_table.csv<br/>935 行 δ=0 基座"]
  C --> F["delta_sweep_v5.sh<br/>10 个舵偏工况"]
  F --> G["delta_table_v5.csv<br/>四舵独立角增量"]
  E --> H["lookup_aero.py<br/>AeroTable.coeffs / aero_forces"]
  G --> I["delta_lookup.py<br/>delta_coeffs / delta_forces_B"]
  H --> J["MuJoCo<br/>六自由度积分"]
  I --> J
  J --> K["Detector + Guidance / RL"]
  K -->|"四片舵 δ1..δ4"| J
  J --> L["命中 / 脱靶量 / 发散统计"]
  L --> M["出域警告或补点需求"]
  M --> C
```

接口口径：

- 气动表、舵效表和查表程序已经存在，接口见本文 §4、§5。
- 仿真器使用 MuJoCo，MJCF 采用 free joint + 四片舵 hinge。
- 控制器直接输出四片舵角。
- 接口以 `docs/guidance_loop_dev_spec.md` 和本文为准。

### 2.1 CFD 生产配置

主表的生产配置来自验收报告和任务包协议：

| 项目 | 值 |
|---|---|
| 求解器 | OpenFOAM v12，simpleFoam，k-ω SST |
| 网格 | `SURF_LEVEL=5`、`FIN_LEVEL=7`、`BOX_LEVEL=3` |
| 边界层 | `addLayers=false`，无边界层 |
| 结束步数 | 按 α 分档 600 / 1000 / 1500 |
| 生产机器 | qianli、NUC1、NUC2、桌面机 |
| 任务包 | 17 个包 + P01 的 4 个分片 |
| 主表总数 | 935 例 |
| 写入方式 | append-only，按键判重 |

这套配置的意思是：主表是稳态 RANS 数据，不是瞬态大涡模拟，也不是风洞实测。它适合查表式六自由度仿真，不适合直接用来讨论高频非定常分离。

## 3. 坐标系、几何与参考量

### 3.1 坐标系

| 坐标系 | 定义 | 用途 |
|---|---|---|
| W | ENU，x 东、y 北、z 上，右手系 | 位置、速度、弹道 |
| B | x 前弹轴、y 右、z 下，右手系 | 气动力、力矩、角速度、舵面定义 |
| C | 相机系，z 前光轴、x 右、y 下 | 目标检测、视线 |
| I | 图像系，u 右、v 下、原点左上 | 像素坐标 |

`lookup_aero` 输出的是 **B 系**。建议 MJCF 的 body 直接按 B 系建立，即 x 前、y 右、z 下，这样可以省掉一层旋转。若采用 MuJoCo 常见的 x 前、y 左、z 上，则必须做轴向转换：

```text
x_MJCF =  x_B
y_MJCF = -y_B
z_MJCF = -z_B
```

力和力矩向量都要按同一关系转换，并检查力矩符号。

### 3.2 几何

| 项目 | 值 |
|---|---|
| 构型 | X 布局四板翼 + 四片尾缘舵 |
| 外形尺寸 | 114.6 × 114.6 × 239.3 mm |
| STEP 实体数 | 30 个闭合实体 |
| 舵面 | fin1..fin4，绕 v4 真铰链轴右手正转 |
| 舵面行程 | 文档给出 ±20° |
| 参考面积 S_REF | 0.010306121 m² |
| 参考长度 L_REF | 0.1146 m |
| 空气密度 RHO | 1.225 kg/m³ |
| 力矩参考点 MOMENT_REF | `0,0,0`，当前与几何原点重合 |

S_REF 不是实际迎风投影面积，而是“几何包围盒横向最大尺寸 d 的外接圆面积”：

```text
d = 0.1146 m
S_REF = π/4 · d² = 0.010306121 m²
L_REF = d = 0.1146 m
```

这个口径偏保守，系数会被系统性压低。消费方不得擅自换成实际迎风面积；如果换，全表系数必须同比缩放。

### 3.3 质量属性

文件：`openfoam/airframe-sweep/cad/v1/cfd/mass_properties.json`

当前仓库中的内容仍为占位：

```json
{
  "mass_kg": 0.16,
  "com_B": [0.0, 0.0, 0.0],
  "inertia_diag": [0.0008, 0.0042, 0.0042]
}
```

电控给出的重心位置：

```text
重心位于距头端 13.3% 全长处
```

按当前镖体几何换算：

| 项目 | 数值 |
|---|---:|
| 全长 | 239.3 mm |
| 重心距头端 | 13.3% × 239.3 = 31.83 mm |
| 当前 B 系原点距头端 | 约 130.88 mm，即 54.69% 全长 |
| 重心在 B 系的 x 坐标 | 130.88 − 31.83 = +99.05 mm |
| 重心在 B 系的 y、z 坐标 | 0、0（假设左右对称） |
| 换算后的 `com_B` | `[+0.09905, 0.0, 0.0] m` |

也就是说，重心在当前几何原点前方约 99.05 mm。注意：这个换算按“从镖头端量起”理解；如果电控的 13.3% 是从尾端量起，则 `x≈−76.60 mm`，需要先确认基准。

换算依据：`openfoam/airframe-sweep/cad/v1/ANALYSIS.md` 给出全长 239.3 mm、模型前端在 −z、体积加权质心在模型 z≈105.5 mm；几何包围盒头端约 z=−25.38 mm，因此当前 B 系原点距头端约 130.88 mm。

状态：

- 质量 160 g 已确认。
- 重心已由电控给出，换算值见上表。
- 惯量仍是占位值，且应在确定新重心后重新测量或换算。
- 力矩表的参考点是 `MOMENT_REF=0,0,0`。
- 重心变化不改变同一姿态下的 `CL/CD/CY`，但会改变相对重心的 `Cm/Cl/Cn`。
- 重心前移会改善俯仰和航向静稳定性；具体裕度要先把主表和舵效表重投到新重心后再计算。
- 主表和舵效表都要按新重心重投力矩；`recompute_cm.py` 提供主表的重算链路，舵效表需要单独平移。
- 正式使用前要用一个已知工况核对力矩平移的符号；符号错了会比不更新更严重。

## 4. 气动数据合同

### 4.1 主表

文件：`guidance_sim/aero/aero_table.csv`

表头：

```text
V,alpha,beta,de,da,dr,CL,CD,Cm,CY,Cl,Cn
```

元数据：

```text
S_REF=0.010306121
L_REF=0.1146
RHO=1.225
MOMENT_REF=0,0,0
```

覆盖范围：

| 维度 | 取值 | 档数 |
|---|---|---|
| V | 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20 m/s | 11 |
| alpha | −30, −27.5, −25, −22.5, −20, −15, −10, −5, 0, 5, 10, 15, 20, 22.5, 25, 27.5, 30° | 17 |
| beta | −5, −2.5, 0, 2.5, 5° | 5 |
| de, da, dr | 0° | 1 |
| 总行数 | 11 × 17 × 5 = 935 | 935 |

主表是完整笛卡尔积，没有缺格和重复键。`AeroTable.from_csv` 会强制检查这一点。

V=20、α=0、β=0 的基座行：

```text
CL=-0.008409
CD=0.143943
Cm=0.004717
CY=-0.003182
Cl=-0.002579
Cn=0.002909
```

### 4.2 旧表

文件：`guidance_sim/aero/aero_table_t0_546_legacy.csv`

| 维度 | 取值 |
|---|---|
| 行数 | 546 |
| V | 20..25 m/s，6 档 |
| alpha | −15..15°，13 档，步长 2.5° |
| beta | −15, −10, −5, 0, 5, 10, 15°，7 档 |
| de, da, dr | 0° |

用途：可作为 20–25 m/s 的补充域。不能默认与 935 主表直接拼接。必须先检查 V=20 重叠工况的 CL/CD 一致性，再决定合并策略。

另有一张 `aero_table_foldedfin_T0.csv`，是旧折叠舵基准，共 364 行。它不是当前平行舵基准，不能与主表混用。

### 4.3 舵效表

文件：`guidance_sim/aero/delta_table_v5.csv`

舵效表的定义：

> 它是主表的控制面增量表，不是另一份完整气动表。主表给出 δ=0 的基座六系数；舵效表给出某一片或两片舵偏转后，六系数相对零舵位的变化量。完整气动结果 = 主表基座 + 舵效增量。

表头：

```text
tag,fin1,fin2,fin3,fin4,V,alpha,beta,CL,CD,Cm,CY,Cl,Cn
```

当前 10 行：

| tag | fin1 | fin2 | fin3 | fin4 |
|---|---:|---:|---:|---:|
| d1p | +10 | 0 | 0 | 0 |
| d1m | −10 | 0 | 0 | 0 |
| d2p | 0 | +10 | 0 | 0 |
| d2m | 0 | −10 | 0 | 0 |
| d3p | 0 | 0 | +10 | 0 |
| d3m | 0 | 0 | −10 | 0 |
| d4p | 0 | 0 | 0 | +10 |
| d4m | 0 | 0 | 0 | −10 |
| d13dd | +10 | 0 | −10 | 0 |
| d24dd | 0 | +10 | 0 | −10 |

所有行都在 V=20、α=0、β=0 锚点。表中没有 `d0` 行；`delta_lookup._load()` 使用 `_D0_FALLBACK`，其值与主表 V20/α0/β0 对齐。

查表语义：

```text
ΔC(δ1..δ4) = 表内精确匹配，若存在
             否则 Σ_i 单舵锚增量 × |δi|/10
```

限制：

- `|δi| > 10°` 会钳位到 ±10° 并给出 `RuntimeWarning`。
- 中间舵角没有实测，按线性缩放。
- 未测组合按单舵叠加，`d13dd` 的实测叠加最差偏差约 31.2%，`d24dd` 约 23.3%。
- 文档把未测组合不确定度按 ±45% 估计。
- `delta_forces_B` 会把锚点增量施加到任意 `(V, alpha, beta)`，这是叠加假设的延伸，不是实测。

### 4.4 动导数

文件：`guidance_sim/aero/damp_defaults.json`

当前值：

```text
Cmq = -0.2582602915175388
Cnr = -0.26765284233838105
Clp = null
```

状态：`VOID_SOURCE_20261205`。

原因：提取所用 GPU-LBM 批次存在体素化抹除零件的几何缺陷。文档建议 RL 短期用 RANS 部件法估值 `Cmq ≈ −0.23 ~ −0.30` 兜底，或等重新提取。

重要风险：`lookup_aero.load_damp()` 只检查文件是否存在和 `value` 是否为 `null`，**不检查 VOID 标记**。因此：

```python
F, M = table.aero_forces(V_B, omega_B)          # damp=None -> 自动加载 VOID 值
F, M = table.aero_forces(V_B, omega_B, damp={}) # 显式关闭阻尼
```

接 RL 时建议显式传 `damp={}`，直到重新提取或实飞标定完成。

### 4.5 数据域总表

| 数据 | V | alpha | beta | 舵角 | 行数 |
|---|---|---|---|---|---|
| 主表 | 10–20 | ±30° | ±5° | δ=0 | 935 |
| 旧表 | 20–25 | ±15° | ±15° | δ=0 | 546 |
| 折叠舵旧表 | 15/20/25/30 | ±15° | ±15° | δ=0（折叠 45°） | 364 |
| 舵效表 | 20 | 0 | 0 | 四舵 ±10° | 10 |

当前没有任何一张表同时覆盖“V 10–25、β ±15、四舵 ±20、所有 α”的完整训练域。

速度域按讨论确定为 `V=10–20 m/s`，主表与这个范围一致。旧表 `V=20–25` 仅在决定扩展时作为补充。

### 4.6 验收与质量

验收报告：`docs/ACCEPTANCE_1207.md`

已确认：

- 主表 935/935 行。
- 四机审计 1013 例，零 BAD。
- `verify_tables` 六道关 PASS。
- 表头元数据一致。
- 935 个六维键唯一。
- 跨表零重叠。
- CD>0、|CL|<3、六系数有限。
- 与旧表 21 个同键工况匹配。
- 3 条 WARN 都在 V20、α=0、β=0/±5，原因是 CL 本身接近零，相对差被放大；绝对差小于 0.009。
- 物理抽检：β 镜像 374 对、α 镜像 88 对、α 光滑性 1485 项二阶差分。
- 99 条违例集中在 |α|≥15° 的深失速 CY 通道；|α|<15° 线性区零违例。

当前表的主要质量问题：

- 深失速带 CY 分支不对称。
- 分岔区 CD 双簇。
- 舵效只有单锚点。
- 动导数 VOID。
- 重心已由电控给出；惯量仍占位。

### 4.7 从当前表直接算出的局部导数

为了便于讨论，本文对当前 935 行表做了只读回归，不修改文件。结果如下：

注意：下表的力矩导数均相对当前表头 `MOMENT_REF=0,0,0`。电控给出的重心换算到 B 系约为 `x=+0.09905 m`，因此正式做控制设计前，必须先把主表和舵效表的 `Cm/Cl/Cn` 重投到新重心，再重算 `Cm_alpha`、`Cn_beta` 等力矩导数；不能直接把下表用于新重心。

| 量 | V=10 | V=15 | V=20 | 方法 |
|---|---:|---:|---:|---|
| CL_alpha | +2.304 /rad | +2.288 /rad | +2.319 /rad | β=0，α∈[−5,5] 线性回归 |
| Cm_alpha | +0.537 /rad | +0.567 /rad | +0.560 /rad | β=0，α∈[−5,5] 线性回归 |
| Cm_alpha | +0.537 /rad | +0.567 /rad | +0.560 /rad | α=±5 中心差分 |
| Cn_beta | −0.608 /rad | −0.636 /rad | −0.646 /rad | α=0，β=±5 中心差分 |
| Cn_beta | −0.573 /rad | −0.572 /rad | −0.572 /rad | α=0，β=±2.5 中心差分 |
| CY_beta | −2.048 /rad | −2.038 /rad | −2.041 /rad | α=0，β=±5 中心差分 |
| Cl_beta | 约 +0.006 /rad | 约 +0.007 /rad | 约 +0.006 /rad | α=0，β=±5 中心差分 |

与文档值的对照：

| 量 | 文档值 | 当前 935 表直接回归 | 说明 |
|---|---:|---:|---|
| CL_alpha | +2.40 /rad | +2.29 ~ +2.32 /rad | 约差 3–5% |
| Cm_alpha | +0.59 /rad | +0.54 ~ +0.57 /rad | 约差 3–8%，同号同量级 |
| Cn_beta | −0.434 /rad | −0.57 ~ −0.65 /rad | 差异明显 |

Cn_beta 差异的可能来源：

- 文档值来自旧 T0 表，β 范围 ±15°。
- 当前 935 表 β 只有 ±5°。
- 当前表在 β=+5 和 β=−5 的 Cn 不对称：V20 时约为 −0.0628 和 +0.0499，存在约 0.006 的偏置。
- 大侧滑区的非线性会让“全范围平均斜率”和“小侧滑局部斜率”不同。

因此，**不要把文档里的 −0.434 直接当成当前表的局部导数使用**。做增益设计前应明确：用哪个表、哪个 β 区间、中心差分还是线性回归。

## 5. 查表 API

### 5.1 主表查表

文件：`guidance_sim/aero/lookup_aero.py`

核心类：

```python
class AeroTable:
    KEYS = ("V", "alpha", "beta", "de", "da", "dr")
    COEFFS = ("CL", "CD", "Cm", "CY", "Cl", "Cn")
```

加载：

```python
from lookup_aero import load_table, lookup_aero

table = load_table()  # 默认读同目录 aero_table.csv，按 mtime 热加载
```

系数插值：

```python
c = table.coeffs(V, alpha, beta, de, da, dr)
# c = {"CL":..., "CD":..., "Cm":..., "CY":..., "Cl":..., "Cn":...}
```

力和力矩：

```python
F_B, M_B = table.aero_forces(
    V_B,                 # B 系速度分量 (u, v, w)，单位 m/s
    omega_B=None,        # B 系角速度，单位 rad/s
    de=0.0, da=0.0, dr=0.0,
    damp={},             # 显式关闭当前 VOID 阻尼
    wind_noise_std=0.0,
    rng=None,
)
```

便捷入口：

```python
F_B, M_B = lookup_aero(V, alpha, beta, de, da, dr)
```

注意：`lookup_aero()` 内部调用 `aero_forces(V_B, None, ...)`，`omega_B=None`，所以这条路径不会应用阻尼。它也不适合传入非零 `de/da/dr`，因为主表这些维度只有 0，会钳位并警告。正确用法是：

```python
F0, M0 = lookup_aero(V, alpha, beta, 0, 0, 0)
dF, dM = delta_forces_B(fin1, fin2, fin3, fin4, V, alpha, beta)
F, M = F0 + dF, M0 + dM
```

### 5.2 出域行为

`AeroTable._loc()` 的行为：

- 单值维度：如果输入偏离唯一值，取该值并给 `RuntimeWarning`。
- 多值维度：超出范围时钳位到边界，并给 `RuntimeWarning`。
- 不会抛异常。

因此 RL 训练必须统计 `RuntimeWarning` 次数。警告多，说明策略在表外探索。

### 5.3 插值

`coeffs()` 对六个维度做局部线性插值。主表 α 不是等距网格，但 `_loc()` 使用 `searchsorted` 找相邻点，所以支持非均匀网格。`from_csv` 只要求每个维度严格升序，不要求等距。

### 5.4 舵效查表

文件：`guidance_sim/aero/delta_lookup.py`

```python
from delta_lookup import delta_coeffs, delta_forces_B

dc = delta_coeffs(fin1, fin2, fin3, fin4)
dF, dM = delta_forces_B(fin1, fin2, fin3, fin4, V, alpha, beta)
```

`delta_forces_B` 使用与主表相同的稳定轴基和 B 系力矩定义。它内部硬编码 `rho=1.225`，当前与表头一致。

注意：`delta_lookup._load()` 没有 mtime 热加载。舵效表更新后，需要重启训练进程或重新导入模块才能生效。主表 `lookup_aero` 是热加载的，两者行为不同。

### 5.5 阻尼路径

`aero_forces` 的阻尼项：

```text
M_damp = 0.25 · rho · V · S · L² · [Clp·p, Cmq·q, Cnr·r]
```

其中 `p, q, r` 是 B 系角速度分量。当前 `Clp=null`，代码按 0 处理；`Cmq/Cnr` 数值 VOID。

## 6. 力与力矩公式

输入速度在 B 系：

```text
V_B = [u, v, w]
V   = sqrt(u² + v² + w²)
alpha = atan2(w, u)
beta  = atan2(v, sqrt(u² + w²))
```

动压：

```text
qbar = 0.5 · rho · V²
```

稳定轴基：

```text
xh = V_B / V
zs = normalize([0,0,1] - dot([0,0,1], xh) · xh)
ys = cross(zs, xh)
```

力和力矩：

```text
F_B = qbar · S_REF · (CD·(-xh) + CL·(-zs) + CY·ys)
M_B = qbar · S_REF · L_REF · (Cl·[1,0,0] + Cm·[0,1,0] + Cn·[0,0,1])
```

符号约定：

- `CD` 沿来流反方向。
- `CL` 沿 `-zs`，即 B 系上方。
- `CY` 沿 `ys`。
- `Cl` 绕 B 系 x 轴。
- `Cm` 绕 B 系 y 轴，正值为抬头。
- `Cn` 绕 B 系 z 轴。

## 7. 目标仿真器接口

### 7.1 引擎与模型

| 项目 | 约定 |
|---|---|
| 物理引擎 | MuJoCo |
| 渲染 | MuJoCo |
| 物理步长 | 0.002 s，500 Hz |
| 模型格式 | MJCF |
| 自由度 | free joint + 四片舵 hinge |
| 质量 | 0.16 kg |
| 重心 | 电控给出距头端 13.3% 全长，换算 `com_B≈[+0.09905, 0, 0] m` |
| 惯量 | 待实测，且应在确定新重心后更新 |
| 坐标系 | MJCF body 建议按 B 系建立 |

MJCF 的 `option timestep` 与主循环一致，设为 `0.002`。弹体使用 free joint；四片舵使用四个独立 hinge。

### 7.2 动作接口

```text
action = [δ1, δ2, δ3, δ4]
```

单位是弧度，目标行程 ±20°。仿真器内部再执行限幅和速率限制。

舵机模型：

```text
δ_cmd
  -> 速率限制 300°/s
  -> 一阶滞后 τ=10 ms
  -> 行程限幅 ±20°
  -> δ_act
```

RL 的动作空间直接对应四片舵角。

### 7.3 气动接口

气动来源固定为主表 + 舵效表：

```python
F0, M0 = lookup_aero(V, alpha, beta, 0, 0, 0)
dF, dM = delta_forces_B(fin1, fin2, fin3, fin4, V, alpha, beta)
F_B = F0 + dF
M_B = M0 + dM
```

主表负责 δ=0 基座；舵效表负责四片舵偏转后的增量。气动来源固定为这两张表。

### 7.4 力与力矩注入

`lookup_aero` 和 `delta_forces_B` 输出 B 系力/力矩，参考点是 `MOMENT_REF`。MuJoCo 中建议使用 `xfrc_applied` 把力和力矩施加到弹体质心；如果 MJCF body 原点与全系统质心不重合，需要先做力矩平移：

```text
M_com = M_ref + (com - ref) × F
```

坐标约定和注入细节见 `docs/mujoco_alignment_questions.md` §2。

### 7.5 相机与视觉

标称工作点：

| 项目 | 值 |
|---|---|
| 分辨率 | 640 × 480 |
| FOV | 60° |
| 频率 | 30 Hz |
| 光轴 | 弹体前方 |
| 图像上方 | 弹体上方 |
| 内参 | 由 MuJoCo 相机参数确定 |

视觉链路按 `docs/guidance_loop_dev_spec.md` §4.3/§4.4 实现。靶标优先使用 ArUco，后续可替换真实纹理。

### 7.6 观测

建议 `obs` 至少包含：

```text
t
p_W
v_W
q
omega_B
acc_B
fin_act
hit
miss_distance
```

如果走视觉制导，再增加目标视线方向或检测结果。

### 7.7 终止条件

| 条件 | 建议 |
|---|---|
| 命中 | 与目标距离小于命中半径 |
| 触地 | 弹体高度低于地面阈值 |
| 超时 | 超过最大仿真时间 |
| 发散 | 角速度或位置出现非物理发散 |

命中半径、地面阈值、最大仿真时间在仿真配置中冻结。

### 7.8 环境封装

训练侧使用 Gym/Gymnasium 风格的 `reset()` / `step()` 封装。环境内部负责：

- episode 初始状态采样；
- 风、质量、惯量、舵机参数扰动；
- 动作限幅和舵机动力学；
- 气动查表；
- MuJoCo 步进；
- 奖励计算；
- 终止和超时；
- 日志与随机种子。

## 8. 真表与四舵的接入接口

### 8.1 数据流

```text
MuJoCo 状态
  -> B 系速度 V_B
  -> alpha, beta
  -> 主表 δ=0 基座 F0, M0
  -> 四片舵角 fin1..fin4
  -> 舵效增量 dF, dM
  -> F_B = F0 + dF, M_B = M0 + dM
  -> 施加到质心
  -> MuJoCo 步进
```

### 8.2 伪代码

```python
from aero.lookup_aero import load_table
from aero.delta_lookup import delta_forces_B

table = load_table()

def aero_B(V_B, omega_B, fin_act, damp=None):
    V = np.linalg.norm(V_B)
    alpha = np.degrees(np.arctan2(V_B[2], V_B[0]))
    beta = np.degrees(np.arctan2(V_B[1], np.hypot(V_B[0], V_B[2])))

    F0, M0 = table.aero_forces(
        V_B,
        omega_B=omega_B,
        de=0.0, da=0.0, dr=0.0,
        damp={} if damp is None else damp,
    )

    dF, dM = delta_forces_B(*fin_act, V, alpha, beta)
    return F0 + dF, M0 + dM
```

如果 MJCF 不是按 B 系建立，在施加到 MuJoCo 之前做一次坐标转换；转换后必须检查力和力矩符号。

### 8.3 舵机模型

四片舵分别执行：

```text
δ_act = first_order_lag(rate_limit(δ_cmd, 300°/s), τ=10ms)
δ_act = clip(δ_act, -20°, +20°)
```

舵面在 MuJoCo 中可以用运动学 hinge 摆位，避免位置伺服马达的反作用力矩影响弹体。舵面的气动效应由舵效表计算，不由 MuJoCo 的碰撞或关节力矩计算。

### 8.4 质量属性

接入前至少完成：

1. 实机称重，确认 160 g。
2. 核对电控重心的 13.3% 基准（头端或尾端），更新 `com_B`。
3. 测或估算三轴惯量，并换算到新重心，更新 `inertia_diag`。
4. 用 `recompute_cm.py` 重算主表力矩参考点，舵效表也按新重心重投 `Cm/Cl/Cn`。
5. 重新检查配平和静稳定性；旧的 `Cm_alpha/Cn_beta` 不能直接沿用。

### 8.5 阻尼

三个选项：

1. `damp={}` 关闭，先用纯准定常表。
2. 用 RANS 部件法估值 `Cmq≈−0.23~−0.30`，作为保守阻尼。
3. 重新做强迫振荡提取，或做实飞振荡衰减标定。

不建议直接使用当前 `damp_defaults.json` 的 VOID 数值。

### 8.6 必做校验

接入后至少检查：

- α>0 时 CL>0，升力方向向上。
- 正舵偏产生的俯仰力矩方向符合预期。
- β>0 时侧力和偏航力矩方向符合预期。
- 四片舵各自单独偏转时，六个系数的增量符号符合舵效表。
- 力矩参考点变化后，`M' = M + (c'−c)×F` 的平移方向正确。
- 出域查询会触发警告，训练日志能统计触发次数。

## 9. RL 方案选项

文档给出的路线是：

```text
经典 PN/PID 参数枚举
  -> DAgger（用经典律当专家）
  -> 残差 RL（经典律 + NN 补偿）
  -> 纯 RL / 网格化专家库
```

| 方案 | 需要什么 | 优点 | 风险 |
|---|---|---|---|
| 经典 PN/PID | 可靠气动表、姿态内环、参数搜索 | 可解释、可保底、容易验收 | 大扰动和非线性下性能有限 |
| DAgger | 经典专家、可交互仿真、状态覆盖 | 比纯 RL 容易收敛，能利用专家 | 需要大量专家轨迹和在线纠错 |
| 残差 RL | 经典基线、NN 补偿器 | 安全性好，NN 只学修正量 | 补偿器可能学到错误相关性 |
| 纯 RL | 大算力、稳定仿真、完整奖励 | 上限高 | 样本效率低，容易利用模型误差 |

建议顺序：

1. 先做经典姿态稳定 + 比例导引，确认真表闭环能命中。
2. 用经典律做 DAgger 专家，收集状态-舵角对。
3. 如果 DAgger 在风扰下仍不稳，退到残差 RL。
4. 纯 RL 只在仿真保真度、奖励设计、评估体系都稳定后再做。

### 10.1 奖励建议

文档提出的奖励项：

```text
视线角误差：R = 1 / (|e| + 0.1)
距离拉近：D_t < D_{t-1} 时给正奖励
控制代价：−k1·Σδi² − k2·Σ(Δδi)²
姿态边界：|α|>15° 或 |β|>15° 时 −500 并终止
命中：距离 <0.5 m 时 +1000
未命中：−1000
```

这些是方案，不是已实现接口。实际训练要重新标定权重，并注意：

- 命中半径和终止半径要分开定义。
- 不要让“贴 15° 边界飞行”成为最优策略。
- 控制代价不能大到让策略不敢修正。
- 奖励尺度要配合 PPO/SAC 等算法的价值估计。

### 10.2 域随机化

建议至少覆盖：

- 初速度 10–20 m/s（当前讨论口径）。
- 初始位置 ±2 m。
- 初始姿态小扰动。
- 常值风 + 阵风。
- 质量 ±5%。
- 惯量 ±10%。
- 舵机延迟 5–20 ms。
- 舵机速率 200–350°/s。
- 传感器噪声、丢帧、延迟。
- 气动系数小扰动。

当前主表速度只到 20 m/s，beta 只到 ±5°。如果训练域超过这些范围，必须先补表或限制采样。

## 10. 评估协议

### 11.1 指标

| 指标 | 定义 |
|---|---|
| 命中率 | 命中次数 / 总发数 |
| CEP50 | 脱靶量中位数 |
| CEP90 | 脱靶量 90% 分位 |
| 发散率 | `end_reason=diverge` 比例 |
| 触地率 | `end_reason=ground` 比例 |
| 超时率 | `end_reason=timeout` 比例 |
| 姿态越界率 | |α|>15° 或 |β|>15° 的时间比例 |
| 控制量 | Σδ²、Σ(Δδ)²、最大舵角 |
| 饱和率 | 舵角达到 ±20° 的时间比例 |
| 表外查询率 | `RuntimeWarning` 次数 / 总查询次数 |
| 计算时间 | 每发仿真耗时、每秒步数 |

### 11.2 测试矩阵

| 场景 | 内容 |
|---|---|
| 标称 | 无风、无扰动、固定初始状态 |
| 初始散布 | 位置、速度、姿态随机 |
| 风扰 | 常值风、阵风、Dryden 可选 |
| 质量/惯量 | 参数扰动 |
| 舵机 | 延迟、速率、死区、饱和 |
| 视觉 | 噪声、丢帧、延迟、遮挡 |
| 气动 | 系数小扰动、表外插值 |
| 几何 | 如果换镖体，必须全表重算 |

### 11.3 里程碑

文档给出的 M1–M3：

- M1：检测率 ≥99%，像素抖动 ≤2 px，单帧 ≤20 ms。
- M2：无风无扰，命中率 100%（n≥20），舵面不持续饱和。
- M3：蒙特卡洛 1000 发，CEP 达到指标，无发散弹道。

M2/M3 是目标验收；完成前不进入大规模 RL 训练。

## 11. 需要共同决定的问题

以下三项已经确定，不再作为开放选项：

- 物理与渲染引擎：MuJoCo。
- 动作空间：四片舵 `δ1..δ4`。
- 气动来源：主表 + 舵效表。

1. **目标镖体是哪一型？**  
   当前主表是 X 布局四板翼四舵镖体。三角翼制导镖只有几何和压心分析，没有气动表。若目标不是当前构型，主表不能直接使用。

2. **四片舵如何编号、铰链轴和正方向如何定义？**  
   舵效表按 fin1..fin4 记录，必须先和几何、MJCF hinge 轴、正方向对齐。

3. **舵机模型用什么参数？**  
   最大角、最大角速度、一阶滞后、死区、回差、饱和。

4. **训练域多大？**  
   速度已按讨论定为 V10–20。是否扩展 β±15、舵 ±20，以及未来是否扩展 V20–25，需要算力和时间预算。

5. **重心基准和惯量什么时候确认？**  
   电控给出的重心是距头端 13.3% 全长；需确认该基准。惯量仍未实测，且必须换算到新重心。

6. **动导数怎么处理？**  
   关闭、用 RANS 估值、重新提取、实飞标定。四选一。

7. **奖励和终止条件怎么定？**  
   特别是 α/β 边界、命中半径、触地判定、控制代价权重。

8. **评估指标和验收门槛是什么？**  
   命中率、CEP50/90、发散率、控制量、表外查询率，需要有明确数值。

9. **部署形式是什么？**  
    ONNX/TFLite、控制频率、机载算力、传感器输入、失效回退策略。

## 12. 建议的下一步工程顺序

```mermaid
flowchart TB
  A["冻结镖体几何与舵面编号"] --> B["冻结坐标系与四舵符号"]
  B --> C["补质量、质心、惯量"]
  C --> D["建立 MuJoCo MJCF 与四舵关节"]
  D --> E["把真表接入 MuJoCo 步进"]
  E --> F["实现四舵舵机模型"]
  F --> G["用已知工况校验力与力矩符号"]
  G --> H["经典姿态稳定 + 比例导引"]
  H --> I["M2 标称命中验收"]
  I --> J["DAgger 或残差 RL"]
  J --> K["M3 蒙特卡洛验收"]
  K --> L["导出与部署"]
```

其中“用已知工况校验力与力矩符号”不能省。最少要检查：

- α>0 时 CL>0，升力方向向上。
- 正舵偏产生的俯仰力矩方向符合预期。
- β>0 时侧力和偏航力矩方向符合预期。
- MJCF 坐标转换后，俯仰和偏航没有反号。
- 力矩参考点变化后，`M' = M + (c'−c)×F` 的平移方向正确。

## 13. 只读核对命令

以下命令只读取文件，不修改仓库。执行 Python 时如果会产生 `__pycache__`，请在副本或只读环境中运行。

查看主表行数和范围：

```bash
python3 - <<'PY'
import csv
p = "windtunn-main/guidance_sim/aero/aero_table.csv"
rows = []
with open(p, encoding="utf-8-sig") as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith("#") and not line.startswith("V,"):
            rows.append([float(x) for x in line.split(",")])
print("rows", len(rows))
for i, name in [(0, "V"), (1, "alpha"), (2, "beta"), (3, "de")]:
    print(name, sorted({r[i] for r in rows}))
PY
```

查看查表自测：

```bash
python3 windtunn-main/guidance_sim/aero/lookup_aero.py
```

查看舵效自测：

```bash
python3 windtunn-main/guidance_sim/aero/delta_lookup.py
```

查看验收报告：

```bash
sed -n '1,220p' windtunn-main/docs/ACCEPTANCE_1207.md
```

查看查表接口：

```bash
rg -n "def lookup_aero|def delta_forces_B|DELTA_LIMIT" \
  windtunn-main/guidance_sim/aero
```

## 14. 证据索引

| 事实 | 文件 |
|---|---|
| 主表 935 行 | `guidance_sim/aero/aero_table.csv` |
| 舵效 10 行 | `guidance_sim/aero/delta_table_v5.csv` |
| 旧表 546 行 | `guidance_sim/aero/aero_table_t0_546_legacy.csv` |
| 查表实现 | `guidance_sim/aero/lookup_aero.py` |
| 舵效实现 | `guidance_sim/aero/delta_lookup.py` |
| 阻尼数据 | `guidance_sim/aero/damp_defaults.json` |
| 质量属性 | `openfoam/airframe-sweep/cad/v1/cfd/mass_properties.json` |
| 几何参数 | `openfoam/airframe-sweep/geometry/airframe_params.json` |
| CFD 工作区说明 | `openfoam/airframe-sweep/README.md` |
| 数据交付说明 | `docs/dataset_delivery.md` |
| 验收报告 | `docs/ACCEPTANCE_1207.md` |
| 接口规格 | `docs/guidance_loop_dev_spec.md` |
| MuJoCo 对齐 | `docs/mujoco_alignment_questions.md` |
| 控制路线 | `docs/control_approach_roadmap.md` |
| 三角翼分析 | `wt_jobs/tri_dart/` |

## 15. 结论

从“数据”角度看，项目已经有一个可查询的 935 行定常气动主表和一个 10 行舵效表，验收链完整。  
从“目标架构”角度看，已经明确为 MuJoCo 物理与渲染、四片舵独立控制、主表 + 舵效表查表。  
从“方案讨论”角度看，最需要先解决的是：

1. 目标镖体是否就是当前 X 布局四舵构型。
2. 四片舵编号、铰链轴、正方向和舵机参数。
3. 侧滑角和舵角是否要扩展到 β±15、舵 ±20；速度 10–20 已定。
4. 重心基准、惯量、动导数什么时候能给出可信值。

这些事项确定后，按 MuJoCo + 四舵 + 真表做经典基线，再上 DAgger/残差 RL，顺序会比较稳。
