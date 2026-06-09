# 技术方案

## 推荐技术栈

- 开发语言：Python
- 桌面 UI：PySide6
- 本地数据：JSON
- DOCX 读取：python-docx
- HTTP 请求：httpx 或 requests
- 图片保存：直接保存 API 返回的 PNG 数据或 base64 解码结果

## 项目结构建议

```text
0608demon01/
  CLAUDE.md
  DEVELOPMENT_LOG.md
  docs/
    01_requirements.md
    02_technical_plan.md
    03_ui_design_spec.md
    04_execution_plan.md
    05_safety_quality.md
  src/
    main.py
    app/
      ui/
      services/
      models/
      storage/
  projects/
  outputs/
  tests/
```

## 核心模块

### UI 模块

负责窗口界面、按钮、列表、编辑区、状态提示。

### 输入模块

负责读取：

- 粘贴文本
- TXT 文件
- DOCX 文件

### 模型服务模块

负责调用 `geeknow.top` API。

第一版需要封装：

- 语言模型请求。
- 生图模型请求。
- 错误处理。
- 超时处理。
- 返回结果解析。

接口细节需要等用户登录网站后查看 API 文档确认。

已根据 `geeknow.top` 文档确认并接入：

- 语言模型默认路径：`/v1/chat/completions`
- 生图模型默认路径：`/v1/images/generations`
- 鉴权方式默认：`Authorization: Bearer <API Key>`
- 图片返回支持：`b64_json` 与 `url`
- 默认语言模型：`gpt-5`
- 默认生图模型：`gpt-image-2`
- 生图默认比例：`1:1`
- 生图默认返回格式：`b64_json`
- 图片比例配置保存在本机设置中，可选 `1:1`、`4:3`、`3:2`、`2:3`、`16:9`、`9:16`。
- 接口请求时由软件自动把比例映射为 `geeknow.top` 支持的尺寸档位，例如 `1:1` 映射为 `1024x1024`。

如果 `geeknow.top` 实际接口与以上格式不同，应只修改 `src/app/services/model_client.py`，不要把接口细节散落到 UI 代码中。

### 资产数据模块

定义人物、服饰版本、场景、道具、生成状态等数据结构。

### 本地存储模块

负责：

- 保存项目。
- 打开项目。
- 保存图片。
- 保存失败记录。

API Key 单独保存在本机配置文件：

- `config/settings.json`

项目文件不保存 API Key，避免分享项目文件时泄露密钥。

## 提示词与解析模块

提示词模块：

- `src/app/services/prompt_builder.py`

解析模块：

- `src/app/services/asset_parser.py`

模型提取资产时必须要求返回结构化 JSON。解析失败时需要提示用户，不允许静默吞掉错误。

## 数据格式建议

第一版推荐使用 JSON 项目文件。

```json
{
  "novel_text": "",
  "global_style": "",
  "characters": [],
  "scenes": [],
  "props": [],
  "created_at": "",
  "updated_at": ""
}
```

图片文件建议保存在项目文件旁边的文件夹中，例如：

```text
my_project.novelasset.json
my_project_assets/
  characters/
  scenes/
  props/
```

当前第一版实际默认项目根目录为：

```text
测试/
```

每个项目默认创建独立文件夹：

```text
测试/
  项目_YYYYMMDD_HHMMSS/
    项目.novelasset.json
    pdownload/
      xxx.png
```

源码运行时 `测试` 位于项目根目录；打包版运行时 `测试` 位于 exe 同级目录。用户在界面中生成图片后，软件会显示图片路径和预览。

## API 已确认事项

已通过 `geeknow.top` 文档确认：

- API Base URL。
- 鉴权 Header。
- 语言模型接口路径。
- 生图模型接口路径。
- `gpt-5` 模型名称是否直接可用。
- `gpt-image-2` 模型名称是否直接可用。
- 图片返回格式支持 URL 与 base64。
- 常见错误码格式。

仍需在真实 API Key 下验证：

- 当前 API Key 是否启用了 `gpt-5`。
- 当前 API Key 是否启用了 `gpt-image-2`。
- 一次约 1 万字提取时是否触发上下文或响应长度限制。
- 批量生成时的频率限制与等待策略。

## 第一版风险点

- API 是否完全兼容 OpenAI 格式未知。
- 图片接口返回格式未知。
- 模型对“所有场景和道具”的提取可能产生遗漏，需要通过提示词和可编辑列表降低风险。
- 生成全部资产可能耗时较长，需要状态提示和失败记录。
