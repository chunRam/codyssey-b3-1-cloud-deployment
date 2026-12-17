"""Draw the network plan on macOS with Pillow and Apple SD Gothic Neo."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

image = Image.new("RGB", (1800, 1020), "#f8fafc")
d = ImageDraw.Draw(image)
ink, muted, teal, blue = "#122e45", "#425d72", "#007967", "#265ca5"
white = "#ffffff"


def label(x, y, s, size=28, color=ink, bold=False, align="lm"):
    font = ImageFont.truetype(
        "/System/Library/Fonts/AppleSDGothicNeo.ttc", size, index=6 if bold else 2
    )
    d.text((x, y), s, font=font, fill=color, anchor=align)


def box(x, y, r, b, bg=white, line="#b2c9d9"):
    d.rounded_rectangle((x, y, r, b), 24, bg, line, 3)


def arrow(x, r, y, c=teal):
    d.line((x, y, r - 12, y), c, 6)
    d.polygon([(r, y), (r - 19, y - 12), (r - 19, y + 12)], c)


d.rectangle((0, 0, 1800, 170), ink)
label(60, 52, "B3-1    /    AWS    •    ap-northeast-2    서울", 27, "#74e0c3", True)
label(60, 114, "외부에서 EC2의 웹 서버까지", 54, white, True)
label(1734, 105, "설계도   /   검증 방식 B", 32, white, True, "rm")
box(390, 218, 1740, 828, "#eff5fd", blue)
label(432, 273, "VPC    10.0.0.0/16", 36, blue, True)
box(695, 323, 1694, 772, "#e0f5ee", teal)
label(735, 379, "Public Subnet    10.0.1.0/24", 35, teal, True)
box(58, 435, 305, 610)
label(181, 483, "외부 사용자", 34, ink, True, "mm")
label(181, 556, "GET /health", 29, teal, True, "mm")
box(405, 435, 648, 610)
label(526, 485, "Internet", 33, ink, True, "mm")
label(526, 526, "Gateway", 33, ink, True, "mm")
label(526, 575, "IGW", 25, blue, True, "mm")
box(751, 435, 1145, 610)
label(948, 477, "Security Group", 34, ink, True, "mm")
label(948, 532, "HTTP 80    0.0.0.0/0", 28, teal, True, "mm")
label(948, 576, "SSH 22    개인 IP/32", 27, muted, False, "mm")
box(1244, 435, 1643, 727, ink, ink)
label(1444, 480, "EC2    t3.micro", 36, white, True, "mm")
label(1444, 530, "자동 할당 공인 IPv4", 27, "#c0d6ea", False, "mm")
d.line((1280, 565, 1607, 565), "#52748a", 2)
label(1444, 610, "Docker    80 → 8080", 31, white, True, "mm")
label(1444, 668, "Nginx    200 OK", 34, "#74e0c3", True, "mm")
for start, end in [(305, 405), (648, 751), (1145, 1244)]:
    arrow(start, end, 520)
label(948, 666, "연결된 Route Table", 29, blue, True, "mm")
label(948, 710, "0.0.0.0/0  →  IGW", 32, blue, True, "mm")
d.line([(766, 704), (525, 704), (525, 635)], blue, 5)
d.polygon([(525, 616), (514, 637), (536, 637)], blue)
label(640, 675, "기본 경로", 24, blue, True, "mm")
label(62, 896, "요청", 31, teal, True)
label(165, 896, "공인 IPv4의 TCP 80 → 컨테이너 8080 → /health 응답 본문 OK", 31)
label(62, 959, "송신", 31, blue, True)
label(
    165,
    959,
    "신규 연결은 HTTPS 443만 허용합니다. 허용된 요청의 응답은 보안 그룹이 자동으로 통과시킵니다.",
    29,
)
image.save(Path(__file__).resolve().parents[1] / "docs/architecture.png")
