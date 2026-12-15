"""Build the two profile SVGs from the same public calendar visitors see.

Requires Python 3.10+ and no third-party packages. Run from any directory.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from itertools import groupby
import json
import math
import os
from pathlib import Path
import random
import re
import time
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

LOGIN = 'pdlpad'
OUT = Path(__file__).resolve().parent.parent / 'assets'
INK, PAPER, ACCENT, MUTED = '#051812', '#e0f6ec', '#4ccf8e', '#a2c8b6'
MONO = 'ui-monospace, SFMono-Regular, Consolas, Liberation Mono, monospace'
SANS = 'Arial, Helvetica, sans-serif'


def read_url(url, api=False):
    headers = {'User-Agent': f'{LOGIN}-github-profile/1.0', 'Accept-Language': 'en-US'}
    if api:
        headers['Accept'] = 'application/vnd.github+json'
        if token := os.environ.get('GH_TOKEN'):
            headers['Authorization'] = f'Bearer {token}'
    for i in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=20) as r:
                return r.read().decode('utf-8')
        except OSError:
            if i == 2:
                raise
            time.sleep(2 ** (i + 1))


class Calendar(HTMLParser):
    """Match each visible day to its accessible tooltip, independent of DOM order."""
    def __init__(self):
        super().__init__()
        self.cells = {}
        self.labels = {}
        self.keys = []
        self.label = ''

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'data-date' in a and 'data-level' in a:
            self.cells[date.fromisoformat(a['data-date'])] = a
        if tag == 'tool-tip':
            self.keys = [a[k] for k in ('id', 'for') if k in a]
            self.label = ''

    def handle_data(self, data):
        if self.keys:
            self.label += data

    def handle_endtag(self, tag):
        if tag == 'tool-tip':
            for k in self.keys:
                self.labels[k] = self.label.strip()
            self.keys = []

    def days(self):
        results = []
        for day, a in sorted(self.cells.items()):
            label = (self.labels.get(a.get('aria-labelledby')) or self.labels.get(a.get('id'))
                     or a.get('aria-label') or a.get('title', ''))
            match = re.match(r'(No|[0-9,]+)\s+contributions?\b', label, re.I)
            if not match:
                raise ValueError(f'Missing contribution count for {day}. Check GitHub markup.')
            n = match[1].lower().replace(',', '')
            count = 0 if n == 'no' else int(n)
            level = int(a['data-level'])
            if level not in range(5) or bool(level) != bool(count):
                raise ValueError(f'Inconsistent contribution level on {day}')
            results.append((day, count, level))
        return results


def read_calendar():
    # This HTML also reflects contributions whose counts the owner made public.
    # No credentials, private repository names or private activity are requested.
    parser = Calendar()
    parser.feed(read_url(f'https://github.com/users/{LOGIN}/contributions'))
    parser.close()
    days = parser.days()
    today = datetime.now(timezone.utc).date()
    if (not 360 <= len(days) <= 373 or abs((days[-1][0] - today).days) > 2
            or (days[-1][0] - days[0][0]).days + 1 != len(days)):
        raise ValueError('Incomplete or stale calendar. Keeping the previous graphics.')
    return days


def languages():
    result = Counter()
    for page in range(1, 101):
        url = f'https://api.github.com/users/{LOGIN}/repos?type=owner&per_page=100&page={page}'
        repos = json.loads(read_url(url, api=True))
        if not isinstance(repos, list):
            raise ValueError('GitHub repository list unavailable')
        for r in repos:
            if (not r['fork'] and not r['private'] and r['name'].lower() != LOGIN
                    and r['owner']['login'].lower() == LOGIN and r['language']):
                result[r['language']] += 1
        if len(repos) < 100:
            break
    if not result:
        raise ValueError('Missing primary languages. Keeping the previous graphics.')
    return result


def label(x, y, size, value, color=PAPER, weight=400, mono=False, spacing=0, align='start'):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{align}" '
            f'font-family="{MONO if mono else SANS}" font-weight="{weight}" '
            f'letter-spacing="{spacing}">{escape(str(value))}</text>')


def rect(x, y, w, h, color, r=0, extra=''):
    return (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" '
            f'rx="{r}" fill="{color}"{extra}/>')


def svg(title, desc, h, contents, style=''):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {h}" '
            f'width="1000" height="{h}" role="img" aria-labelledby="title desc">\n'
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(desc)}</desc>\n'
            f'<style>{style}</style>\n' + rect(0, 0, 1000, h, INK, 13)
            + '\n' + '\n'.join(contents) + '\n</svg>\n')


def weeks_for(days):
    first = days[0][0]
    sunday = first - timedelta(days=(first.weekday()+1) % 7)
    weeks = defaultdict(list)
    for item in days:
        weeks[(item[0] - sunday).days // 7].append(item)
    return list(weeks.values())


def totals(days):
    streak = max((sum(1 for _ in g) for k, g in
                  groupby(days, lambda d: d[1] > 0) if k), default=0)
    return sum(n for _, n, _ in days), sum(n > 0 for _, n, _ in days), streak


def bonsai(weekly):
    """A winter maple. Each branch carries a group of consecutive weeks.
    A taller, brighter clump represents a busier week. No bitmap dependencies.
    """
    rng = random.Random(1249)
    layers = defaultdict(dict)

    def dot(x, y, color, layer=-1):
        if 0 <= x <= 131 and 0 <= y < 84:
            layers[layer][x, y] = color

    def block(x, y, w, h, color, layer=-1):
        for row in range(y, y+h):
            for col in range(x, x+w):
                dot(col, row, color, layer)

    def stroke(points, color, layer=-1):
        for (x,y,w), (u,v,t) in zip(points, points[1:]):
            n = max(abs(x-u),abs(y-v),1) * 2
            for i in range(n+1):
                k = i/n
                s = max(1, round(w+(t-w)*k))
                block(round(x+(u-x)*k)-s//2,round(y+(v-y)*k)-s//2,s,s,color,layer)

    for _ in range(54):
        dot(rng.randrange(5,131),rng.randrange(3,57),rng.choice(['#235748','#47845d','#254e42']))
    # A low sun and two banks of stylised clouds.
    for y in range(10,57):
        r = round(math.sqrt(max(0, 23**2-(y-33)**2)))
        block(85-r,y,2*r+1,1,('#006e52' if y<37 else '#00523f') if y%9!=0 or y<44 else INK)
    for x,y,w in [(90,25,31),(95,26,18),(103,23,14),(12,19,26),(19,18,14),(5,21,16),
                  (76,45,46),(80,43,32),(30,30,27),(108,46,20)]:
        block(x,y,w,1,'#003428')
    for start,color,edge in [(53,'#003529','#03523d'),(60,'#01241c','#0f4a35')]:
        for x in range(4,132):
            h = round(start+3*math.sin(x*.21)+2*math.sin(x*.42)+rng.random()*2-abs(62-x)*.06)
            for y in range(h,68):
                if x > rng.randrange(1,22) and y<68-rng.randrange(0,4):
                    dot(x,y,edge if y==h else color)

    # Branch widths taper along their control points.
    dark, bark, light, glint = '#02120c','#346d54','#73b990','#c0edd0'
    limbs = [
        [(58,64,12),(65,59,10),(68,55,9),(67,51,8),(55,46,7),(51,41,7),
         (54,37,6),(70,32,5),(73,28,4),(72,25,3),(64,20,2),(65,13,1)],
        [(65,56,5),(76,51,4),(81,44,3),(97,41,2),(103,36,1)],
        [(80,46,3),(79,42,2),(72,40,1)],
        [(94,42,2),(100,44,1),(108,43,1)],
        [(56,47,4),(45,47,4),(38,44,3),(30,45,2),(21,40,1)],
        [(40,45,2),(31,40,2),(30,36,1)],
        [(53,40,4),(44,35,3),(38,34,2),(35,29,2),(28,26,1)],
        [(43,35,2),(48,29,1),(47,26,1)],
        [(59,36,3),(58,31,2),(54,25,2),(46,22,1)],
        [(71,30,3),(87,32,2),(94,27,2),(101,23,1)],
        [(87,32,2),(84,27,1),(86,24,1)],
        [(72,25,2),(76,22,1),(80,16,1)],
        [(57,63,6),(47,65,3),(39,66,1)],[(60,62,6),(68,64,3),(80,66,1)]]
    for branch in limbs:
        stroke([(x,y,w+2) for x,y,w in branch],dark)
    for branch in limbs:
        stroke(branch, bark)
        stroke([(x-w//3,y-w//3,max(1,w//4)) for x,y,w in branch],light)
    stroke([(53,63,2),(61,58,2),(64,54,1),(62,51,1),(53,47,1)],glint)
    stroke([(51,41,1),(54,37,1),(67,33,1)],glint)
    stroke([(60,63,3),(69,56,2),(69,52,1)],dark)
    stroke([(66,60,2),(71,55,1),(70,51,1)],light)
    # Stone slab, moss, and a footed blue ceramic pot.
    for x,y,w,col in [(12,76,111,'#115a49'),(30,77,64,'#083d2f'),(36,78,74,'#002b22'),
                       (26,75,26,light),(75,75,32,bark),(33,79,25,bark)]:
        block(x,y,w,1,col)
    for x in range(36,89):
        h = rng.randint(0,2)+max(0,round(3-abs(x-58)/5))
        block(x,67-h,1,h,dark)
        if rng.random()<.6:
            dot(x,67-h,rng.choice([light,glint,'#2d896e']))
    for x in (42,75):
        block(x,72,8,3,'#007252')
        block(x,74,6,1,light)
    for y in range(67,74):
        r = 25-(y-67)
        block(62-r,y,r*2,1,'#005240')
        block(62-r,y,r,1,'#008a62')
        block(62-r+2,y,3,1,'#66d38c')
    block(34,66,56,3,'#0e412f')
    block(34,66,56,1,glint)
    block(34,67,52,1,'#00b976')
    block(41,71,42,1,'#66d38c')
    block(45,72,34,1,'#003f2e')

    # Positions, span and height of the eight pads of foliage.
    pads = [(25,39,15,5,7),(98,39,16,5,7),(68,39,10,4,5),(34,27,17,5,8),
            (93,25,16,5,7),(48,20,14,5,6),(76,17,14,4,6),(62,11,14,4,len(weekly)-46)]
    scale = max(1,max(weekly))
    index = 0
    for cx,cy,rx,ry,n in pads:
        for j in range(n):
            volume = weekly[index]
            level = math.sqrt(volume/scale)
            k = 2*j/(n-1)-1
            x0 = cx+round(k*rx)
            y0 = cy+round(ry*k*k)+rng.randint(-1,1)
            rad = 3+round(3*level)
            for x in range(x0-rad-1,x0+rad+2):
                t = abs(x-x0)
                top = y0-round((rad+1)*math.sqrt(max(0,1-(t/(rad+1))**2)))+rng.randint(-1,1)
                bottom = y0+1+rng.randint(-1,1)
                for y in range(top,bottom+1):
                    f = (y-top)/max(1,bottom-top)+rng.uniform(-.28,.27)-level*.28
                    palette = ['#c4eec5','#83dd9b','#0cc483','#009a68','#00644b','#003f30']
                    c = palette[max(0,min(5,round(1.5+f*4)))] if volume else '#004337'
                    if rng.random()>.08:
                        dot(x,y,c,index)
                if rng.random()<.32:
                    dot(x,top-2,rng.choice([ACCENT,'#00a175','#ade8c1']),index)
            index += 1

    items = ['<g transform="translate(596 0) scale(3)" shape-rendering="crispEdges">']
    for layer,pixels in sorted(layers.items()):
        paths = defaultdict(list)
        for y, row in groupby(sorted((y,x,c) for (x,y),c in pixels.items()),lambda p:p[0]):
            x0=last=prev=None
            for _,x,c in row:
                if prev is not None and (x!=last+1 or c!=prev):
                    paths[prev].append(f'M{x0} {y}h{last-x0+1}v1H{x0}z')
                    x0=x
                if x0 is None:
                    x0=x
                prev,last=c,x
            paths[prev].append(f'M{x0} {y}h{last-x0+1}v1H{x0}z')
        if layer>=0:
            items.append(f'<g class="leaf" style="animation-delay:{layer*.049-4:.3f}s">')
        items.extend(f'<path fill="{c}" d="{"".join(p)}"/>' for c,p in paths.items())
        if layer>=0:
            items.append('</g>')
    for i,(x,y) in enumerate([(20,46),(36,30),(5,44),(91,47),(105,45),(112,29),(79,47),(44,52)]):
        items.append(rect(x,y,1.7,1,ACCENT if i%3 else '#b6e9b6',extra=f' class="petal" style="animation-delay:-{i*.69:.2f}s"'))
    return '\n'.join(items+['</g>'])


def overview(days):
    total, active, streak = totals(days)
    weekly = [sum(n for _,n,_ in w) for w in weeks_for(days)]
    period = ' — '.join(d.strftime('%d %b %Y').upper() for d in (days[0][0], days[-1][0]))
    body = [rect(36,32,9,9,ACCENT,1), label(58,44,19,period, MUTED,600,True,1.3)]
    for x,val,key in [(35,f'{total:,}','Contributions'),(260,str(active),'Active days'),(441,str(streak),'Best streak')]:
        body.append(label(x,114,57,val,PAPER,700,spacing=-2))
        body.append(label(x+1,145,22,key,MUTED,500))
    body.append(label(441+len(str(streak))*30+9,114,21,'days' if streak!=1 else 'day',PAPER,500))
    step = 538 / len(weekly)
    for i, n in enumerate(weekly):
        h = max(3,round(n / max(1,max(weekly))*52))
        body.append(rect(37+i*step,218-h,step*.71,h,'#004a35' if not n else ('#bfecc2' if h>33 else ACCENT),1))
    body.append(bonsai(weekly))
    style = """
    @media (max-width:580px) {
      text[font-size="19"] {font-size:25px}
      text[font-size="22"] {font-size:26px}
      text[font-size="21"] {font-size:23px}
    }
    @media (prefers-reduced-motion:no-preference) {
      .leaf {animation:grow 13s ease-in-out infinite}
      .petal {animation:fall 6.5s linear infinite}
      @keyframes grow {0%,3%{opacity:.08} 10%,77%{opacity:1} 96%,100%{opacity:.08}}
      @keyframes fall {0%{opacity:0;transform:translate(0,0)} 12%,71%{opacity:1}
          35%{transform:translate(-3px,7px)} 60%{transform:translate(2px,13px)}
          96%,100%{opacity:0;transform:translate(-5px,20px)}}
    }"""
    return svg(f'{total:,} contributions, {active} active days, {streak} days in the longest streak',
               f'{period}. Each bar shows a week. The maple grows one cluster of leaves per week.',
               252,body,style)


# Seven-pixel-wide strokes for the rain. Each symbol is encoded as nine rows.
# Embedded glyphs keep the artwork consistent without loading fonts or scripts.
GLYPHS = """
3e414345495161413e 08182808080808083e 3e410102040810207f 3e4101011e0101413e
02060a1222427f0202 7f4040407e0101413e 1e2040407e4141413e 7f0102040808101010
3e4141413e4141413e 3e4141413f0101023c 000008083e08080000 000041221408142241
10107f111111212246 08087f08083e040404 003e0808080808087f 00414141417f010101
007f01010202040830 00402010010102043a 007f01011f0101017f 004122140814224100
000008087f08081060 007f01020808102040 007f08080808102040 00007f01021c224100
00203e424202040870 007f02020a0a122240 00107f11101010100f 000101020408102040
00007f01010808087f 000101010202040830 003e00007f08081060 007f4141414141417f
0020207f2222242020 003e0202020202027f 0022207f2202020438 007f02040c14254101
000100017f01020418 00000000000000007f 004141412222141408 000008142241000000
00001c222a221c0000 007f10080402000000 003e003e003e000000 000840200802040810
000078080878080878 00042414147f040408 00007f08083e484830 000208107f10102040
""".split()


def symbols():
    definitions = []
    for i, item in enumerate(GLYPHS):
        pieces = []
        for y, row in enumerate(bytes.fromhex(item)):
            for run in re.finditer('1+', f'{row:07b}'):
                pieces.append(f'M{run.start()} {y}h{len(run[0])}v1H{run.start()}z')
        definitions.append(f'<path id="r{i}" d="{"".join(pieces)}"/>')
    return '<defs>' + ''.join(definitions) + '</defs>'


def matrix(days, langs):
    """Render an animated column per week and a permanent bar per calendar day."""
    weeks = weeks_for(days)
    step = 907 / len(weeks)
    left = 60
    levels = ['#0d2c20','#005f40','#008861','#1fac76','#63be8a']
    washes = ['#102e22','#007150','#13b174','#73da9e','#dff5ce']
    body = [symbols(), '<defs><radialGradient id="aura">'
            '<stop stop-color="#5fd588" stop-opacity=".45"/>'
            '<stop offset="1" stop-color="#00b379" stop-opacity="0"/>'
            '</radialGradient></defs>']
    last_month = -200
    for j,s in enumerate(['S','M','T','W','T','F','S']):
        body.append(label(27,65+j*26,16,s,'#84b19b',500,True))
    for col,week in enumerate(weeks):
        x = left + step*(col+.5)
        if ((col==0 and week[0][0].day<=10) or any(d.day==1 for d,_,_ in week)) and x>last_month+48 and x<941:
            body.append(label(round(x-7),31,18,week[-1][0].strftime('%b'),MUTED,500,True))
            last_month = x
        # Phase is a function of the Sunday. Adjacent columns seldom strike together.
        sunday = week[0][0]-timedelta(days=(week[0][0].weekday()+1)%7)
        rng = random.Random(sunday.toordinal())
        cycle = 13/rng.choice([3,4,4,5,5,6])
        start = rng.random()
        stride = rng.choice([.052,.060,.069])
        for dt,n,level in week:
            row=(dt.weekday()+1)%7
            y=52+26*row
            # Base symbols vary deterministically with day and contribution count.
            a = (dt.toordinal()*41 + n*13) % len(GLYPHS)
            b = (a+rng.randrange(1,len(GLYPHS))) % len(GLYPHS)
            delay = -((start - row*stride)%1)*cycle
            body.append(f'<g class="day" data-day="{dt}" data-level="{level}" transform="translate({x:.3f} {y})">'
                        f'<title>{dt} • {n} contribution{"s" if n!=1 else ""}</title>'
                        f'<use xlink:href="#r{a}" transform="translate(-5.95 -1.65) scale(1.7)" fill="{levels[level]}"/>'
                        f'<g class="drop" opacity="0" style="animation-duration:{cycle:.6f}s;animation-delay:{delay:.6f}s">'
                        f'<rect x="-8" y="-4" width="16" height="20" fill="{INK}"/>'
                        '<ellipse cx="0" cy="6" rx="12" ry="15" fill="url(#aura)"/>'
                        f'<use xlink:href="#r{b}" transform="translate(-5.95 -1.65) scale(1.7)"/></g>'
                        f'<rect x="-5.95" y="18.4" width="11.9" height="2.5" rx="1" fill="{washes[level]}"/></g>')
    body.append(label(60,264,17,'One week per column',MUTED,500,True))
    body.append(label(758,264,17,'Less',MUTED,500,True))
    for i,c in enumerate(washes):
        body.append(rect(811+i*20,252,15,12,c,2))
    body.append(label(921,264,17,'More',MUTED,500,True))
    pairs=sorted(langs.items(),key=lambda p:(-p[1],p[0]))
    if len(pairs)>3 or any(len(k)>12 for k,n in pairs):
        keep=[(k,n) for k,n in pairs if len(k)<=12][:2]
        pairs=keep+[('Other',sum(langs.values())-sum(n for k,n in keep))]
    body += [rect(34,286,932,1,'#1e3c31'), label(34,327,22,'Primary languages',PAPER,600)]
    keys=['#00af73','#9ae199','#cdefdd']
    x=966
    for (k,n),c in reversed(list(zip(pairs,keys))):
        name=f'{k} ×{n}'
        font=min(22,int(820/max(1,sum(len(k)+len(str(n))+2 for k,n in pairs))))
        body.append(label(x,327,font,name,PAPER,500,True,align='end'))
        x-=.63*font*len(name)+21
        body.append(rect(x,314,12,12,c,3))
        x-=34
    x=34
    for (_,n),c in zip(pairs,keys):
        w=n/sum(langs.values())*935
        body.append(rect(x,347,max(.5,w-3),8,c,2))
        x+=w

    # The only animated group uses an opaque backing. The activity bar stays put.
    style="""
      @media (max-width:580px) {
        text[font-size="18"] {font-size:22px}
        text[font-weight="600"] {font-size:25px}
      }
      @media (prefers-reduced-motion:no-preference) {
        .drop {animation-name:rain;animation-iteration-count:infinite;animation-timing-function:linear}
        @keyframes rain {
          0%,4.8% {fill:#f8fdf5;opacity:1}
          7.5% {fill:#ade69f;opacity:1}
          14% {fill:#2fce84;opacity:.92}
          22% {fill:#009a6d;opacity:.55}
          31%,99% {fill:#00785c;opacity:0}
          100% {fill:#f8fdf5;opacity:1}
        }
      }
    """
    summary=', '.join(f'{k} {n}' for k,n in pairs)
    desc=(f'{days[0][0]} through {days[-1][0]}. Each column is a week, Sunday at the top. '
          f'Brighter bars under the falling symbols mean more daily contributions. '
          f'Public projects by primary language, excluding forks and profile. {summary}.')
    return svg('Contribution Matrix',desc,384,body,style).replace(
        '<svg xmlns=', '<svg xmlns:xlink="http://www.w3.org/1999/xlink" xmlns=', 1)


def write_assets(days, langs):
    files = {'bonsai.svg': overview(days), 'matrix.svg': matrix(days, langs)}
    for content in files.values():
        ET.fromstring(content)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (OUT/name).write_text(content,encoding='utf-8',newline='\n')
    print('Profile updated through',days[-1][0],totals(days),dict(langs))


if __name__ == '__main__':
    write_assets(read_calendar(),languages())
