# 小说资产提取与图片生成工具

这是一个 Windows 桌面软件项目。第一版目标是跑通：

1. 输入或导入约 1 万字小说。
2. 调用大语言模型提取人物、场景、道具。
3. 用户编辑资产。
4. 根据全局风格生成 PNG 图片。
5. 保存并重新打开本地项目。

开发标准见 `CLAUDE.md` 与 `docs/`。

## 运行方式

推荐双击：

```text
打开软件.vbs
```

备用入口：

```text
Start Novel Asset Generator.bat
```

开发运行方式：

```powershell
pip install -r requirements.txt
python src/main.py
```

如果本机尚未安装 Python，需要先安装 Python 3.11 或更新版本。

详细使用说明见 `docs/06_user_guide.md`。

## 打包

打包说明见 `docs/07_packaging.md`。
