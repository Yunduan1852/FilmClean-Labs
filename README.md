# FilmClean Labs

从 FilmClean 中拆出的可复用工具：**LCP 镜头配置解析、Core Image RAW 桥、TIFF 局部写入，以及构建/合规检查工具**。

这个仓库是 FilmClean 的外围工具集合，**不包含**灰尘检测、误检保护、修复算法、模型权重、桌面界面、授权服务或发布签名密钥。自研核心仍在 FilmClean 产品中维护；这里开放的是可以独立使用、测试和复用的工程组件。

许可证：[Apache-2.0](LICENSE)。第三方组件的许可和来源见 [NOTICE](NOTICE)。

## 包含什么

| 模块 | 作用 | 运行要求 |
| --- | --- | --- |
| `filmclean_labs.lcp` | 读取本机 Adobe Camera Raw `.lcp` 配置，按机身/镜头/焦距/光圈/对焦距离匹配，对 RGB16 图像做径向畸变和暗角校正；不写入配置目录 | NumPy；应用畸变时需要 OpenCV |
| `filmclean_labs.raw` | 通过 [Core Image](native/rawbridge.m) 读取 RAW 元数据并解码为 16 位 RGB，支持 sRGB 和 ROMM RGB 输出，并提供 ROMM RGB ICC 配置 | macOS 15+，Xcode Command Line Tools |
| `filmclean_labs.tiff` | 只重写被修改行覆盖的 TIFF strip，保留经典 TIFF 的目录、标签和 EXIF；支持 8 位、单平面、交错、未压缩/ZIP/LZW/PackBits 条带布局 | NumPy、Pillow |
| `filmclean_labs.cv2audit` | 检查 cv2 或打包目录中是否残留 FFmpeg 库、`--enable-gpl`/GPL 标记；可把干净的 cv2 覆盖进暂存的 macOS App | 标准库 |
| [tools/build_opencv_macos_noffmpeg.sh](tools/build_opencv_macos_noffmpeg.sh) | 从固定 SHA-256 的 OpenCV 5.0.0 源码构建无 FFmpeg、无 videoio/highgui 的 macOS arm64 包 | macOS arm64、Python 3.14、CMake、Ninja |

这些模块都是 FilmClean 自研的外围工程代码，经过拆分、去除产品内部依赖后开放。它们不是产品质量的主要来源——主体价值在 FilmClean 的检测、复核、修复和 RAW 工作流中。

## 安装与测试

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
PYTHONPATH=src python -m unittest discover -s tests -v
```

只需要某个模块时可安装对应 extra：

```sh
pip install -e '.[lcp]'    # OpenCV
pip install -e '.[tiff]'   # Pillow
```

## 用法

### LCP 匹配与校正

```python
import numpy as np
from filmclean_labs import lcp

# 额外的配置目录（可用 os.pathsep 分隔多个）；系统 Adobe 目录也会被搜索
# export FILMCLEAN_LCP_DIRS=/path/to/LensProfiles

meta = {
    "make": "SONY",
    "body": "ILCE-7M4",
    "lens": "105mm F2.8 DG DN MACRO | Art 020",
    "focal": 105,
    "equiv": 105,
    "aperture": 5.6,
    "distance": 0.3,
    "orientation": 1,
}
model = lcp.match(meta, distance="auto", distortion=100, vignette=100)
if model is not None:
    corrected = lcp.apply(rgb16, model)  # HxWx3 uint16 -> HxWx3 uint16
```

`rgb16` 是 sRGB 编码的 16 位 RGB 数据；`apply()` 返回新数组，不改输入。畸变校正需要 OpenCV，可在安装后 `pip install -e '.[lcp]'`。LCP 只处理透视模型的径向畸变和暗角，不处理鱼眼或切向畸变；没有匹配到唯一兼容配置时返回 `None`，调用方应回退到解码器自带校正。

### TIFF 局部写入

```python
from pathlib import Path
import numpy as np
from filmclean_labs import tiff

edited = image.copy()                 # HxW 或 HxWx3 的 uint8 数组
mask = np.zeros(image.shape[0], bool) # 只把修改过的行设为 True
destination = Path("frame_clean.tif")
with destination.open("wb") as stream:
    tiff.write8(stream, Path("frame.tif"), edited, mask)
tiff.verify(Path("frame.tif"), destination)
```

`write8` 会复制原 TIFF 目录和元数据，只替换受影响的条带。它不支持 BigTIFF、多平面/分块布局或非 8 位样本；遇到不确定的布局会抛 `ValueError`，不会冒险破坏元数据。

### macOS RAW 桥

```sh
bash native/build_rawbridge.sh                 # 生成 native/build/libFCRaw.dylib
```

```python
from filmclean_labs import raw

info = raw.metadata("frame.ARW")
rgb16 = raw.read_rgb16("frame.ARW", preview=True)
icc = raw.romm_profile()  # 仅 wide=True 时需要
```

可用 `FILMCLEAN_RAWBRIDGE=/path/to/libFCRaw.dylib` 指定库路径。`FCRawRead` 关闭了 Core Image 的锐化、降噪和局部色调映射，输出上限为 2.1 亿像素；只用于本地文件。

### 检查/替换含 GPL FFmpeg 的 OpenCV

```sh
# 先构建干净版本（耗时较长）
FC_PYTHON=/path/to/python3.14 bash tools/build_opencv_macos_noffmpeg.sh

PYTHONPATH=src python -m filmclean_labs.cv2audit check \
  --cv2 vendor/opencv-5.0.0-macos-arm64-noffmpeg/cv2
```

对暂存的 macOS App 副本（不要直接对正在使用的 App）：

```sh
PYTHONPATH=src python -m filmclean_labs.cv2audit overlay \
  --app /tmp/Staged.app \
  --cv2 vendor/opencv-5.0.0-macos-arm64-noffmpeg/cv2
```

macOS 上 PyPI 的 OpenCV wheel 可能携带以 `--enable-gpl` 构建的 FFmpeg。这个检查是工程合规辅助，不是法律意见；是否分发、如何履行第三方许可义务请结合自己的产品判断。

## 不在本仓库的内容

- FilmClean 的灰尘/细毛检测、误检抑制、修复、颗粒保留、批处理和 RAW 导出算法；
- FilmClean 桌面界面、授权客户端、更新器、服务端、支付/激活逻辑；
- film-dust V5/V6 权重、Core ML/ONNX 模型、训练数据、第三方预编译二进制；
- 用户照片、客片、私钥、管理员令牌或任何生产配置。

上游模型与第三方许可见 FilmClean 主仓库的 [第三方许可说明](https://github.com/Yunduan1852/FilmClean/blob/main/THIRD_PARTY_LICENSES.md)。本仓库不重新分发这些模型。

## 参与

欢迎提交 Issue 和 Pull Request，见 [CONTRIBUTING.md](CONTRIBUTING.md)。请先只提交本仓库范围内的工具代码、测试和文档；不要在 Issue 里上传未经授权的照片或真实 RAW 文件。安全问题请按 [SECURITY.md](SECURITY.md) 私下报告。

本项目采用 Apache-2.0；第三方依赖保留各自许可。提交贡献即表示你同意按 Apache-2.0（如适用，含专利许可）授权你的贡献。
