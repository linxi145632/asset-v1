# Windows 打包说明

第一版可以使用 PyInstaller 打包成 `.exe`。

## 打包命令

在项目根目录打开 PowerShell，运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

打包完成后，程序位置：

```text
dist\NovelAssetGenerator\NovelAssetGenerator.exe
```

当前已成功生成该 exe，并完成启动验证。

## 注意事项

- 打包前需要保证 `.venv` 已经存在。
- 脚本会自动检查并安装 `pyinstaller`。
- 打包出的程序仍然需要用户在软件内填写 `geeknow.top` API Key。
- API Key 保存在运行电脑的本机配置中，不会打包到程序里。
- 如果要发给别人测试，建议发送整个 `dist\NovelAssetGenerator` 文件夹。

## 后续可优化

- 增加安装包。
- 增加自动更新。
- 增加更细的错误日志导出。

## 发布压缩包

运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\package_release.ps1
```

输出：

```text
release\NovelAssetGenerator.zip
```

发送给别人测试时，可以发送这个 zip。

当前已成功生成：

```text
release\NovelAssetGenerator.zip
```

压缩包内包含带应用图标的 `NovelAssetGenerator.exe` 和基础说明文件。
