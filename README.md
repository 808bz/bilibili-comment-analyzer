# Bilibili Comment Analyzer

**把评论区整理成能回查的反馈报告**　/　Python · Flask · pywebview · DeepSeek

给运营人员的两条使用路径。可以输入 B 站视频链接分析评论，也可以导入已获授权的 CSV、XLSX 或 JSON 数据，在本地完成清洗、抽样与主题归纳。

[示例数据](docs/example.csv) · [离线报告](docs/report.md) · [桌面入口](docs/bili-tool-ui.png)

[▶ 观看操作录屏 · 导入示例评论、离线分析与查看报告 · 14 秒](https://808bz.github.io/portfolio/demo-z/ba.mp4)

![视频分析与报告预览](docs/bili-tool.png)

## 为什么同时提供网页和桌面入口

命令行便于复跑一批数据。网页适合粘贴单个链接，桌面入口则把交互放进独立窗口。仓库提供源码，桌面启动方式同样需要安装依赖。

## 安装

以下命令适用于 Windows PowerShell 和 Python 3.12。桌面窗口需要 WebView2 运行环境。

~~~powershell
git clone https://github.com/808bz/bilibili-comment-analyzer.git
cd bilibili-comment-analyzer
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
~~~

## 无密钥演示

~~~powershell
.\.venv\Scripts\python.exe -m bilibili_analyzer.pipeline docs/example.csv --analyze --analyzer heuristic
~~~

在 output/ 最新的 pipeline 子目录打开 report_v1.md。示例使用 8 条虚构评论，去重后保留 7 条。离线规则给出正面 3 条、中性 2 条、负面 2 条。可对比[实际运行结果](docs/report.md)，理解从输入到输出发生了什么。

## 复现录屏中的文件分析

在仓库根目录执行以下命令，打开 http://127.0.0.1:5000 ，切换到「文件分析」，导入 docs/example.csv，选择离线启发式后开始分析。

~~~powershell
.\.venv\Scripts\python.exe -m bilibili_analyzer.web_v1
~~~

## 视频链接分析

首次使用时复制配置，填写本地 DEEPSEEK_API_KEY。如需登录，仅使用自己的授权会话。

~~~powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m bilibili_analyzer.web
~~~

访问 http://127.0.0.1:5000 ，输入 BV 号或链接。若希望使用独立窗口，先关闭网页服务，再运行：

~~~powershell
.\.venv\Scripts\python.exe -m bilibili_analyzer.desktop
~~~

## 解释结果时要注意

- 离线示例使用规则，不调用大模型。反讽、方言和短句需要回看原文。
- 评论抽样描述已取得的样本，不能代表所有观众。主题频次适合作为复查入口。
- 在线模式会向所配置的模型服务发送分析文本，可能计费。使用前请确认授权并脱敏，不要上传凭据、原始用户数据或含个人信息的报告。

## 回归测试

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
~~~

测试覆盖导入、清洗、抽样、聚类、分析与报告生成。
