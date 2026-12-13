import importlib.util
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

path = Path(__file__).resolve().parents[1] / '.github/scripts/snake_counter.py'
spec = importlib.util.spec_from_file_location('snake_counter', path)
counter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(counter)

SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="-16 -32 96 192" width="96" height="192"><style>.c{animation:none 10000ms linear infinite}@keyframes c0{9.98%{fill:var(--c1)}10%,100%{fill:var(--ce)}}.c.c0{fill:var(--c1);animation-name:c0}@keyframes c1{19.98%{fill:var(--c2)}20%,100%{fill:var(--ce)}}.c.c1{fill:var(--c2);animation-name:c1}@keyframes c2{29.98%{fill:var(--c3)}30%,100%{fill:var(--ce)}}.c.c2{fill:var(--c3);animation-name:c2}@keyframes c3{39.98%{fill:var(--c4)}40%,100%{fill:var(--ce)}}.c.c3{fill:var(--c4);animation-name:c3}</style><rect class="c c0" x="2" y="2"/><rect class="c c1" x="2" y="18"/><rect class="c c2" x="2" y="34"/><rect class="c c3" x="2" y="50"/><rect class="c" x="2" y="66"/></svg>'''
LEVELS=['FIRST_QUARTILE','SECOND_QUARTILE','THIRD_QUARTILE','FOURTH_QUARTILE']
WEEKS=[{'contributionDays':[{'date':f'2026-01-0{i+1}','weekday':i,'contributionCount':n,'contributionLevel':LEVELS[i]} for i,n in enumerate((30,20,15,25))]}]

class CounterTests(unittest.TestCase):
    def test_actual_counts_and_exact_event_times(self):
        result, steps = counter.add_counter(SVG,WEEKS)
        self.assertEqual([s['cumulative'] for s in steps],[30,50,65,90])
        self.assertEqual([s['percent'] for s in steps],[10,20,30,40])
        root=ET.fromstring(result)
        texts=root.findall('{http://www.w3.org/2000/svg}text')
        self.assertEqual([node.text for node in texts],['Contributions collected','0','30','50','65','90'])
        self.assertIn('0%{opacity:1}10%{opacity:0}',result)
        self.assertIn('40%{opacity:1}100%{opacity:1}',result)
        self.assertIn('10000ms steps(1,end) infinite',result)
        self.assertEqual(root.get('viewBox'),'-16 -100 96 260')

    def test_mismatch_and_duplicate_square_fail_closed(self):
        duplicate=SVG.replace('</svg>','<rect class="c c0" x="2" y="2"/></svg>')
        with self.assertRaises(ValueError): counter.add_counter(duplicate,WEEKS)
        wrong=[{'contributionDays':[dict(day) for day in WEEKS[0]['contributionDays']]}]
        wrong[0]['contributionDays'][0]['contributionCount']=0
        with self.assertRaises(ValueError): counter.add_counter(SVG,wrong)

    def test_repeated_snake_visits_do_not_count_a_square_twice(self):
        repeated_path = SVG.replace('</style>', '@keyframes s0{10%{transform:translate(0px,0px)}50%{transform:translate(0px,0px)}}</style>')
        _, steps = counter.add_counter(repeated_path, WEEKS)
        self.assertEqual(sum(len(step['cells']) for step in steps), 4)
        self.assertEqual(steps[-1]['cumulative'], 90)

    def test_shared_timestamp_adds_counts_together(self):
        same_time = SVG.replace('19.98%{fill:var(--c2)}20%,100%', '9.98%{fill:var(--c2)}10%,100%')
        _, steps = counter.add_counter(same_time, WEEKS)
        self.assertEqual([step['cumulative'] for step in steps], [50, 65, 90])

    def test_explicit_light_and_dark_colors(self):
        light, _ = counter.add_counter(SVG, WEEKS)
        dark, _ = counter.add_counter(SVG, WEEKS, dark=True)
        self.assertIn('fill:#24292f', light)
        self.assertIn('fill:#e6edf3', dark)
        self.assertNotIn('prefers-color-scheme', light)

    def test_empty_squares_do_not_increment(self):
        single=SVG.replace('<rect class="c c3" x="2" y="50"/>','<rect class="c" x="2" y="50"/>')
        _, steps=counter.add_counter(single,WEEKS)
        self.assertEqual(steps[-1]['cumulative'],65)

    def test_private_or_changed_counts_are_rejected(self):
        public = {day['date']: day['contributionCount'] for day in WEEKS[0]['contributionDays']}
        counter.validate_public_calendar(WEEKS, public)
        public['2026-01-01'] = 29
        with self.assertRaises(ValueError):
            counter.validate_public_calendar(WEEKS, public)

    def test_missing_animation_or_existing_counter_rejected(self):
        with self.assertRaises(ValueError): counter.add_counter(SVG.replace('@keyframes c0','@keyframes missing'),WEEKS)
        with self.assertRaises(ValueError): counter.add_counter(SVG.replace('</svg>','<text>Contributions collected</text></svg>'),WEEKS)

if __name__ == '__main__': unittest.main()
