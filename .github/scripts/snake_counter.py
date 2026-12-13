"""Add an accurate contribution counter to Platane/snk SVGs.

The GitHub Action token must see the same daily counts as the unauthenticated
public profile. Fail closed when they differ, so private data is not published.
"""
import json
import os
import re
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

USERNAME = 'Sandeshkumar0'
SVG_NS = 'http://www.w3.org/2000/svg'

class PublicCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.days = {}
        self.tips = {}
        self.current = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'td' and attrs.get('data-date') and attrs.get('id'):
            self.days[attrs['id']] = attrs['data-date']
        if tag == 'tool-tip' and attrs.get('for', '').startswith('contribution-day-component'):
            self.current = attrs['for']
            self.tips[self.current] = ''
    def handle_data(self, data):
        if self.current is not None:
            self.tips[self.current] += data
    def handle_endtag(self, tag):
        if tag == 'tool-tip':
            self.current = None
    def counts(self):
        result = {}
        for identifier, date in self.days.items():
            value = self.tips.get(identifier, '').strip()
            if value.startswith('No contributions'):
                result[date] = 0
            else:
                match = re.match(r'^([\d,]+) contributions?\b', value)
                if not match:
                    raise ValueError('Public contribution calendar format is unsupported')
                result[date] = int(match.group(1).replace(',', ''))
        if len(result) < 365:
            raise ValueError('Public calendar is incomplete')
        return result


def fetch_calendar():
    token = os.environ.get('GITHUB_TOKEN')
    if not token:
        raise ValueError('GITHUB_TOKEN is required')
    query = '''query($login:String!){user(login:$login){contributionsCollection{contributionCalendar{weeks{contributionDays{date weekday contributionCount contributionLevel}}}}}}'''
    request = urllib.request.Request('https://api.github.com/graphql', data=json.dumps({'query': query, 'variables': {'login': USERNAME}}).encode(), headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'User-Agent': 'profile-snake-counter'}, method='POST')
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.load(response)
    if data.get('errors') or not data.get('data', {}).get('user'):
        raise ValueError('Could not fetch contribution calendar')
    weeks = data['data']['user']['contributionsCollection']['contributionCalendar']['weeks']
    public_request = urllib.request.Request('https://github.com/users/' + USERNAME + '/contributions', headers={'User-Agent':'profile-snake-counter', 'Accept-Language':'en-US,en;q=0.9'})
    with urllib.request.urlopen(public_request, timeout=30) as response:
        public_html = response.read().decode('utf-8')
    parser = PublicCalendar(); parser.feed(public_html)
    public = parser.counts()
    validate_public_calendar(weeks, public)
    return weeks


def validate_public_calendar(weeks, public):
    actual = {day['date']: day['contributionCount'] for week in weeks for day in week['contributionDays']}
    if actual != public:
        raise ValueError('GraphQL and public calendars differ; refusing to publish contribution counts')


def timeline(svg, weeks):
    root = ET.fromstring(svg)
    style = root.find('{%s}style' % SVG_NS)
    if style is None or not style.text:
        raise ValueError('Snake SVG has no supported animation style')
    css = style.text
    duration = re.search(r'\.c\{[^}]*animation:\s*none\s+([0-9.]+)ms\s+linear\s+infinite', css)
    if not duration:
        raise ValueError('Unsupported snake animation duration')
    rows = {}
    for x, week in enumerate(weeks):
        for day in week['contributionDays']:
            rows[(x, day['weekday'])] = day
    grouped = defaultdict(list)
    seen = set()
    levels = {'NONE':0,'FIRST_QUARTILE':1,'SECOND_QUARTILE':2,'THIRD_QUARTILE':3,'FOURTH_QUARTILE':4}
    for rect in root.findall('{%s}rect' % SVG_NS):
        classes = rect.get('class', '').split()
        if not classes or classes[0] != 'c' or len(classes) != 2:
            continue
        cls = classes[1]
        x, y = float(rect.get('x')), float(rect.get('y'))
        col, row = round((x - 2) / 16), round((y - 2) / 16)
        if abs(x - (col * 16 + 2)) > 0.01 or abs(y - (row * 16 + 2)) > 0.01:
            raise ValueError('Unsupported snake grid geometry')
        if (col, row) in seen:
            raise ValueError('Duplicate contribution square in SVG')
        seen.add((col, row))
        day = rows.get((col, row))
        if not day or day['contributionCount'] <= 0:
            raise ValueError('SVG and contribution calendar do not match')
        match = re.search(r'@keyframes\s+' + re.escape(cls) + r'\{(.*?)\}\.c\.' + re.escape(cls) + r'\{', css)
        if not match:
            raise ValueError('Unsupported cell animation format')
        block = match.group(1)
        color = re.search(r'fill:var\(--c([1-4])\)', block)
        eaten = re.search(r'([0-9.]+)%\s*,\s*100%\s*\{fill:var\(--ce\)', block)
        if not color or not eaten or int(color.group(1)) != levels.get(day['contributionLevel']):
            raise ValueError('SVG cell animation does not match calendar level')
        at = float(eaten.group(1))
        if not 0 < at < 100:
            raise ValueError('Unsupported cell consumption time')
        grouped[at].append({'date': day['date'], 'x': col, 'y': row, 'count': day['contributionCount']})
    total = 0
    steps = []
    for at, cells in sorted(grouped.items()):
        total += sum(cell['count'] for cell in cells)
        steps.append({'percent': at, 'cells': cells, 'cumulative': total})
    return float(duration.group(1)), steps


def add_counter(svg, weeks, dark=False):
    duration, steps = timeline(svg, weeks)
    root = ET.fromstring(svg)
    x, y, width, height = map(float, root.attrib['viewBox'].split())
    if 'Contributions collected' in svg:
        raise ValueError('Counter already exists')
    root.set('viewBox', f'{x:g} {y-68:g} {width:g} {height+68:g}')
    root.set('height', f'{height+68:g}')
    ET.register_namespace('', SVG_NS)
    # Distinct opacity keyframes avoid interpolation and restart at zero each cycle.
    label_color, value_color = ('#8b949e', '#e6edf3') if dark else ('#57606a', '#24292f')
    definitions = [f'.counter-label{{font:12px ui-monospace,monospace;fill:{label_color}}}.counter-value{{font:600 20px ui-monospace,monospace;fill:{value_color}}}@media(max-width:500px){{.counter-label{{font-size:22px}}.counter-value{{font-size:30px}}}}']
    snapshots = [(0.0, 0)] + [(step['percent'], step['cumulative']) for step in steps]
    right = x + width - 12
    ET.SubElement(root, f'{{{SVG_NS}}}text', {'class':'counter-label','x':f'{right:g}','y':f'{y-45:g}','text-anchor':'end'}).text = 'Contributions collected'
    for i, (start, value) in enumerate(snapshots):
        end = snapshots[i+1][0] if i+1 < len(snapshots) else 100.0
        frames = f'0%{{opacity:{1 if i == 0 else 0}}}'
        if i:
            frames += f'{start:g}%{{opacity:1}}'
        if end < 100:
            frames += f'{end:g}%{{opacity:0}}100%{{opacity:0}}'
        else:
            frames += '100%{opacity:1}'
        definitions.append(f'@keyframes contribution-counter-{i}{{{frames}}}.contribution-counter-{i}{{opacity:{1 if i == 0 else 0};animation:contribution-counter-{i} {duration:g}ms steps(1,end) infinite}}')
        ET.SubElement(root, f'{{{SVG_NS}}}text', {'class':f'counter-value contribution-counter-{i}','x':f'{right:g}','y':f'{y-13:g}','text-anchor':'end','aria-hidden':'true'}).text = str(value)
    extra = ET.SubElement(root, f'{{{SVG_NS}}}style')
    extra.text = ''.join(definitions)
    result = ET.tostring(root, encoding='unicode')
    ET.fromstring(result)
    return result, steps


def main():
    if len(sys.argv) < 2:
        raise SystemExit('Usage: snake_counter.py PATH [PATH ...]')
    weeks = fetch_calendar()
    for name in sys.argv[1:]:
        path = Path(name)
        updated, steps = add_counter(path.read_text(encoding='utf-8'), weeks, dark=path.stem.endswith('-dark'))
        # Docker-based generators may create root-owned files. Replace the file
        # atomically through its runner-owned directory instead of writing in place.
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
            temporary = output.name
            output.write(updated)
        try:
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        print(f'Validated {path}: {sum(len(step["cells"]) for step in steps)} consumed squares')

if __name__ == '__main__':
    main()
