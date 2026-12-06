# gk-coach 新手安装与使用指南

这份说明面向不常使用命令行、没有配置过编程环境的用户，以 **Windows 10/11** 为例。

你最终会获得两个使用入口：

- **Kimi Code 插件**：让 Kimi 能读取你的学习记录、组织练习和分析错题。
- **本地学习页面**：在浏览器中导入题库、参加模考、查看错题和收藏。

学习数据保存在你自己的电脑上。项目不附带商业真题，也不需要另外购买模型 API Key；使用 Kimi 处理 AI 任务时，仍需要正常登录 Kimi Code。

> 如果你已经安装并能使用 Kimi Code，可以直接跳到[第三步](#三下载并解压项目)。

## 一、准备必要的软件

### 1. 安装 Python

gk-coach 需要 **Python 3.11 或更高版本**。

1. 打开 Python 官网：<https://www.python.org/downloads/>。
2. 下载 Windows 安装程序。
3. 安装时勾选 **Add python.exe to PATH**（把 Python 加入 PATH），然后按默认选项安装。

安装后检查：

1. 按 `Win + R`，输入 `cmd`，按回车。
2. 在黑窗口中输入：

   ```bat
   python --version
   ```

3. 显示 `Python 3.11.x`、`Python 3.12.x` 或更高版本即可。

如果提示“不是内部或外部命令”，通常是安装时没有加入 PATH。重新运行 Python 安装程序，选择修改并加入 PATH，然后关闭并重新打开命令窗口。

### 2. 安装 Git for Windows

Kimi Code 的命令行环境需要使用 Git Bash。

打开 <https://git-scm.com/download/win>，下载并按默认选项安装即可。这里不需要学习 Git，也不需要创建 GitHub 账号。

### 3. 安装并登录 Kimi Code

如果还没有 Kimi Code，可从官方网站获取：<https://www.kimi.com/code>。

安装并打开后，在输入框中单独发送：

```text
/login
```

按页面提示完成登录。

## 二、确认 Kimi Code 能使用插件命令

在 Kimi Code 的输入框中输入：

```text
/plugins
```

能打开插件管理页面即可。后文所说的“在 Kimi Code 中执行”，都是指**把命令单独发送到输入框**，不是发送到 Windows 的 CMD 或 PowerShell。

## 三、下载并解压项目

### 方法一：下载作者提供的安装包

项目发布到 GitHub 后：

1. 打开项目页面。
2. 进入 **Releases**，选择需要的版本。
3. 在 **Assets** 中下载 `gk-coach-版本号.zip`。
4. 在下载的 ZIP 上右键，选择 **全部解压**。
5. 建议解压到一个容易找到的位置，例如 `D:\gk-coach`。

### 方法二：下载源代码 ZIP

如果没有发布安装包，也可以在项目 GitHub 页面选择 **Code → Download ZIP**，然后同样解压。

无论哪种方式，解压后都打开文件夹检查，应该能直接看到：

```text
kimi.plugin.json
server
web
```

如果只看到另一个同名文件夹，就再打开一层。**安装时应选择真正包含 `kimi.plugin.json` 的那一层文件夹。**

> 不要直接在 Kimi Code 中安装本地 ZIP 文件。请先从资源管理器解压，再安装解压后的文件夹。

## 四、安装 gk-coach 插件

假设解压后的完整文件夹是 `D:\gk-coach`，在 Kimi Code 中执行：

```text
/plugins install D:\gk-coach
```

如果你的文件夹在其他位置，请替换为实际路径。路径与资源管理器地址栏显示的一致即可。

安装完成后，依次执行：

```text
/reload
```

```text
/plugins info gk-coach
```

检查页面中的关键信息：

- `Status` 为 `enabled`
- `state` 为 `ok`
- MCP 服务为已启用状态

也可以输入 `/plugins`，在已安装列表中确认 **gk-coach / 公考学习助手** 已启用。

> 插件会复制到当前 Windows 用户的 `.kimi-code` 目录。以后修改原下载文件夹，不会自动更新安装副本；需要重新安装并再次执行 `/reload`。

## 五、打开本地学习页面

插件安装完成后，还需要启动本地页面。

### 使用 PowerShell 启动

1. 按 `Win + R`，输入 `powershell`，按回车。
2. 输入以下整行命令并按回车：

   ```powershell
   python "$HOME\.kimi-code\plugins\managed\gk-coach\server\dashboard.py" --open
   ```

3. 正常情况下，浏览器会自动打开“公考学习助手”。

### 使用 CMD 启动

如果你打开的是 CMD，则使用：

```bat
python "%USERPROFILE%\.kimi-code\plugins\managed\gk-coach\server\dashboard.py" --open
```

启动后请注意：

- **不要关闭运行命令的黑窗口**，否则本地页面会停止。
- 如果浏览器没有自动打开，复制黑窗口中以 `http://127.0.0.1` 开头的完整地址到浏览器。
- 地址中的访问令牌用于保护本机数据，**不要转发给别人**。
- 如果提示端口已被占用，可改用下面的命令让系统自动选择端口：

  ```powershell
  python "$HOME\.kimi-code\plugins\managed\gk-coach\server\dashboard.py" --open --port 0
  ```

目前每次使用本地页面都需要运行启动命令。关闭页面服务不会删除学习记录，下次启动后仍可继续。

## 六、第一次使用

### 1. 导入一份题库

1. 打开 **题库来源 → 导入本地题库**。
2. 点击 **选择文件…** 选择一题或多题文件；也可以选择题库文件夹，或把文件、文件夹拖入页面。
3. 支持的直接导入格式为 JSON、JSONL、CSV 和 Markdown。
4. 点击 **检查并预览**。
5. 确认题目数量、来源、图片和错误信息，再点击 **确认导入**。

请只导入自己有权使用的题目。如果题目带图片，建议导入整个题库文件夹，并保持原来的图片相对位置。

如果文件与已有题目的考试分类不同，页面会列出差异：

- **保留当前题库分类**：默认值，不覆盖已有分类。
- **采用文件中的分类**：按新文件更新分类，选择后需要重新预览。

如果提示“跨来源同内容题”，默认不会直接导入。核对后选择“合并到唯一候选题”避免重复，或选择“明确保留两题”表示它们确实需要分开，再重新预览。

### 2. 如果文件不能直接导入

自由格式的 Word、PDF、Markdown 等文件可以先生成 AI 转换任务：

1. 在失败预览中点击 **生成 AI 转换任务**。
2. 点击任务旁的 **复制指令**。
3. 把指令粘贴到 Kimi Code 中执行。
4. Kimi 处理完成后回到页面，刷新任务状态。
5. 选择 **使用转换结果**，再次预览并确认导入。

DOC、DOCX、PDF 每次单独转换。扫描版 PDF 需要选择支持图像处理的模型；复杂图表和 OCR 结果必须人工复核。

### 3. 开始一次练习

1. 打开 **模考训练**。
2. 选择考试类型、题量和时间。
3. 点击 **开始模考**。
4. 逐题作答，也可以选填作答信心和疑问标记。
5. 交卷后查看答案、解析和模块表现。

答错或没有把握的题可以加入错题或收藏。隐藏错题只会让它退出重点训练，不会删除原题或成绩。

### 4. 使用 AI 学习功能

“AI 出题”“错题分析”和“今日学习”都会生成本地任务。通常流程是：

```text
在页面选择内容并确认
→ 复制页面生成的指令
→ 粘贴到 Kimi Code 执行
→ 回到页面查看结果
```

模型不会直接修改成绩或复习计划。AI 生成的题目、答案和分析建议仍需你核对。

## 七、学习数据在哪里

Windows 默认保存在：

```text
%LOCALAPPDATA%\gk-coach\
```

其中包括题库、模考、错题、收藏、复习记录和本地任务。私人备份可能包含完整学习记录，不要随意分享。

公开知识包是另一种格式，只包含你明确选择的内容。答案版本也需要逐项选择，未选择的本地答案不会进入公开包。

## 八、常见问题

### 安装时提示找不到插件清单

通常是选错了文件夹层级。请重新选择直接包含 `kimi.plugin.json` 的文件夹，而不是 ZIP 或外层目录。

### `/plugins info gk-coach` 显示状态异常

依次尝试：

1. 确认 `python --version` 能正常运行，且版本不低于 3.11。
2. 再执行一次 `/reload`。
3. 新建一个 Kimi Code 会话后重试。
4. 检查安装目录中是否仍有 `server` 文件夹。

### 浏览器打不开学习页面

- 确认启动命令的黑窗口仍在运行。
- 复制黑窗口输出的完整本地地址，而不是只输入 `127.0.0.1`。
- 尝试在启动命令末尾加上 `--port 0`。
- 如果黑窗口已经关闭，重新运行启动命令即可，已有学习数据不会因此丢失。

### 题目图片没有显示

优先检查原题库的图片是否一起被选择，以及 Markdown 中的相对图片路径是否仍然有效。支持 PNG、JPEG、GIF 和 WebP；不支持 SVG。

### 需要处理 PDF 或老式 DOC 吗

只有使用这些格式时才需要额外组件：

- PDF：运行 `python -m pip install "PyMuPDF==1.27.2.2"`。
- DOC：需要本机 Microsoft Word 或 LibreOffice。
- JSON、JSONL、CSV、Markdown 的基本导入不需要安装这些组件。

## 更多说明

- 完整功能和字段说明见 [README](../README.md)。
- 需要分享或迁移数据前，请阅读 [知识包格式](knowledge-pack.md)。
- Kimi Code 官方插件说明：<https://www.kimi.com/code/docs/en/kimi-code-cli/customization/plugins.html>。
