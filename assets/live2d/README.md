# sollus · 可动皮套（Live2D 素材 + 网页版）

由 `..\normal.psd`（see-through 输出的 768×768 分层图）整理而来。

> **单皮套换表情**：身体、衣服、头发、耳朵、整张脸永远只有 `parts/` 这一套（normal）。
> 开心 / 生气 / 害羞只是把对应表情的「眉 / 眼 / 嘴」（加一点腮红）按同一面部坐标盖到同一张脸上，
> **不会整只角色替换**（不会换姿势、不会换衣装、不会换发色）。详看 `expressions/` 与 `_build_overlays.py`。

## 文件

| 文件 | 说明 |
|---|---|
| `normal_live2d.psd` | **给 Live2D Cubism 用的 PSD**：20 个图层，眼睛/眉毛/睫毛按中线拆成左右（`_L`/`_R`），顺序从底到顶：back_hair → footwear → neck → handwear → bottomwear → topwear → earwear → ears → face → nose → mouth → eyebrow/L/R → eyewhite/L/R → irides/L/R → eyelash/L/R → front_hair |
| `parts/*.png` | 同样的 20 个部件，整幅 768×768 透明 PNG（**唯一皮套**：身体/头/发/脸） |
| `expressions/<mood>/*.png` | 表情叠加部件：`blush.png`（腮红）/`brow.png`（眉）/`eyes.png`（闭眼或压窄的眼睛）/`mouth.png`（嘴），现支持 happy / angry / shy；已对齐回 normal 面部坐标 |
| `expressions/<mood>/expr.json` | 该表情需隐藏的 normal 部件（眉毛、眼睛、嘴）+ 叠加部件清单 |
| `_build_overlays.py` | 生成 `expressions/`：happy 用 see-through 拆出的表情层对齐（双眼质心相似变换）；angry / shy 用 normal 部件形变 + 程序化腮红 |
| `model.json` | 部件清单、画布尺寸、`expressions` 可用表情 |
| `index.html` | **网页版可动皮套**：呼吸、眨眼、追鼠标、点她张嘴说话、拖拽移动、单皮套换表情，背景透明（可直接当 OBS 浏览器源） |

## 网页版怎么玩

双击 `index.html`（或 `打开-网页皮套.cmd`）：

- **拖**：按住她拖到任意位置；
- **看**：虹膜跟着鼠标转；
- **点**：眨眼 + 张嘴说话（0.9 秒）；
- **换表情**：点底部「平静 / 开心 / 生气 / 害羞」或按键盘 `1`–`4`（也可用 URL 锚点 `#happy` / `#angry` / `#shy`）；
- 平时自动呼吸、点头、头发轻摆、每 3–6 秒眨一次眼。换表情时只换脸（眉/眼/嘴/腮红），身体姿势始终一致；`normal` 以外的情绪不眨眼，但呼吸/追视/飘发照常。

背景完全透明，放进 OBS「浏览器源」指向这个 HTML 就能直播叠加；想换尺寸改 `#stage` 的 `width/height`（768 为原始画布）。

## 怎么在 Live2D Cubism Editor 里做成 .moc3

Cubism Editor 没有命令行自动建模接口（`CubismEditor5.bat` 只能 `%1` 打开文件），`.moc3` 只能由编辑器 GUI 导出。下面的流程 10 分钟左右：

1. **打开**：Cubism Editor → `文件 > 新建工程` → 把 `normal_live2d.psd` 拖进画布（或 `文件 > 导入 > PSD`）。图层会自动按名称进「部件」树。
2. **建 ArtMesh**：全选图层 → 右键 `创建 ArtMesh…`（或菜单 `对象 > 创建 ArtMesh`），弹窗里点 **自动生成网格**；对 face、eyes、mouth 建议把「网格数量」调高一点以便弯曲。
3. **建变形器**（按层级从下往上）：
   - 所有部件套一个 `旋转/弯曲` 变形器 → 头部转动用；
   - 另建 `头` 变形器，把 face/眼睛/眉/嘴/前发放进去；
   - `身体` 变形器罩住上衣/裙子/手/鞋；`后发` 单独一层；
   - 每建完一层用 `编辑变形器` 拖 3×3 网格确认影响范围正确。
4. **参数**（`窗口 > 参数`）：
   - `ParamAngleX/Y/Z` → 头变形器旋转；
   - `ParamEyeLOpen / ParamEyeROpen` → 左右 `eyelash` + `irides` + `eyewhite` 的上下压扁（做眨眼：把网格上下压到 0.1 左右即可，现有部件刚好左右分开，能各自开合）；
   - `ParamEyeBallX/Y` → `irides_L/R` 平移（追视）；
   - `ParamMouthOpenY` → `mouth` 上下缩放；
   - `ParamBreath` → 身体变形器轻微上下；
   - 可选：`ParamHairFront/Back` → 前发/后发变形器左右摆。
5. **物理**：`物理设置` 里给 `ParamAngleX`、`ParamHairBack` 加二级动作（头发晃动）；也可以不建，靠参数动。
6. **导出**：`文件 > 导出 > 导出为 moc3`（同时生成 `.model3.json`），然后用 Cubism Viewer 打开验证；放进 VTube Studio / OBS / 自己的程序都可以（网页加载可用官方 `live2dcubismcore.min.js` + `CubismSdkForWeb`）。

> 小提示：`ParamEye*Open` 想更好看，可在 `face` 加一个「闭眼」ArtMesh（用肤色盖住眼睛），把它的不透明度绑到开眼参数上 —— 本 PSD 没有闭眼皮，直接压扁眼睛部件也能看。
