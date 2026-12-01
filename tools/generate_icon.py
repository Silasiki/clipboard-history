"""生成应用图标 assets/icon.png 与 assets/icon.ico（淡粉渐变圆角方块 + 白色剪贴板）。

重新生成：python tools/generate_icon.py
"""

import os

from PIL import Image, ImageDraw

SIZE = 512
TOP = (248, 187, 208)      # 淡粉 #F8BBD0
BOTTOM = (236, 64, 122)    # 深粉 #EC407A
WHITE = (255, 255, 255, 255)
LINE = (236, 64, 122, 115)  # 内容线条：深粉半透明

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE_DIR, "assets")
os.makedirs(ASSETS, exist_ok=True)


def main():
    # 1. 渐变背景
    base = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    for y in range(SIZE):
        t = y / (SIZE - 1)
        r = int(TOP[0] + (BOTTOM[0] - TOP[0]) * t)
        g = int(TOP[1] + (BOTTOM[1] - TOP[1]) * t)
        b = int(TOP[2] + (BOTTOM[2] - TOP[2]) * t)
        d.line([(0, y), (SIZE, y)], fill=(r, g, b, 255))

    # 2. 圆角方块遮罩
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([32, 32, SIZE - 32, SIZE - 32], radius=108, fill=255)

    icon = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    icon.paste(base, (0, 0), mask)

    d = ImageDraw.Draw(icon)
    # 3. 剪贴板：夹子 + 主体
    d.rounded_rectangle([210, 138, 302, 196], radius=16, fill=WHITE)   # 夹子
    d.rounded_rectangle([162, 180, 350, 438], radius=26, fill=WHITE)   # 板身

    # 4. 内容线条（长短不一，形似文字）
    d.rounded_rectangle([198, 230, 314, 250], radius=10, fill=LINE)
    d.rounded_rectangle([198, 266, 314, 286], radius=10, fill=LINE)
    d.rounded_rectangle([198, 302, 266, 322], radius=10, fill=LINE)

    icon.save(os.path.join(ASSETS, "icon.png"))
    icon.save(
        os.path.join(ASSETS, "icon.ico"),
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("已生成:", os.path.join(ASSETS, "icon.png"), "与 icon.ico")


if __name__ == "__main__":
    main()
