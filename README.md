# 象棋分析 · Xiangqi Lab

> 截一张棋盘图，自动识别当前局面；Pikafish 引擎给出候选着法；点开线路逐步推演；可以按红/黑分别托管给 AI。

本地运行，离线可用。

![preview](preview.png)

## 功能

- **照片识别**：导入截图，自动定位棋盘并识别 90 个交叉点上的棋子，转成标准 FEN
- **局面分析**：三路候选着法 + 评分 + 胜率（红/和/黑），统一按红方视角显示
- **线路预览**：点候选先不落子，点「下一步」才走，可逐步看完整条变化
- **AI 托管**：红方、黑方分别开关，速度三档，随时暂停
- **手动摆子**：识别有误时用调色板逐格修正
- **桌面形态**：可打包为单文件 exe，目标机器无需安装 Python

## 依赖

```
pip install -r requirements.txt
```

- Python 3.10+（开发环境为 3.12）
- numpy / scipy / Pillow：识别
- pywebview：可选，缺省时退回浏览器窗口

## 引擎

程序不包含引擎，需要自行下载 [Pikafish](https://github.com/official-pikafish/Pikafish)：
把 `Pikafish-Windows-x86-64-universal.exe` 和 `pikafish.nnue` 放到 `engine/dist/` 目录下即可。

> Pikafish 采用 **GPL-3.0** 许可。本仓库不包含它；若分发打包了引擎的二进制，需遵守 GPL。

## 运行

```bash
python web/server.py       # 打开 http://127.0.0.1:8765/
```

或直接 `python app.py` 以桌面窗口方式启动。

## 目录

```
app.py                桌面启动器（可选）
web/server.py         后端：静态站点 + UCI 桥接 + 识别接口
web/recognize.py      棋盘识别
web/public/           前端（原生 ES 模块，无需构建）
```

## 说明

- 识别基于「盘面检测 → 9×10 网格拟合 → 90 点分类」，并自动纠正棋盘方向
- 分析前的局面会做合法性校验，非法局面不会送到引擎
- 目前面向 Windows、2D 俯视棋盘
- 识别模板与棋子画风绑定，换一套皮肤需另行准备模板

## 许可证

[MIT](LICENSE)