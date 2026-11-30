# -*- coding: utf-8 -*-
"""dist/ 의 라이브러리로 아이콘 카탈로그 페이지(gallery.html)를 만든다.

    python tools/make_gallery.py                 # gallery.html 생성
    python tools/make_gallery.py --out x.html

왜 따로 두는가
--------------
draw.io 의 도형 검색은 이름을 이미 알 때만 쓸모가 있다. 어떤 아이콘이 있는지
훑어보려면 Figma 의 `flat icon` 페이지처럼 한눈에 펼쳐 놓은 화면이 필요하다.

클릭하면 열리는 원리
------------------
draw.io 는 URL 조각 `#R<데이터>` 에 담긴 mxGraphModel 을 그대로 읽는다
(`drawio_open.py` 와 같은 방식). 조각은 서버로 가지 않으므로 사내 프록시를 타지 않고,
도형 SVG 가 base64 로 박혀 있어 라이브러리를 설치하지 않은 브라우저에서도 그려진다.

타일마다 셋을 준다.
  열기    draw.io 새 탭에서 그 도형 하나를 올린 새 그림으로 연다. 거기서 저장한다.
  PNG     그림을 클립보드에 넣는다. PPT 에 Ctrl+V 로 바로 붙는다.
  SVG     원본 SVG 를 내려받는다 (크기를 키워도 안 깨져야 할 때).

타일의 `복사`(mxGraphModel XML 을 클립보드에) 는 뺐다. 쓰는 사람 대부분이
draw.io 가 아니라 장표를 만들기 때문에 파일로 받는 쪽이 먼저다. 여러 개를
골라 한꺼번에 가져가는 길은 아래 담는 자리의 `모두 복사` 로 남아 있다.
"""
import base64
import html
import json
import re
import sys
import urllib.parse
import zlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
# 카탈로그에 팔레트를 걸어 놓는 차례.
ORDER = ['General', 'Business', 'Services', 'Resources', 'Arrows', 'Annotations', 'Groups']
DIST = ROOT / 'dist'
EDITOR = 'https://app.diagrams.net/'
BANNER = 'images/nhn-cloud-header.png'   # 머리 배너. 없으면 그냥 빠진다

argv = sys.argv
OUT = Path(argv[argv.index('--out') + 1]) if '--out' in argv else ROOT / 'gallery.html'

IMAGE = re.compile(r'image=data:image/svg\+xml,([A-Za-z0-9+/=]+)')
STROKE = re.compile(r'strokeColor=(#[0-9A-Fa-f]{6}|none)')


def decode(s):
    return urllib.parse.unquote(zlib.decompress(base64.b64decode(s), -15).decode('utf-8'))


def encode(xml):
    """draw.io Graph.compress — drawio_open.py 와 같은 형식."""
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    quoted = urllib.parse.quote(xml).encode('ascii')
    return base64.b64encode(co.compress(quoted) + co.flush()).decode('ascii')


def source_map():
    """(팔레트 제목, 표시명) -> icons/ 원본 SVG·PNG 경로 · 쓰임새 그룹 · 검색 태그.

    경로는 SVG 내려받기와 PNG 복사에 쓰고, 그룹은 팔레트 안을 소제목으로 묶는 데 쓴다.
    PNG 는 tools/render_png.js 가 같은 자리에 만들어 둔 것이다.
    그룹과 태그는 taxonomy.yaml 에 `group`·`tags` 가 있는 항목만 가진다(지금은 Business 뿐).
    """
    tax = yaml.safe_load((ROOT / 'taxonomy.yaml').read_text(encoding='utf-8'))
    out = {}
    pngs = {}
    groups = {}
    tags = {}
    for pal in tax['palettes']:
        pid = pal['id']
        buckets = [(None, pal.get('icons')), ('services', pal.get('services')),
                   ('resources', pal.get('resources')), ('containers', pal.get('containers')),
                   ('service-boxes', pal.get('service_boxes'))]
        ci = pal.get('category_icon')
        if ci:
            item = dict(ci) if isinstance(ci, dict) else {'slug': ci}
            item.setdefault('name', pal['title'].split(' / ')[-1])
            buckets.append(('category', [item]))
        for sub, items in buckets:
            for it in items or []:
                key = (pal['title'], it.get('name') or it['slug'])
                # 어느 파일을 쓰는지는 항목의 src 가 정한다. 팔레트 id 로 경로를 만들면
                # icons/ 디렉터리 이름과 달라 하나도 찾지 못한다(내려받기 링크가 전부 빠졌었다).
                p = (ROOT / 'icons' / it['src']) if it.get('src') else \
                    (ROOT / 'icons' / pid / (sub or '') / (it['slug'] + '.svg'))
                if p.suffix == '.svg' and p.exists():
                    out[key] = p.relative_to(ROOT).as_posix()
                    png = p.with_suffix('.png')
                    if png.exists():
                        pngs[key] = png.relative_to(ROOT).as_posix()
                if it.get('group'):
                    groups[key] = it['group']
                if it.get('tags'):
                    tags[key] = it['tags']
    return out, pngs, groups, tags


CELL = re.compile(r'<mxCell[^>]*\bvalue="([^"]*)"[^>]*\bstyle="([^"]*)"[^>]*>\s*'
                  r'<mxGeometry[^>]*\bwidth="([\d.]+)"\s+height="([\d.]+)"')


def annotation_thumb(model):
    """주석 도형은 SVG 자산이 없는 draw.io 스타일이라 스타일을 읽어 그대로 그린다.

    번호 배지(원·둥근 사각)·영역 상자·메모·말풍선·글자뿐인 것까지 모양과 색이
    draw.io 에 떨어지는 것과 같아야 한다. 모르는 모양이면 None 을 돌려 기본 그림에 맡긴다.
    """
    m = CELL.search(model)
    if not m:
        return None
    value, style, w, h = m.group(1), m.group(2), float(m.group(3)), float(m.group(4))
    s = dict(kv.split('=', 1) for kv in style.split(';') if '=' in kv)
    keys = {kv.split('=', 1)[0] for kv in style.split(';') if kv}

    def color(name, default='none'):
        v = s.get(name, default)
        return 'none' if v in ('none', '') else v

    fill, stroke = color('fillColor'), color('strokeColor')
    font = color('fontColor', '#333333')
    dash = ' stroke-dasharray="4 3"' if s.get('dashed') == '1' else ''
    sw = s.get('strokeWidth', '1')
    # 값에 들어 있는 html 태그(<b> 등)와 실체 참조를 벗긴다.
    # <br> 는 지우기 전에 공백으로 바꾼다 — 그냥 지우면 "제목"+"팀명" 이 붙는다.
    plain = re.sub(r'<br\s*/?>', ' ', html.unescape(value), flags=re.I)
    text = html.escape(' '.join(re.sub(r'<[^>]+>', '', plain).split()))

    body = []
    badge = w <= 32 and h <= 32           # 24x24 번호 배지
    if badge:
        if 'ellipse' in keys:
            body.append('<circle cx="30" cy="30" r="18" fill="%s"/>' % fill)
        else:
            body.append('<rect x="12" y="12" width="36" height="36" rx="9" fill="%s"/>' % fill)
        body.append('<text x="30" y="30" text-anchor="middle" dominant-baseline="central"'
                    ' font-family="Helvetica,Arial,sans-serif" font-size="18" font-weight="700"'
                    ' fill="%s">%s</text>' % (font, text))
    elif s.get('shape') == 'note':
        body.append('<path d="M6 14H42L54 26V46H6Z" fill="%s" stroke="%s" stroke-width="%s"/>'
                    '<path d="M42 14V26H54" fill="none" stroke="%s" stroke-width="%s"/>'
                    % (fill, stroke, sw, stroke, sw))
    elif s.get('shape') == 'callout':
        body.append('<path d="M5 14H55V40H24L16 50V40H5Z" fill="%s" stroke="%s" stroke-width="%s"/>'
                    % (fill, stroke, sw))
    elif fill == 'none' and stroke == 'none':
        body.append('<text x="30" y="32" text-anchor="middle" dominant-baseline="central"'
                    ' font-family="Helvetica,Arial,sans-serif" font-size="%s" font-weight="%s"'
                    ' fill="%s">%s</text>'
                    % (14 if float(s.get('fontSize', 12)) >= 16 else 11,
                       700 if float(s.get('fontSize', 12)) >= 16 else 400, font, text))
    else:
        rx = ' rx="%s"' % (4 if s.get('rounded') == '1' else 0)
        body.append('<rect x="5" y="14" width="50" height="32"%s fill="%s" stroke="%s"'
                    ' stroke-width="%s"%s/>' % (rx, fill, stroke, sw, dash))
    if not badge and text and fill != 'none' or (not badge and text and stroke != 'none'):
        body.append('<text x="10" y="24" font-family="Helvetica,Arial,sans-serif" font-size="9"'
                    ' fill="%s">%s</text>' % (font, text[:7]))
    return '<svg viewBox="0 0 60 60">%s</svg>' % ''.join(body)


def thumb(model, annotation=False):
    """타일 미리보기. 이미지가 없는 항목(연결선·테두리만 있는 그룹 박스)은 직접 그린다."""
    if annotation:
        drawn = annotation_thumb(model)
        if drawn:
            return drawn
    m = IMAGE.search(model)
    sc = STROKE.search(model)
    color = sc.group(1) if sc and sc.group(1) != 'none' else '#999999'
    dash = ' stroke-dasharray="6 3"' if 'dashed=1' in model else ''
    if 'container=1' in model:
        # 박스 형태는 아이콘만 보여 주면 Services 팔레트와 구분이 안 된다.
        # 실제 모양대로 테두리를 그리고 모서리 아이콘을 작게 얹는다.
        badge = ('<image href="data:image/svg+xml;base64,%s" x="7" y="13" width="13" height="13"/>'
                 % m.group(1)) if m else ''
        return ('<svg viewBox="0 0 60 60"><rect x="4" y="11" width="52" height="38" fill="none" '
                'stroke="%s" stroke-width="2"%s/>%s</svg>' % (color, dash, badge))
    if m:
        return '<img loading="lazy" src="data:image/svg+xml;base64,%s" alt="">' % m.group(1)
    if 'edge="1"' in model:
        return ('<svg viewBox="0 0 60 60"><path d="M4 30H50" stroke="%s" stroke-width="2"%s/>'
                '<path d="M50 26L57 30L50 34Z" fill="%s"/></svg>' % (color, dash, color))
    return ('<svg viewBox="0 0 60 60"><rect x="4" y="10" width="52" height="40" fill="none" '
            'stroke="%s" stroke-width="2"%s/></svg>' % (color, dash))


def build():
    srcs, pngs, groups, tags = source_map()
    palettes = []
    total = 0
    for p in sorted(DIST.glob('*.xml')):
        text = p.read_text(encoding='utf-8')
        m = re.search(r'<mxlibrary[^>]*\stitle="([^"]*)"[^>]*>(.*)</mxlibrary>', text, re.S)
        if not m:
            continue
        title = html.unescape(m.group(1))
        short = title.replace('NHN Cloud / ', '')
        annotation = p.stem == '06'
        tiles = []
        for e in json.loads(m.group(2)):
            model = decode(e['xml'])
            name = e.get('title') or ''
            tiles.append({
                'name': name,
                'thumb': thumb(model, annotation),
                'url': EDITOR + '?title=' + urllib.parse.quote(name) + '#R'
                       + urllib.parse.quote(encode(model)),
                'xml': model,
                'w': e.get('w') or 64,
                'h': e.get('h') or 64,
                'aspect': e.get('aspect') or '',
                'svg': srcs.get((title, name)),
                'png': pngs.get((title, name)),
                'group': groups.get((title, name)),
                'tags': tags.get((title, name), ''),
            })
            total += 1
        palettes.append({'no': p.stem, 'title': short, 'tiles': tiles})

    # 화면 차례는 파일 번호가 아니라 ORDER 가 정한다. dist/ 의 번호는 draw.io
    # 패널 차례이고, 카탈로그는 장표를 만드는 사람이 먼저 찾는 순서로 놓는다.
    # ORDER 에 없는 팔레트는 뒤에 이름순으로 붙여 새 팔레트가 조용히 사라지지 않게 한다.
    palettes.sort(key=lambda q: (ORDER.index(q['title']) if q['title'] in ORDER
                                 else len(ORDER), q['title']))

    def figure(t, pal):
        svg_link = ('<a href="%s" download title="원본 SVG 파일을 내려받습니다">SVG</a>'
                    % html.escape(t['svg'])) if t['svg'] else ''
        png_btn = ('<button type="button" data-png="1"'
                   ' title="PPT 에 바로 붙여넣도록 그림을 복사합니다">PNG</button>') if t['png'] else ''
        # XML 은 속성에 담는다. <script> 안에 넣으면 그 안의 텍스트는 원시 텍스트라
        # 파서가 실체 참조를 되돌리지 않아 복사한 값이 &lt;mxGraphModel&gt; 로 깨진다.
        return (
            '<figure data-name="%s" data-palette="%s" data-title="%s"'
            ' data-w="%s" data-h="%s" data-aspect="%s" data-pngsrc="%s" data-xml="%s"'
            ' role="checkbox" aria-checked="false" tabindex="0">'
            '<span class="pic">%s</span>'
            '<figcaption>%s</figcaption>'
            '<div class="act">'
            '<a href="%s" target="_blank" rel="noopener">열기</a>'
            '%s%s</div>'
            '</figure>'
            # data-name 은 검색용이다. 표시명(영문) 뒤에 한글 태그를 붙여
            # "매출"·"계약" 처럼 쓰는 사람이 실제로 치는 말로도 걸리게 한다.
            % (html.escape((t['name'] + ' ' + t['tags']).strip().lower()),
               html.escape(pal['title'].lower()),
               html.escape(t['name'], quote=True),
               t['w'], t['h'], html.escape(t['aspect'], quote=True),
               html.escape(t['png'] or '', quote=True),
               html.escape(t['xml'], quote=True),
               t['thumb'], html.escape(t['name']),
               html.escape(t['url'], quote=True), png_btn, svg_link))

    def runs(tiles):
        """taxonomy 차례 그대로 그룹이 바뀌는 자리에서 끊는다. 그룹이 없으면 한 덩어리."""
        out = []
        for t in tiles:
            if not out or out[-1][0] != t['group']:
                out.append((t['group'], []))
            out[-1][1].append(t)
        return out

    body = []
    for pal in palettes:
        body.append('<section><h2>%s <small>%d</small></h2>'
                    % (html.escape(pal['title']), len(pal['tiles'])))
        for group, tiles in runs(pal['tiles']):
            if group:
                body.append('<div class="gblock"><h3>%s <small>%d</small></h3>'
                            % (html.escape(group), len(tiles)))
            body.append('<div class="grid">')
            body.extend(figure(t, pal) for t in tiles)
            body.append('</div>')
            if group:
                body.append('</div>')
        body.append('</section>')

    chips = ''.join('<button type="button" data-filter="%s">%s</button>'
                    % (html.escape(p['title'].lower()), html.escape(p['title']))
                    for p in palettes)

    # 그림은 파일이 있을 때만 건다. 없으면 깨진 이미지 대신 파란 바탕에 제목만 남는다.
    img = '<img src="%s" alt="">' % BANNER if (ROOT / BANNER).exists() else ''
    banner = '<div class="banner">%s<b>NHN Cloud 아이콘 라이브러리</b></div>' % img
    page = (PAGE.replace('__CHIPS__', chips)
                .replace('__BANNER__', banner)
                .replace('__BODY__', '\n'.join(body)))
    OUT.write_text(page, encoding='utf-8', newline='\n')
    print('%s 생성. 팔레트 %d개 · 도형 %d개 · %.1f KB'
          % (OUT.name, len(palettes), total, len(page) / 1024))


PAGE = """<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<title>NHN Cloud 아이콘 라이브러리</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<link rel="icon" href="images/favicon.png" sizes="any">
<link rel="apple-touch-icon" href="images/favicon-180.png">
<style>
 :root{--line:#e5e5e5;--muted:#666;--accent:#125DE6}
 *{box-sizing:border-box}
 body{font:14px/1.6 -apple-system,"Segoe UI",system-ui,sans-serif;color:#222;margin:0;background:#fff}
 /* 머리 배너. 원본이 3840x248(15.5:1)이라 폭에 맞추면 넓은 화면에서 너무 두꺼워진다.
    높이를 묶고 cover 로 자르되 로고가 있는 오른쪽을 남긴다. 스크롤하면 올라가고
    아래 도구 막대만 붙어 있는다. 제목은 그 위에 얹으므로 이미지가 없어도 남는다. */
 .banner{position:relative;width:100%;height:clamp(52px,6.5vw,92px);background:#1157e8}
 .banner img{display:block;width:100%;height:100%;
             object-fit:cover;object-position:right center}
 .banner b{position:absolute;left:20px;top:50%;transform:translateY(-50%);
           color:#fff;font-weight:700;font-size:clamp(15px,1.7vw,24px);
           letter-spacing:-.01em;text-shadow:0 1px 2px rgba(0,0,0,.14)}
 header{position:sticky;top:0;background:#fff;border-bottom:1px solid var(--line);
        padding:14px 20px 10px;z-index:5}
 /* 제목은 배너가 이미 달고 있어 머리에서는 뺐다. 남은 줄은 쓰는 법 안내다. */
 p.sub{margin:0 0 4px;color:#333;font-size:12px}
 /* 쓰는 경우는 둘뿐이다. 어느 줄을 보면 되는지가 먼저 눈에 들어와야 해서
    조건을 굵게 앞세우고 할 일을 뒤에 둔다. */
 ul.how{margin:0 0 10px;padding:0;list-style:none;color:var(--muted);font-size:12px}
 ul.how li{margin-top:2px}
 ul.how b{color:#333;font-weight:600}
 ul.how kbd{font:inherit;color:#333;background:#f4f6fa;border:1px solid var(--line);
            border-radius:4px;padding:1px 5px;white-space:nowrap}
 /* 한글은 글자 아무 데서나 끊긴다. 숫자·링크는 통째로 넘기게 묶는다. */
 p.sub .nw,ul.how .nw{white-space:nowrap}
 .tools{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
 input[type=search]{flex:0 0 260px;padding:7px 10px;border:1px solid var(--line);
                    border-radius:6px;font:inherit}
 .chips{display:flex;gap:4px;flex-wrap:wrap}
 .chips button{font-size:11px;line-height:1;padding:6px 9px;border:1px solid var(--line);
               background:#fafafa;border-radius:999px;cursor:pointer;color:#444}
 .chips button[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
 main{padding:16px 20px 60px}
 section{margin:0 0 26px}
 h2{font-size:13px;color:#444;margin:0 0 8px;font-weight:600;
    border-bottom:1px solid var(--line);padding-bottom:6px}
 h2 small{color:#aaa;font-weight:400;margin-left:4px}
 /* 팔레트 안의 쓰임새 묶음. Business 50개가 한 덩어리로 쏟아지면 눈이 짚을 자리가 없다. */
 .gblock{margin:0 0 14px}
 h3{font-size:12px;color:#666;margin:0 0 6px;font-weight:600}
 h3 small{color:#bbb;font-weight:400;margin-left:3px}
 /* 타일 폭은 아래 단추 세 개(열기·PNG·SVG)가, 눌렀을 때 바뀌는 '복사됨' 까지
    한 줄에 들어가는 최소값이다. */
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:6px}
 figure{margin:0;border:1px solid var(--line);border-radius:8px;padding:8px 6px 6px;
        text-align:center;background:#fff;cursor:pointer;position:relative;outline:none}
 figure:hover{border-color:#bbb}
 figure:focus-visible{box-shadow:0 0 0 2px #cfe0ff}
 figure[aria-checked=true]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
 figure[aria-checked=true]::after{content:"✓";position:absolute;top:4px;right:6px;
        font-size:11px;line-height:1;color:#fff;background:var(--accent);
        border-radius:50%;width:15px;height:15px;display:grid;place-items:center}
 .pic{display:flex;align-items:center;justify-content:center;height:56px}
 .pic img,.pic svg{max-width:48px;max-height:48px;display:block}
 a.open{display:block;text-decoration:none}
 figcaption{font-size:11px;color:#333;margin-top:4px;line-height:1.35;
            word-break:break-word;min-height:30px}
 .act{display:flex;gap:4px;justify-content:center;margin-top:4px}
 .act button,.act a{font-size:10px;line-height:1;padding:4px 5px;border:1px solid var(--line);
        background:#fafafa;border-radius:4px;cursor:pointer;color:#555;text-decoration:none;
        white-space:nowrap}
 .act button:hover,.act a:hover{background:#f0f0f0}
 .act button.done{background:var(--accent);border-color:var(--accent);color:#fff}
 section[hidden],figure[hidden],.gblock[hidden]{display:none}
 #empty{color:var(--muted);padding:40px 0;text-align:center}
 /* 담는 자리는 화면의 1/4. 한 줄로 밀면 몇 개 담았는지 한눈에 안 들어온다. */
 #bar{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid var(--line);
      box-shadow:0 -2px 10px rgba(0,0,0,.08);z-index:6;
      height:25vh;min-height:170px;max-height:40vh;display:flex;flex-direction:column}
 #bar[hidden]{display:none}
 #bar .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:10px 20px 0;flex:0 0 auto}
 #bar b{font-size:13px}
 #bar .grow{flex:1}
 #bar button{font-size:12px;line-height:1;padding:8px 12px;border:1px solid var(--line);
             background:#fafafa;border-radius:6px;cursor:pointer;color:#333}
 #bar button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
 #bar small{color:var(--muted);font-size:11px}
 /* 고른 것을 쌓아 두는 자리. 무엇을 담았는지 눈으로 확인하고 하나씩 뺀다. */
 #tray{display:flex;flex-wrap:wrap;align-content:flex-start;gap:8px;overflow-y:auto;
       padding:12px 20px 14px;background:#fbfbfc;border-top:1px solid #f0f0f0;
       margin-top:10px;flex:1 1 auto}
 #tray .chip{position:relative;flex:0 0 auto;width:92px;border:1px solid var(--line);
       border-radius:8px;background:#fff;padding:8px 5px 6px;text-align:center;cursor:pointer}
 #tray .chip:hover{border-color:#f5a3a3}
 #tray .chip .pic{height:52px}
 #tray .chip .pic img,#tray .chip .pic svg{max-width:44px;max-height:44px}
 #tray .chip .nm{font-size:11px;line-height:1.3;color:#444;margin-top:4px;
       overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
 #tray .chip .x{position:absolute;top:-6px;right:-6px;width:17px;height:17px;border-radius:50%;
       background:#fff;border:1px solid var(--line);color:#999;font-size:11px;line-height:1;
       display:grid;place-items:center}
 #tray .chip:hover .x{background:#e5484d;border-color:#e5484d;color:#fff}
 #tray .ph{color:var(--muted);font-size:12px;align-self:center}
</style>
__BANNER__
<header>
 <p class="sub">원하는 아이콘을 선택해 PPT에 바로 붙여 넣거나, 여러 개를 선택해 draw.io에서 구성도를 그릴 수 있습니다.</p>
 <ul class="how">
  <li><b>아이콘 하나만 쓸 때</b> &mdash; 아이콘 타일 하단의 <span class="nw">PNG</span> 또는 <span class="nw">SVG</span> 버튼을 눌러 복사한 뒤 PPT나 문서에 붙여 넣으세요.</li>
  <li><b>구성도를 그릴 때</b> &mdash; 필요한 아이콘을 여러 개 클릭한 후 <kbd>draw.io에서 열기</kbd>를 누르세요.</li>
 </ul>
 <div class="tools">
  <input type="search" id="q" placeholder="이름·한글로 찾기 (예: load, shield, 매출, 계약)" autocomplete="off">
  <div class="chips" id="chips"><button type="button" data-filter="" aria-pressed="true">전체</button>__CHIPS__</div>
 </div>
</header>
<main>
__BODY__
<p id="empty" hidden>찾는 이름이 없습니다.</p>
</main>
<div id="bar" hidden>
  <div class="row">
    <b>담은 아이콘 <span id="count">0</span>개</b>
    <button type="button" id="open" class="primary">draw.io 에서 열기</button>
    <button type="button" id="lib">라이브러리(.xml) 받기</button>
    <button type="button" id="copyAll">모두 복사</button>
    <button type="button" id="clear">비우기</button>
    <span class="grow"></span>
    <small id="hint">담은 것을 누르면 빠집니다.</small>
  </div>
  <div id="tray"></div>
</div>
<script>
(function () {
  var q = document.getElementById('q');
  var chips = document.getElementById('chips');
  var figs = [].slice.call(document.querySelectorAll('figure'));
  var secs = [].slice.call(document.querySelectorAll('section'));
  var blocks = [].slice.call(document.querySelectorAll('.gblock'));
  var pal = '';

  function apply() {
    var t = q.value.trim().toLowerCase();
    figs.forEach(function (f) {
      f.hidden = !((!t || f.dataset.name.indexOf(t) >= 0)
                && (!pal || f.dataset.palette === pal));
    });
    // 소제목은 그 아래가 다 걸러지면 같이 숨긴다. 빈 제목만 남으면 더 헷갈린다.
    blocks.forEach(function (b) {
      b.hidden = !b.querySelector('figure:not([hidden])');
    });
    var any = false;
    secs.forEach(function (s) {
      var shown = s.querySelector('figure:not([hidden])');
      s.hidden = !shown;
      if (shown) any = true;
    });
    document.getElementById('empty').hidden = any;
  }

  q.addEventListener('input', apply);
  chips.addEventListener('click', function (e) {
    var b = e.target.closest('button');
    if (!b) return;
    pal = b.dataset.filter;
    [].forEach.call(chips.children, function (c) {
      c.setAttribute('aria-pressed', c === b ? 'true' : 'false');
    });
    apply();
  });

  // ---- 클립보드 -------------------------------------------------------
  function flash(btn, label) {
    if (!btn) return;
    var old = btn.textContent;
    btn.classList.add('done');
    btn.textContent = label;
    setTimeout(function () { btn.classList.remove('done'); btn.textContent = old; }, 1200);
  }

  function copy(text, btn, label) {
    function done() { flash(btn, label || '복사됨'); }
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); done(); } catch (err) {}
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fallback);
    } else { fallback(); }
  }

  // ---- PNG 복사 -------------------------------------------------------
  // PPT 는 클립보드의 그림을 그대로 받는다. 파일로 받아 다시 끌어다 놓는 수고를
  // 덜려고 내려받기가 아니라 그림 자체를 클립보드에 넣는다.
  function pngBlob(fig) {
    var url = fig.dataset.pngsrc;
    var viaFile = url
      ? fetch(url).then(function (r) { if (!r.ok) { throw 0; } return r.blob(); })
      : Promise.reject();
    return viaFile.catch(function () {
      // file:// 로 열면 파일을 읽지 못한다. 타일에 박아 둔 SVG 를 그 자리에서 그린다.
      return new Promise(function (ok, no) {
        var src = fig.querySelector('.pic img');
        if (!src) { no(); return; }
        var im = new Image();
        im.onload = function () {
          var c = document.createElement('canvas');
          c.width = c.height = 60;
          c.getContext('2d').drawImage(im, 0, 0, 60, 60);
          c.toBlob(function (b) { if (b) { ok(b); } else { no(); } }, 'image/png');
        };
        im.onerror = no;
        im.src = src.src;
      });
    });
  }

  function savePng(fig, btn) {      // 클립보드를 못 쓰면 파일로 내려 준다
    pngBlob(fig).then(function (blob) {
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = (fig.dataset.title || 'icon') + '.png';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
      flash(btn, '내려받음');
    }, function () { flash(btn, '실패'); });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-png]');
    if (!b) return;
    var fig = b.closest('figure');
    // ClipboardItem 에 Blob 이 아니라 Promise 를 넘긴다. 그래야 파일을 읽어 오는
    // 동안에도 '사용자가 누른 그 클릭' 으로 인정돼 크롬이 쓰기를 막지 않는다.
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      navigator.clipboard.write([new ClipboardItem({ 'image/png': pngBlob(fig) })])
        .then(function () { flash(b, '복사됨'); },
              function () { savePng(fig, b); });
    } else { savePng(fig, b); }
  });


  // ---- 선택 -----------------------------------------------------------
  var sel = [];
  var bar = document.getElementById('bar');
  var count = document.getElementById('count');
  var tray = document.getElementById('tray');

  function paint() {
    count.textContent = sel.length;
    bar.hidden = sel.length === 0;
    tray.textContent = '';
    sel.forEach(function (fig, i) {
      var chip = document.createElement('div');
      chip.className = 'chip';
      chip.title = fig.dataset.title + ' — 눌러서 빼기';
      chip.dataset.i = i;
      chip.innerHTML = '<span class="x">\\u00d7</span>'
        + '<span class="pic">' + fig.querySelector('.pic').innerHTML + '</span>'
        + '<span class="nm">' + fig.querySelector('figcaption').textContent + '</span>';
      tray.appendChild(chip);
    });
    // 마지막으로 담은 것이 보이게 끝까지 내린다(여러 줄로 쌓인다).
    tray.scrollTop = tray.scrollHeight;
    // 막대가 마지막 줄을 가리지 않도록 그만큼 아래를 비운다.
    document.body.style.paddingBottom = sel.length ? bar.offsetHeight + 'px' : '';
  }

  tray.addEventListener('click', function (e) {
    var chip = e.target.closest('.chip');
    if (chip) { toggle(sel[+chip.dataset.i]); }
  });

  function toggle(fig) {
    var i = sel.indexOf(fig);
    if (i >= 0) { sel.splice(i, 1); fig.setAttribute('aria-checked', 'false'); }
    else { sel.push(fig); fig.setAttribute('aria-checked', 'true'); }
    paint();
  }

  document.addEventListener('click', function (e) {
    if (e.target.closest('a, button')) return;
    var fig = e.target.closest('figure');
    if (fig) toggle(fig);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var fig = e.target.closest && e.target.closest('figure');
    if (fig) { e.preventDefault(); toggle(fig); }
  });
  document.getElementById('clear').addEventListener('click', function () {
    sel.forEach(function (f) { f.setAttribute('aria-checked', 'false'); });
    sel = []; paint();
  });

  // ---- 선택한 도형들을 한 그림으로 ------------------------------------
  // 각 도형은 자기만의 mxGraphModel 을 들고 있다. 합칠 때 id 가 겹치므로 도형마다
  // 접두사를 붙여 다시 매기고, parent 가 그 안의 id 를 가리키면 같이 바꾼다.
  // parent="1"(최상위)인 셀만 자리를 옮긴다. 자식은 부모 좌표를 따라간다.
  function merge(figs) {
    var out = [], ser = new XMLSerializer(), x = 0, y = 0, rowH = 0;
    figs.forEach(function (fig, idx) {
      var w = +fig.dataset.w || 64, h = +fig.dataset.h || 64;
      if (x > 0 && x + w > 1200) { x = 0; y += rowH + 60; rowH = 0; }
      var doc = new DOMParser().parseFromString(fig.dataset.xml, 'text/xml');
      var root = doc.getElementsByTagName('root')[0];
      if (!root) return;
      var kids = [].slice.call(root.children).filter(function (c) {
        var id = c.getAttribute('id');
        return id !== '0' && id !== '1';
      });
      var map = {};
      kids.forEach(function (c) { map[c.getAttribute('id')] = 's' + idx + '_' + c.getAttribute('id'); });
      kids.forEach(function (c) {
        c.setAttribute('id', map[c.getAttribute('id')]);
        var p = c.getAttribute('parent');
        if (p && map[p]) { c.setAttribute('parent', map[p]); }
        else if (p === '1') {
          var g = c.getElementsByTagName('mxGeometry')[0];
          if (g) {
            if (c.getAttribute('edge') === '1') {
              // 연결선은 x/y 가 아니라 source·target 점으로 자리가 정해진다.
              // 여기를 안 옮기면 선만 제자리에 남아 다른 도형과 겹친다.
              [].forEach.call(g.getElementsByTagName('mxPoint'), function (pt) {
                pt.setAttribute('x', (parseFloat(pt.getAttribute('x') || 0) + x));
                pt.setAttribute('y', (parseFloat(pt.getAttribute('y') || 0) + y));
              });
            } else {
              g.setAttribute('x', (parseFloat(g.getAttribute('x') || 0) + x));
              g.setAttribute('y', (parseFloat(g.getAttribute('y') || 0) + y));
            }
          }
        }
        out.push(ser.serializeToString(c));
      });
      x += w + 60; rowH = Math.max(rowH, h);
    });
    return '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
           + out.join('') + '</root></mxGraphModel>';
  }

  // draw.io Graph.compress — base64(deflateRaw(encodeURIComponent(xml))).
  // 라이브러리 항목은 반드시 이 형식이어야 한다. Graph.decompress 가 평문을 거부한다.
  // (그림 쪽 #R 은 평문도 받아 주지만 URL 이 길어져 압축이 유리하다.)
  function deflate(text) {
    if (typeof CompressionStream === 'undefined') return Promise.resolve(null);
    var cs = new CompressionStream('deflate-raw');
    var w = cs.writable.getWriter();
    w.write(new TextEncoder().encode(encodeURIComponent(text)));
    w.close();
    return new Response(cs.readable).arrayBuffer().then(function (ab) {
      var buf = new Uint8Array(ab), bin = '';
      for (var i = 0; i < buf.length; i++) { bin += String.fromCharCode(buf[i]); }
      return btoa(bin);
    });
  }

  document.getElementById('open').addEventListener('click', function () {
    if (!sel.length) return;
    var xml = merge(sel);
    var title = encodeURIComponent('NHN Cloud 아이콘 ' + sel.length + '개');
    deflate(xml).then(function (b64) {
      var frag = b64 ? encodeURIComponent(b64) : encodeURIComponent(xml);
      window.open('https://app.diagrams.net/?title=' + title + '#R' + frag, '_blank', 'noopener');
    });
  });

  document.getElementById('copyAll').addEventListener('click', function () {
    if (!sel.length) return;
    copy(merge(sel), this, '복사됨');
  });

  document.getElementById('lib').addEventListener('click', function () {
    if (!sel.length) return;
    var btn = this;
    if (typeof CompressionStream === 'undefined') {
      document.getElementById('hint').textContent =
        '이 브라우저는 라이브러리 생성을 지원하지 않습니다. 최신 Edge·Chrome 에서 열어 주세요.';
      return;
    }
    Promise.all(sel.map(function (fig) {
      return deflate(fig.dataset.xml).then(function (b64) {
        var e = { xml: b64, w: +fig.dataset.w || 64, h: +fig.dataset.h || 64 };
        if (fig.dataset.aspect) { e.aspect = fig.dataset.aspect; }
        e.title = fig.dataset.title;
        return e;
      });
    })).then(function (entries) {
      var xml = '<mxlibrary title="NHN Cloud 선택">' + JSON.stringify(entries) + '</mxlibrary>';
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([xml], { type: 'application/xml' }));
      a.download = 'nhn-cloud-선택-' + entries.length + '개.xml';
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 5000);
      var old = btn.textContent;
      btn.textContent = '내려받음';
      setTimeout(function () { btn.textContent = old; }, 1500);
    });
  });
})();
</script>
</html>
"""

build()
