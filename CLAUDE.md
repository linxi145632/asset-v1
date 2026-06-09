# CLAUDE.md

## 工作说明

本项目是一个 Windows 桌面软件，用于将约 1 万字小说或剧本内容提交给大语言模型分析，提取人物、场景、道具资产，并调用生图模型生成 PNG 图片。

后续开发必须先阅读并遵守 `docs` 文件夹中的标准文件。每次完成开发事项后，需要同步更新根目录的 `DEVELOPMENT_LOG.md`。

## 标准文件路径

- 项目需求：`docs/01_requirements.md`
- 技术方案：`docs/02_technical_plan.md`
- UI 设计规范：`docs/03_ui_design_spec.md`
- 执行步骤：`docs/04_execution_plan.md`
- 安全与质量规范：`docs/05_safety_quality.md`
- 用户使用说明：`docs/06_user_guide.md`
- Windows 打包说明：`docs/07_packaging.md`

## 开发原则

1. 第一版以“能稳定跑通完整流程”为最高优先级。
2. 界面保持全中文、简洁、清晰，主色调为黑色。
3. 所有模型调用均通过用户填写的 API Key，不在代码中硬编码密钥。
4. 资产识别必须调用大语言模型完成，不使用本地规则冒充模型识别。
5. 提取结果必须允许用户手动编辑、删除、新增。
6. 生成失败必须保留失败记录，并提示具体失败资产。
7. 本地项目必须可保存、可重新打开，避免用户工作丢失。
8. 每个开发阶段都要进行最小可行验证，再进入下一阶段。

## 当前推荐技术路线

- 开发语言：Python
- 桌面 UI：PySide6
- 本地保存：JSON 项目文件 + 图片文件夹
- 文档导入：TXT 与 DOCX
- 图片格式：PNG
- 语言模型：geeknow.top `default` 分组的 `gpt-5`
- 生图模型：geeknow.top `default` 分组的 `gpt-image-2`
