import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "examples" / "image-question"


def polygon(sides, cx, cy, radius):
    return [
        (cx + radius * math.cos(-math.pi / 2 + index * 2 * math.pi / sides),
         cy + radius * math.sin(-math.pi / 2 + index * 2 * math.pi / sides))
        for index in range(sides)
    ]


def inside(x, y, points):
    hit = False
    previous = points[-1]
    for current in points:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
        previous = current
    return hit


def edge_distance(x, y, points):
    distances = []
    previous = points[-1]
    for current in points:
        x1, y1 = previous
        x2, y2 = current
        dx, dy = x2 - x1, y2 - y1
        ratio = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        distances.append(math.hypot(x - x1 - ratio * dx, y - y1 - ratio * dy))
        previous = current
    return min(distances)


def draw_shapes(shapes):
    width = 160 * len(shapes)
    height = 180
    pixels = [[(255, 255, 255) for _ in range(width)] for _ in range(height)]
    for index, sides in enumerate(shapes):
        points = polygon(sides, 80 + index * 160, 90, 58)
        for y in range(height):
            for x in range(index * 160, (index + 1) * 160):
                if inside(x, y, points):
                    pixels[y][x] = (220, 238, 248)
                if edge_distance(x, y, points) < 2:
                    pixels[y][x] = (35, 67, 86)
    return width, height, pixels


def write_png(path, width, height, pixels):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"".join(bytes(pixel) for pixel in row) for row in pixels)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main():
    images = OUTPUT / "images"
    write_png(images / "stem.png", *draw_shapes([3, 4, 5]))
    for name, sides in (("option-a", 6), ("option-b", 60), ("option-c", 3), ("option-d", 4)):
        write_png(images / f"{name}.png", *draw_shapes([sides]))
    question = """## original-graphic-sequence-001
题干: 【原创图形推理模拟题】观察题干图形的边数变化，下一项应选择哪一项？
![三角形、四边形、五边形组成的图形序列](images/stem.png)
A. ![六边形](images/option-a.png)
B. ![圆形](images/option-b.png)
C. ![三角形](images/option-c.png)
D. ![四边形](images/option-d.png)
答案: A
解析: 题干图形的边数依次为 3、4、5，下一项应为 6 条边，因此选择 A。图形由本项目脚本原创生成，仅用于软件功能验证。
![解析中的六边形](images/option-a.png)
考试: national
题型: single
答案性质: ai
答案版本: 1
知识点: xingce.judgment.graphic
主考点: xingce.judgment.graphic
真实性: simulated
难度: 1
年份: 2026
地区: 全国
许可: CC-BY-4.0
"""
    (OUTPUT / "question.md").write_text(question, encoding="utf-8")
    print(OUTPUT)


if __name__ == "__main__":
    main()
