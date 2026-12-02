# -*- coding: utf-8 -*-
"""沙雕动画 · 通用部位库生成器（纯手搓 SVG，零模型）
对齐朱大镖画风：古风女性（发髻/头饰/粉紫渐变裙/绣花鞋）+ 通用 Q 版部位变体。
坐标系：512x640 舞台，锚点对齐现有 rig（head 256,160 / body 256,215 / arm 196,316,215 / leg 226,286,400）。
输出：frontend/public/shadiao-assets/parts/<slot>/<slot>_<variant>_<seq>.svg
"""
import os

OUT = r"D:\AI\manju_agent\frontend\public\shadiao-assets\parts"

SKIN = "#ffe8d6"      # 女肤色
SKIN2 = "#f7e8d2"     # 通用肤色
STROKE = "#111111"
LW = 6

def svg(gid, inner):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 640" width="512" height="640">\n'
            f'<g id="{gid}">\n{inner}\n</g>\n</svg>\n')

def save(slot, name, content):
    d = os.path.join(OUT, slot)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{name}.svg")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return p

# ================= HEAD（脸部+五官，Q版女性/男性/熊猫头/火柴人） =================
def head_female(eye=20, mouth="smile", blush=True, brow=0):
    # Q版古风女脸：大眼(深棕+白色高光+下睫毛)+弯眉+小嘴+腮红；头发全在 hair 层
    ey = 128 + brow
    eyes = (f'<ellipse cx="220" cy="{ey}" rx="15" ry="{eye}" fill="#3a2418"/>'
            f'<circle cx="216" cy="{ey-6}" r="5.5" fill="#fff"/>'
            f'<ellipse cx="292" cy="{ey}" rx="15" ry="{eye}" fill="#3a2418"/>'
            f'<circle cx="288" cy="{ey-6}" r="5.5" fill="#fff"/>'
            f'<path d="M212 {ey+18} l-4 8 M216 {ey+20} l-2 8 M284 {ey+18} l4 8 M288 {ey+20} l2 8" stroke="#8a5a3a" stroke-width="3.5" stroke-linecap="round"/>')
    brow_el = (f'<path d="M204 {ey-26} q18 -12 34 -2" stroke="#8a5a3a" stroke-width="4.5" fill="none" stroke-linecap="round"/>'
               f'<path d="M276 {ey-26} q18 -12 34 -2" stroke="#8a5a3a" stroke-width="4.5" fill="none" stroke-linecap="round"/>')
    mouth = {'smile': '<path d="M240 162 q16 10 32 0" stroke="#8a4432" stroke-width="5" fill="none" stroke-linecap="round"/>',
             'open': '<path d="M238 156 q17 26 34 0 Z" fill="#a44" stroke="#3a2418" stroke-width="4"/>',
             'flat': '<path d="M240 164 q16 2 32 0" stroke="#8a4432" stroke-width="5" fill="none" stroke-linecap="round"/>',
             'sad': '<path d="M240 170 q16 -10 32 0" stroke="#8a4432" stroke-width="5" fill="none" stroke-linecap="round"/>'}[mouth]
    bl = ('<ellipse cx="196" cy="150" rx="14" ry="8" fill="#ff9db4" opacity="0.8"/>'
          '<ellipse cx="316" cy="150" rx="14" ry="8" fill="#ff9db4" opacity="0.8"/>') if blush else ''
    return svg('head', f'''
<ellipse cx="256" cy="116" rx="82" ry="92" fill="#ffe3cd" stroke="#3a2418" stroke-width="6"/>
{eyes}
{brow_el}
{mouth}
{bl}
''')
def head_male():
    return svg('head', f'''
<ellipse cx="256" cy="112" rx="76" ry="86" fill="{SKIN2}" stroke="{STROKE}" stroke-width="{LW}"/>
<path d="M192 88 Q200 30 256 28 Q312 30 320 88 Q272 60 192 88 Z" fill="#222" stroke="{STROKE}" stroke-width="5"/>
<circle cx="224" cy="112" r="9" fill="#111"/><circle cx="288" cy="112" r="9" fill="#111"/>
<path d="M224 146 q32 16 64 0" stroke="#111" stroke-width="6" fill="none" stroke-linecap="round"/>
''')

def head_panda():
    # 熊猫头（表情包风：白脸黑耳黑眼圈）
    return svg('head', f'''
<ellipse cx="256" cy="116" rx="80" ry="84" fill="#fff" stroke="{STROKE}" stroke-width="{LW}"/>
<circle cx="196" cy="74" r="26" fill="#222" stroke="{STROKE}" stroke-width="5"/>
<circle cx="316" cy="74" r="26" fill="#222" stroke="{STROKE}" stroke-width="5"/>
<ellipse cx="222" cy="120" rx="16" ry="20" fill="#222"/>
<ellipse cx="290" cy="120" rx="16" ry="20" fill="#222"/>
<circle cx="226" cy="124" r="7" fill="#fff"/><circle cx="294" cy="124" r="7" fill="#fff"/>
<path d="M222 168 q34 16 68 0" stroke="#222" stroke-width="7" fill="none" stroke-linecap="round"/>
''')

def head_stick():
    return svg('head', f'''
<circle cx="256" cy="120" r="52" fill="none" stroke="{STROKE}" stroke-width="{LW}"/>
<circle cx="240" cy="114" r="7" fill="{STROKE}"/><circle cx="272" cy="114" r="7" fill="{STROKE}"/>
<path d="M242 146 q14 10 28 0" stroke="{STROKE}" stroke-width="5" fill="none"/>
''')

# ================= BODY（古风裙/校服/铠甲/火柴人） =================
def body_gufeng(color_top="#f6a6c9", color_bot="#b28cf0", skirt=1.0):
    # Q版圆润上身：椭圆躯干 + 白色V领 + 胸饰 + 红腰带（裙摆由 coat 层提供）
    return svg('body', f'''
<ellipse cx="256" cy="252" rx="62" ry="56" fill="{color_top}" stroke="#3a2418" stroke-width="6"/>
<path d="M226 212 L256 248 L286 212 L274 210 L256 226 L238 210 Z" fill="#fff8f0" stroke="#3a2418" stroke-width="4" stroke-linejoin="round"/>
<circle cx="256" cy="262" r="12" fill="#ffe066" stroke="#3a2418" stroke-width="4"/>
<circle cx="256" cy="262" r="5" fill="#e84c6a"/>
<rect x="198" y="290" width="116" height="16" rx="8" fill="#e8d5b7" stroke="#3a2418" stroke-width="4"/>
<rect x="238" y="290" width="36" height="16" rx="8" fill="#e84c6a" stroke="#3a2418" stroke-width="3"/>
<path d="M256 306 L252 322 M256 306 L260 322" stroke="#e84c6a" stroke-width="5" stroke-linecap="round"/>
''')
def body_school():
    return svg('body', f'''
<ellipse cx="256" cy="296" rx="70" ry="84" fill="{SKIN2}" stroke="{STROKE}" stroke-width="{LW}"/>
<path d="M192 276 Q256 298 320 276 L336 386 Q256 414 176 386 Z" fill="#4a90d9" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M256 296 L256 420" stroke="{STROKE}" stroke-width="5"/>
<path d="M224 278 L224 366 M288 278 L288 366" stroke="{STROKE}" stroke-width="4"/>
''')

def body_armor():
    return svg('body', f'''
<path d="M196 212 Q256 182 316 212 L334 320 Q256 346 178 320 Z" fill="#f0c040" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M178 320 Q256 352 334 320 L376 500 Q256 566 136 500 Z" fill="#c8a038" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M178 320 Q256 350 334 320 L334 350 Q256 382 178 350 Z" fill="#2b3a67" stroke="{STROKE}" stroke-width="4"/>
<circle cx="256" cy="282" r="14" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<rect x="196" y="290" width="120" height="12" rx="6" fill="#2b3a67" stroke="{STROKE}" stroke-width="4"/>
''')

def body_stick():
    return svg('body', f'''
<path d="M256 160 L256 430" stroke="{STROKE}" stroke-width="12" stroke-linecap="round"/>
<circle cx="256" cy="215" r="16" fill="none" stroke="{STROKE}" stroke-width="6"/>
''')

# ================= ARMS（广袖/现代袖/火柴人臂） =================
def arm_l_gufeng():
    return svg('arm_l', f'''
<path d="M196 215 Q150 262 162 360 Q170 430 218 434 Q244 432 240 372 Q232 286 210 226 Z" fill="#f6a6c9" stroke="#3a2418" stroke-width="6" stroke-linejoin="round"/>
<path d="M162 360 Q172 414 210 424 Q234 422 230 378 Z" fill="#e88fb5" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<path d="M176 420 Q196 440 222 434 L212 424 Q194 430 182 416 Z" fill="#ffe3cd" stroke="#3a2418" stroke-width="4" stroke-linejoin="round"/>
''')
def arm_r_gufeng():
    return svg('arm_r', f'''
<path d="M316 215 Q362 262 350 360 Q342 430 294 434 Q268 432 272 372 Q280 286 302 226 Z" fill="#f6a6c9" stroke="#3a2418" stroke-width="6" stroke-linejoin="round"/>
<path d="M350 360 Q340 414 302 424 Q278 422 282 378 Z" fill="#e88fb5" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<path d="M336 420 Q316 440 290 434 L300 424 Q318 430 330 416 Z" fill="#ffe3cd" stroke="#3a2418" stroke-width="4" stroke-linejoin="round"/>
''')
def arm_l_modern():
    return svg('arm_l', f'''
<path d="M196 218 Q164 262 166 330 Q168 388 200 402 L214 396 Q188 356 190 300 Q192 252 208 226 Z" fill="#4a90d9" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<circle cx="204" cy="404" r="16" fill="{SKIN2}" stroke="{STROKE}" stroke-width="5"/>
''')

def arm_r_modern():
    return svg('arm_r', f'''
<path d="M316 218 Q348 262 346 330 Q344 388 312 402 L298 396 Q324 356 322 300 Q320 252 304 226 Z" fill="#4a90d9" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<circle cx="308" cy="404" r="16" fill="{SKIN2}" stroke="{STROKE}" stroke-width="5"/>
''')

def arm_l_stick():
    return svg('arm_l', f'''
<path d="M256 215 L168 330 L196 396" stroke="{STROKE}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
<circle cx="196" cy="400" r="12" fill="none" stroke="{STROKE}" stroke-width="6"/>
''')

def arm_r_stick():
    return svg('arm_r', f'''
<path d="M256 215 L344 330 L316 396" stroke="{STROKE}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
<circle cx="316" cy="400" r="12" fill="none" stroke="{STROKE}" stroke-width="6"/>
''')

# ================= LEGS（古风腿+绣花鞋/裤腿+鞋/火柴人腿） =================
def leg_l_gufeng(shoe="#e84c6a"):
    return svg('leg_l', f'''
<path d="M222 420 Q210 480 208 540 Q216 566 240 560 L248 420 Z" fill="#ffe3cd" stroke="#3a2418" stroke-width="6" stroke-linejoin="round"/>
''')
def leg_r_gufeng(shoe="#e84c6a"):
    return svg('leg_r', f'''
<path d="M290 420 Q302 480 304 540 Q296 566 272 560 L264 420 Z" fill="#ffe3cd" stroke="#3a2418" stroke-width="6" stroke-linejoin="round"/>
''')
def leg_l_modern():
    return svg('leg_l', f'''
<path d="M228 398 L218 540 Q228 560 238 540 L248 398 Z" fill="#4a5a8a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M212 532 Q216 566 244 562 Q250 552 240 544 Q222 540 212 532 Z" fill="#fff" stroke="{STROKE}" stroke-width="5"/>
''')

def leg_r_modern():
    return svg('leg_r', f'''
<path d="M284 398 L274 540 Q284 560 294 540 L304 398 Z" fill="#4a5a8a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M268 532 Q272 566 300 562 Q306 552 296 544 Q278 540 268 532 Z" fill="#fff" stroke="{STROKE}" stroke-width="5"/>
''')

def leg_l_stick():
    return svg('leg_l', f'''
<path d="M256 430 L214 540 L214 576" stroke="{STROKE}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
''')

def leg_r_stick():
    return svg('leg_r', f'''
<path d="M256 430 L298 540 L298 576" stroke="{STROKE}" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
''')

# ================= HAIR（发型变体，画在 head 上方，含后发+前发轮廓） =================
def hair_base(hair_fill="#3a2a1a", back="hair"):
    # 通用后发：覆盖头顶至肩
    return (f'<path d="M196 84 Q200 26 256 24 Q312 26 316 84 Q300 130 256 132 Q212 130 196 84 Z" '
            f'fill="{hair_fill}" stroke="{STROKE}" stroke-width="4"/>')

def hair_bun():
    # 古风发髻：三片前刘海 + 圆润顶髻(发丝线) + 两侧后发披肩
    return svg('hair', f'''
<path d="M196 88 Q200 30 256 28 Q312 30 316 88 Q302 128 256 130 Q210 128 196 88 Z" fill="#6b4a2f" stroke="#3a2418" stroke-width="5"/>
<path d="M206 74 q10 -14 22 -6 M286 74 q-10 -14 -22 -6" stroke="#8a5a3a" stroke-width="4" fill="none" stroke-linecap="round"/>
<circle cx="256" cy="44" r="36" fill="#6b4a2f" stroke="#3a2418" stroke-width="5"/>
<path d="M240 26 q16 -10 32 0 M244 36 q12 -8 24 0 M242 52 q14 -6 28 0" stroke="#8a5a3a" stroke-width="4" fill="none" stroke-linecap="round"/>
<path d="M192 84 Q178 130 186 176 Q190 196 206 196 L208 176 Q198 128 204 92 Z" fill="#6b4a2f" stroke="#3a2418" stroke-width="4"/>
<path d="M320 84 Q334 130 326 176 Q322 196 306 196 L304 176 Q314 128 308 92 Z" fill="#6b4a2f" stroke="#3a2418" stroke-width="4"/>
''')
def hair_double_bun():
    return svg('hair', hair_base() + f'''
<circle cx="204" cy="64" r="26" fill="#3a2a1a" stroke="{STROKE}" stroke-width="5"/>
<circle cx="308" cy="64" r="26" fill="#3a2a1a" stroke="{STROKE}" stroke-width="5"/>
<circle cx="196" cy="56" r="9" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<circle cx="316" cy="56" r="9" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_long():
    return svg('hair', hair_base() + f'''
<path d="M200 96 Q182 200 190 300 Q198 320 214 320 L216 300 Q206 200 214 110 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<path d="M312 96 Q330 200 322 300 Q314 320 298 320 L296 300 Q306 200 298 110 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_twintail():
    return svg('hair', hair_base() + f'''
<path d="M198 100 Q170 180 178 280 Q150 340 150 380 Q162 380 166 340 Q190 270 200 120 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<path d="M314 100 Q342 180 334 280 Q362 340 362 380 Q350 380 346 340 Q322 270 312 120 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<circle cx="206" cy="98" r="10" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<circle cx="306" cy="98" r="10" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_short():
    return svg('hair', hair_base() + f'''
<path d="M192 110 Q188 160 206 172 Q206 140 214 116 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<path d="M320 110 Q324 160 306 172 Q306 140 298 116 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_pigtail_side():
    return svg('hair', hair_base() + f'''
<path d="M206 92 Q176 150 184 220 Q176 270 162 286 Q174 288 182 260 Q198 180 212 100 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<path d="M306 92 Q336 150 328 220 Q336 270 350 286 Q338 288 330 260 Q314 180 300 100 Z" fill="#3a2a1a" stroke="{STROKE}" stroke-width="4"/>
<circle cx="200" cy="96" r="9" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<circle cx="312" cy="96" r="9" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_wavy():
    return svg('hair', hair_base(hair_fill="#8a5a3a") + f'''
<path d="M204 88 Q190 160 198 232 Q206 260 216 260 L216 232 Q206 170 214 96 Z" fill="#8a5a3a" stroke="{STROKE}" stroke-width="4"/>
<path d="M308 88 Q322 160 314 232 Q306 260 296 260 L296 232 Q306 170 298 96 Z" fill="#8a5a3a" stroke="{STROKE}" stroke-width="4"/>
''')

def hair_bald():
    return svg('hair', '')

# ================= HEADWEAR（头饰/帽） =================
def hw_zan():
    # 金簪横贯发髻 + 红花 + 珠坠流苏
    return svg('headwear', f'''
<path d="M190 58 Q232 34 268 44 Q300 54 322 46" stroke="#e8c56a" stroke-width="9" stroke-linecap="round" fill="none"/>
<path d="M322 46 L336 26 L338 48 Z" fill="#e8c56a" stroke="#3a2418" stroke-width="3"/>
<circle cx="332" cy="52" r="11" fill="#e84c6a" stroke="#3a2418" stroke-width="4"/>
<circle cx="332" cy="52" r="5" fill="#ffe066" stroke="#3a2418" stroke-width="2"/>
<path d="M256 44 L256 84 M264 46 L268 86" stroke="#e8c56a" stroke-width="3.5" stroke-linecap="round"/>
<circle cx="256" cy="90" r="5" fill="#e84c6a" stroke="#3a2418" stroke-width="2.5"/>
<circle cx="268" cy="92" r="4" fill="#ff9db4" stroke="#3a2418" stroke-width="2.5"/>
''')
def hw_flower():
    return svg('headwear', f'''
<g transform="translate(256,52)">
<circle cx="-16" cy="-8" r="9" fill="#ff6b9d" stroke="{STROKE}" stroke-width="3"/>
<circle cx="16" cy="-8" r="9" fill="#ff6b9d" stroke="{STROKE}" stroke-width="3"/>
<circle cx="-8" cy="8" r="9" fill="#ff9db4" stroke="{STROKE}" stroke-width="3"/>
<circle cx="8" cy="8" r="9" fill="#ff9db4" stroke="{STROKE}" stroke-width="3"/>
<circle cx="0" cy="0" r="7" fill="#ffe066" stroke="{STROKE}" stroke-width="3"/>
</g>
''')

def hw_buyao():
    # 步摇（垂坠流苏）
    return svg('headwear', f'''
<path d="M226 60 L286 60" stroke="#e8d5b7" stroke-width="6" stroke-linecap="round"/>
<circle cx="226" cy="60" r="8" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<path d="M226 68 L224 96" stroke="#e8d5b7" stroke-width="4"/>
<circle cx="224" cy="100" r="5" fill="#e84c6a" stroke="{STROKE}" stroke-width="3"/>
<path d="M240 62 L244 86" stroke="#e8d5b7" stroke-width="4"/>
<circle cx="244" cy="90" r="5" fill="#e8d5b7" stroke="{STROKE}" stroke-width="3"/>
''')

def hw_band():
    return svg('headwear', f'''
<path d="M198 76 Q256 56 314 76 Q314 88 256 70 Q198 88 198 76 Z" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<path d="M198 76 Q256 58 314 76" stroke="#e84c6a" stroke-width="10" fill="none"/>
''')

def hw_hat():
    return svg('headwear', f'''
<ellipse cx="256" cy="62" rx="66" ry="14" fill="#c8a038" stroke="{STROKE}" stroke-width="5"/>
<path d="M216 62 Q216 20 256 16 Q296 20 296 62 Z" fill="#e8d5b7" stroke="{STROKE}" stroke-width="5"/>
<circle cx="256" cy="34" r="8" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
''')

def hw_bow():
    return svg('headwear', f'''
<path d="M238 40 Q222 30 226 46 Q222 58 240 50 Z" fill="#ff6b9d" stroke="{STROKE}" stroke-width="4"/>
<path d="M274 40 Q290 30 286 46 Q290 58 272 50 Z" fill="#ff6b9d" stroke="{STROKE}" stroke-width="4"/>
<circle cx="256" cy="44" r="6" fill="#e84c6a" stroke="{STROKE}" stroke-width="3"/>
''')

# ================= COAT（上衣/裙） =================
def coat_skirt(top, bot, name):
    # 伞形渐变裙：腰 y300 伞开到大摆 y560，喇叭弧+褶皱+描边
    return svg('coat', f'''
<defs><linearGradient id="gC" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bot}"/></linearGradient></defs>
<path d="M182 302 Q256 286 330 302 L374 536 Q256 576 138 536 Z" fill="url(#gC)" stroke="#3a2418" stroke-width="6" stroke-linejoin="round"/>
<path d="M182 302 Q256 290 330 302" stroke="{bot}" stroke-width="5" fill="none"/>
<path d="M214 312 Q238 420 224 548 M298 312 Q274 420 288 548" stroke="#3a2418" stroke-width="4" opacity="0.55" fill="none"/>
<path d="M256 308 L256 556" stroke="#3a2418" stroke-width="4" opacity="0.35" fill="none"/>
''')
def coat_modern(top="#4a90d9", collar="#fff"):
    return svg('coat', f'''
<path d="M196 240 Q256 212 316 240 L336 360 Q256 390 176 360 Z" fill="{top}" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M226 240 L256 268 L286 240 L272 240 L256 252 L240 240 Z" fill="{collar}" stroke="{STROKE}" stroke-width="4"/>
''')

def coat_armor():
    return svg('coat', f'''
<path d="M196 240 Q256 210 316 240 L336 360 Q256 392 176 360 Z" fill="#f0c040" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M196 240 Q256 220 316 240 L320 250 Q256 272 192 250 Z" fill="#2b3a67" stroke="{STROKE}" stroke-width="4"/>
<circle cx="256" cy="300" r="13" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
''')

def coat_changshan():
    # 长衫（男式古风）
    return svg('coat', f'''
<path d="M196 240 Q256 210 316 240 L340 480 Q256 520 172 480 Z" fill="#5a7a5a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M226 240 L256 272 L286 240 L272 240 L256 254 L240 240 Z" fill="#e8d5b7" stroke="{STROKE}" stroke-width="4"/>
''')

# ================= PANTS（下装层） =================
def pants_skirt():
    return svg('pants', f'''
<path d="M196 396 Q256 370 316 396 L344 528 Q256 556 168 528 Z" fill="#c98fd8" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<path d="M196 396 Q256 380 316 396" stroke="#a06ab8" stroke-width="4" fill="none"/>
''')
def pants_skirt2():
    return svg('pants', f'''
<path d="M196 396 Q256 370 316 396 L348 536 Q256 562 164 536 Z" fill="#b28cf0" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<path d="M196 396 Q256 380 316 396" stroke="#8a6ad8" stroke-width="4" fill="none"/>
''')
def pants_trousers():
    return svg('pants', f'''
<path d="M230 400 L222 540 Q230 560 240 540 L250 400 Z" fill="#4a5a8a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M282 400 L274 540 Q282 560 292 540 L302 400 Z" fill="#4a5a8a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
''')

def pants_jeans():
    return svg('pants', f'''
<path d="M228 402 L220 542 Q228 562 238 542 L248 402 Z" fill="#3a5a9a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M280 402 L272 542 Q280 562 290 542 L300 402 Z" fill="#3a5a9a" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
''')

def pants_dress():
    return svg('pants', f'''
<path d="M210 396 L196 520 Q256 560 316 520 L302 396 Z" fill="#e8d5b7" stroke="{STROKE}" stroke-width="{LW}" stroke-linejoin="round"/>
<path d="M210 396 Q256 430 302 396" stroke="{STROKE}" stroke-width="5" fill="none"/>
''')

# ================= SHOES =================
def shoes_embroider(color="#e84c6a"):
    return svg('shoes', f'''
<path d="M204 542 Q196 572 220 578 Q248 580 258 566 Q252 550 238 544 Z" fill="{color}" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<path d="M308 542 Q316 572 292 578 Q264 580 254 566 Q260 550 274 544 Z" fill="{color}" stroke="#3a2418" stroke-width="5" stroke-linejoin="round"/>
<circle cx="226" cy="562" r="3.5" fill="#fff"/><circle cx="244" cy="560" r="3.5" fill="#fff"/>
<circle cx="286" cy="562" r="3.5" fill="#fff"/><circle cx="268" cy="560" r="3.5" fill="#fff"/>
<path d="M200 576 q28 4 58 0 M254 576 q28 4 58 0" stroke="#3a2418" stroke-width="3" fill="none"/>
''')
def shoes_sneaker():
    return svg('shoes', f'''
<path d="M206 542 Q212 578 246 574 Q254 560 244 550 Q222 546 206 542 Z" fill="#fff" stroke="{STROKE}" stroke-width="5"/>
<path d="M266 542 Q272 578 306 574 Q314 560 304 550 Q282 546 266 542 Z" fill="#fff" stroke="{STROKE}" stroke-width="5"/>
<path d="M206 556 q40 4 40 4 M266 556 q40 4 40 4" stroke="#4a90d9" stroke-width="6" fill="none"/>
''')

def shoes_boot():
    return svg('shoes', f'''
<path d="M206 520 Q200 578 242 576 Q254 562 244 552 Q222 534 206 520 Z" fill="#6b4a2a" stroke="{STROKE}" stroke-width="5"/>
<path d="M266 520 Q260 578 302 576 Q314 562 304 552 Q282 534 266 520 Z" fill="#6b4a2a" stroke="{STROKE}" stroke-width="5"/>
''')

# ================= ACC（配饰：扇/剑/披帛/花/包/铃铛） =================
def acc_fan():
    return svg('acc', f'''
<path d="M330 250 Q392 300 372 342 Q330 316 312 300 Z" fill="#ffd9e6" stroke="{STROKE}" stroke-width="5" stroke-linejoin="round"/>
<path d="M330 250 L372 342 M318 276 L374 336 M320 302 L362 334" stroke="{STROKE}" stroke-width="3"/>
''')

def acc_sword():
    return svg('acc', f'''
<g transform="rotate(-24 330 250)">
<path d="M340 160 L392 120 L404 132 L352 172 Z" fill="#cfd8e8" stroke="{STROKE}" stroke-width="5"/>
<path d="M392 120 L404 132" stroke="#fff" stroke-width="3"/>
<path d="M330 216 L368 180 L380 192 L342 228 Z" fill="#8a5a3a" stroke="{STROKE}" stroke-width="5"/>
<circle cx="336" cy="222" r="8" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<path d="M336 228 L332 288" stroke="#8a5a3a" stroke-width="7" stroke-linecap="round"/>
</g>
''')

def acc_scarf():
    return svg('acc', f'''
<path d="M196 300 Q150 330 140 380 Q170 368 178 336 Q188 318 206 310 Z" fill="#f6a6c9" stroke="{STROKE}" stroke-width="5" stroke-linejoin="round"/>
<path d="M140 380 Q150 396 164 390 Q152 372 146 362 Z" fill="#f6a6c9" stroke="{STROKE}" stroke-width="4"/>
''')

def acc_flower_hand():
    return svg('acc', f'''
<g transform="translate(300,380)">
<circle cx="-10" cy="-8" r="8" fill="#ff6b9d" stroke="{STROKE}" stroke-width="3"/>
<circle cx="10" cy="-8" r="8" fill="#ff6b9d" stroke="{STROKE}" stroke-width="3"/>
<circle cx="0" cy="8" r="8" fill="#ff9db4" stroke="{STROKE}" stroke-width="3"/>
<circle cx="0" cy="0" r="6" fill="#ffe066" stroke="{STROKE}" stroke-width="3"/>
</g>
''')

def acc_bag():
    return svg('acc', f'''
<path d="M300 330 Q320 322 340 330 L344 396 Q326 408 306 398 Z" fill="#e84c6a" stroke="{STROKE}" stroke-width="5" stroke-linejoin="round"/>
<path d="M304 334 Q320 320 336 334" stroke="{STROKE}" stroke-width="5" fill="none"/>
<circle cx="323" cy="352" r="6" fill="#e8d5b7" stroke="{STROKE}" stroke-width="4"/>
''')

def acc_bell():
    return svg('acc', f'''
<path d="M196 300 Q180 316 182 340 Q184 360 198 362 L204 362 Q216 362 220 344 Q224 320 212 302 Z" fill="#e8d5b7" stroke="{STROKE}" stroke-width="5" stroke-linejoin="round"/>
<circle cx="204" cy="366" r="7" fill="#e84c6a" stroke="{STROKE}" stroke-width="4"/>
<path d="M192 344 q24 10 48 0" stroke="{STROKE}" stroke-width="3" fill="none"/>
''')

# ================= FACE（面部细节层） =================
def face_blush():
    return svg('face', f'''
<ellipse cx="196" cy="150" rx="14" ry="8" fill="#ff9db4" opacity="0.8"/>
<ellipse cx="316" cy="150" rx="14" ry="8" fill="#ff9db4" opacity="0.8"/>
''')
def face_tear():
    return svg('face', f'''
<path d="M322 122 q10 16 0 26 q-2 -8 0 -14 Z" fill="#7fc4ff" stroke="#4a90d9" stroke-width="3"/>
<path d="M320 128 q2 8 0 14" stroke="#4a90d9" stroke-width="3" fill="none"/>
''')
def face_angry():
    # Q版愤怒：红色夸张皱眉（对齐新眉位 y102 上方）
    return svg('face', f'''
<path d="M196 104 q16 -24 34 -6 M316 104 q-16 -24 -34 -6" stroke="#e84c6a" stroke-width="10" stroke-linecap="round"/>
<path d="M204 92 L216 84 M308 92 L296 84" stroke="#e84c6a" stroke-width="7" stroke-linecap="round"/>
''')
def face_love():
    return svg('face', f'''
<path d="M256 168 q-18 -22 -34 -10 q-14 12 2 24 l32 20 l32 -20 q16 -12 2 -24 q-16 -12 -34 10 Z" fill="#ff6b9d" stroke="#e84c6a" stroke-width="3"/>
''')

def face_sweat():
    return svg('face', f'''
<path d="M318 122 q8 -16 0 -24 q-6 8 -4 14 q-4 2 -2 10 q4 0 6 0 Z" fill="#7fc4ff" stroke="#4a90d9" stroke-width="3"/>
''')

def face_dizzy():
    return svg('face', f'''
<g stroke="#ffb347" stroke-width="6" fill="none">
<path d="M316 108 q10 -14 20 0 q-10 14 -20 0 Z"/>
<path d="M190 130 q12 -16 24 0 q-12 16 -24 0 Z"/>
</g>
''')

# ================= 主流程 =================
BUILD = [
    # head
    ("head/head_gf_001", head_female()),
    ("head/head_gf_002", head_female(eye=20, mouth="open")),
    ("head/head_gf_003", head_female(blush=False, mouth="sad")),
    ("head/head_male_001", head_male()),
    ("head/head_panda_001", head_panda()),
    ("head/head_stick_001", head_stick()),
    # body
    ("body/body_gf_001", body_gufeng()),
    ("body/body_gf_002", body_gufeng("#a8d8f0", "#8fb8e8")),
    ("body/body_gf_003", body_gufeng("#fff", "#ffd0e0")),
    ("body/body_school_001", body_school()),
    ("body/body_armor_001", body_armor()),
    ("body/body_stick_001", body_stick()),
    # arms
    ("arm_l/arm_l_gf_001", arm_l_gufeng()),
    ("arm_l/arm_l_modern_001", arm_l_modern()),
    ("arm_l/arm_l_stick_001", arm_l_stick()),
    ("arm_r/arm_r_gf_001", arm_r_gufeng()),
    ("arm_r/arm_r_modern_001", arm_r_modern()),
    ("arm_r/arm_r_stick_001", arm_r_stick()),
    # legs
    ("leg_l/leg_l_gf_001", leg_l_gufeng()),
    ("leg_l/leg_l_modern_001", leg_l_modern()),
    ("leg_l/leg_l_stick_001", leg_l_stick()),
    ("leg_r/leg_r_gf_001", leg_r_gufeng()),
    ("leg_r/leg_r_modern_001", leg_r_modern()),
    ("leg_r/leg_r_stick_001", leg_r_stick()),
    # hair
    ("hair/hair_bun_001", hair_bun()),
    ("hair/hair_double_bun_001", hair_double_bun()),
    ("hair/hair_long_001", hair_long()),
    ("hair/hair_twintail_001", hair_twintail()),
    ("hair/hair_short_001", hair_short()),
    ("hair/hair_pigtail_001", hair_pigtail_side()),
    ("hair/hair_wavy_001", hair_wavy()),
    ("hair/hair_bald_001", hair_bald()),
    # headwear
    ("headwear/hw_zan_001", hw_zan()),
    ("headwear/hw_flower_001", hw_flower()),
    ("headwear/hw_buyao_001", hw_buyao()),
    ("headwear/hw_band_001", hw_band()),
    ("headwear/hw_hat_001", hw_hat()),
    ("headwear/hw_bow_001", hw_bow()),
    # coat
    ("coat/coat_skirt_pink_001", coat_skirt("#f6a6c9", "#b28cf0", "pink")),
    ("coat/coat_skirt_blue_001", coat_skirt("#a8d8f0", "#8fb8e8", "blue")),
    ("coat/coat_skirt_white_001", coat_skirt("#fff", "#ffd0e0", "white")),
    ("coat/coat_skirt_yellow_001", coat_skirt("#ffe08a", "#e8b44a", "yellow")),
    ("coat/coat_skirt_green_001", coat_skirt("#b8e8b0", "#7ab878", "green")),
    ("coat/coat_modern_001", coat_modern()),
    ("coat/coat_armor_001", coat_armor()),
    ("coat/coat_changshan_001", coat_changshan()),
    # pants
    ("pants/pants_skirt_001", pants_skirt()),
    ("pants/pants_skirt2_001", pants_skirt2()),
    ("pants/pants_trousers_001", pants_trousers()),
    ("pants/pants_jeans_001", pants_jeans()),
    ("pants/pants_dress_001", pants_dress()),
    # shoes
    ("shoes/shoes_embroider_001", shoes_embroider()),
    ("shoes/shoes_embroider_blue_001", shoes_embroider("#6b8fe8")),
    ("shoes/shoes_sneaker_001", shoes_sneaker()),
    ("shoes/shoes_boot_001", shoes_boot()),
    # acc
    ("acc/acc_fan_001", acc_fan()),
    ("acc/acc_sword_001", acc_sword()),
    ("acc/acc_scarf_001", acc_scarf()),
    ("acc/acc_flower_001", acc_flower_hand()),
    ("acc/acc_bag_001", acc_bag()),
    ("acc/acc_bell_001", acc_bell()),
    # face
    ("face/face_blush_001", face_blush()),
    ("face/face_tear_001", face_tear()),
    ("face/face_angry_001", face_angry()),
    ("face/face_love_001", face_love()),
    ("face/face_sweat_001", face_sweat()),
    ("face/face_dizzy_001", face_dizzy()),
]

if __name__ == "__main__":
    n = 0
    for rel, content in BUILD:
        slot, name = rel.split("/", 1)
        p = save(slot, name, content)
        n += 1
    print(f"OK generated {n} svg under {OUT}")
