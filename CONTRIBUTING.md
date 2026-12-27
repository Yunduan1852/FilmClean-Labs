# 参与贡献

感谢你改进 FilmClean Labs。

## 提交前

1. 先搜索已有 Issue，避免重复；功能建议请说明使用场景和期望的输入/输出。
2. 一个 Pull Request 只做一件事，附上测试或复现步骤。
3. 本地运行：

   ```sh
   PYTHONPATH=src python -m unittest discover -s tests -v
   bash -n tools/build_opencv_macos_noffmpeg.sh
   bash -n native/build_rawbridge.sh
   ```

4. 提交信息建议使用命令式短句；持续集成会运行 Python 测试和 macOS RAW 桥构建。

## 范围

本仓库只接受通用工具、测试、构建/合规脚本和文档。**不要提交**：

- FilmClean 的检测、修复、模型权重或产品内部代码；
- 真实客片、未授权照片、个人 LCP 配置、密钥、令牌、管理员数据；
- 从网络下载的二进制包或第三方源码（构建脚本在本地下载并校验）。

新依赖需要与 Apache-2.0 兼容，并在 `pyproject.toml` 中声明版本和用途。

## 开发者贡献许可

本项目使用 Apache-2.0。请用 `git commit -s` 添加 Signed-off-by（Developer
Certificate of Origin），确认你拥有提交内容的权利并同意按 Apache-2.0 授权。
如果你代表雇主贡献，请确认你已有相应授权。

## 行为与安全问题

请遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。安全漏洞不要公开提 Issue，按
[SECURITY.md](SECURITY.md) 私下报告。
