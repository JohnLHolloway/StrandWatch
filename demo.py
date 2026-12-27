"""A repeatable synthetic camera; no external assets, network or printer."""
import math
from PIL import Image, ImageDraw


def frame(tick):
    image = Image.new('RGB', (800, 450), '#d1d4d1')
    draw = ImageDraw.Draw(image)
    for y in range(450):
        tone = 190 + y // 16 + int(5 * math.sin(tick / 13))
        draw.line((0, y, 799, y), fill=(tone, tone + 5, tone + 4))
    for x in (60, 740):
        draw.rounded_rectangle((x - 21, -20, x + 21, 480), radius=8, fill='#626f76')
        draw.rectangle((x - 8, 0, x + 8, 450), fill='#303a43')
        for y in (43, 407):
            draw.ellipse((x-7, y-7, x+7, y+7), fill='#a6b2b5')
    tip = max(0, (tick % 88 - 40) * 14)
    offset = round(4 * math.sin(tick / 7))
    if tip < 450:
        start = round(400 + (tip - 225) / 9) + offset
        draw.line((start, tip, 425 + offset, 450), fill='#163975', width=10)
        draw.line((start - 2, tip, 423 + offset, 450), fill='#2362ac', width=3)
    draw.text((96, 24), f'SYNTHETIC  /  {tick:06}', fill='#455158')
    return image
