import json
import os
import tempfile
import sys
import threading
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as web


class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.maps = os.path.join(self.tmp.name, 'maps')
        self.out = os.path.join(self.tmp.name, 'output')
        os.makedirs(self.maps)
        os.makedirs(self.out)
        self.patches = [patch.object(web, 'MAPS', self.maps), patch.object(web, 'OUT', self.out),
                        patch.object(web, 'osm', type('Osm', (), {'timestamp': '2025-01-01'})()),
                        patch.object(web, 'dem', object()),
                        patch.object(web, 'render', self.render_fake),
                        patch.object(web, 'render_weather', self.weather_fake),
                        patch.object(web, 'fingerprint', lambda osm, **req: self.fp.copy()),
                        patch.object(web, 'refresh_osm', lambda *a, **k: False)]
        for p in self.patches:
            p.start()
        web.job.update(state='idle', step='', map_id=None, result=None)
        self.fp = {'hash': 'same', 'features': 10, 'trails': 2, 'osm_date': '2025-01-01'}

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def render_fake(self, lat, lon, osm, dem, out_pdf, **req):
        with open(out_pdf, 'wb') as f:
            f.write(b'%PDF fake')
        return {'pdf': out_pdf, 'pngs': [], 'back_png': out_pdf, 'route_png': None, 'trails_png': None,
                'declination': 0, 'grid_mag_mils': 0, 'osm_date': '2025-01-01', 'corners': [], 'checkpoints': []}

    def weather_fake(self, osm, dem, out_pdf, **req):
        with open(out_pdf, 'wb') as f:
            f.write(b'%PDF weather')

    def make_map(self):
        return web.do_render(web.Req(lat=41.9, lon=21.4, title='Test map'))['map_id']

    def wait_job(self):
        for _ in range(100):
            j = web.get_job()
            if j['state'] != 'running':
                return j
            time.sleep(.02)
        self.fail('job did not finish')

    def test_render_persists_and_lists(self):
        mid = self.make_map()
        folder = os.path.join(self.maps, mid)
        self.assertTrue(os.path.isfile(os.path.join(folder, 'request.json')))
        self.assertTrue(os.path.isfile(os.path.join(folder, 'map_1.pdf')))
        with open(os.path.join(folder, 'meta.json'), encoding='utf8') as f:
            meta = json.load(f)
        self.assertEqual(meta['fingerprint']['hash'], 'same')
        self.assertEqual(web.maps_list()[0]['id'], mid)

    def test_weather_adds_pdf(self):
        mid = self.make_map()
        r = web.map_weather(mid)
        self.assertTrue(os.path.isfile(os.path.join(self.maps, mid, r['pdf'].split('/')[-1])))

    def test_same_fingerprint_only_weather(self):
        mid = self.make_map()
        web.map_update(mid)
        j = self.wait_job()
        self.assertEqual(j['state'], 'done')
        files = os.listdir(os.path.join(self.maps, mid))
        self.assertIn('map_1.pdf', files)
        self.assertTrue(any(x.startswith('weather_') for x in files))

    def test_changed_fingerprint_renders_map_two(self):
        mid = self.make_map()
        self.fp.update(hash='changed', features=14, trails=3)
        web.map_update(mid)
        self.assertEqual(self.wait_job()['state'], 'done')
        self.assertTrue(os.path.isfile(os.path.join(self.maps, mid, 'map_2.pdf')))

    def test_bad_id_is_404(self):
        with self.assertRaises(HTTPException) as ex:
            web.delete_map('../bad')
        self.assertEqual(ex.exception.status_code, 404)

    def test_second_update_while_running_is_409(self):
        mid = self.make_map()
        entered, release = threading.Event(), threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            release.wait(2)
            return False
        with patch.object(web, 'refresh_osm', slow):
            web.map_update(mid)
            self.assertTrue(entered.wait(1))
            with self.assertRaises(HTTPException) as ex:
                web.map_update(mid)
            self.assertEqual(ex.exception.status_code, 409)
            release.set()
            self.assertEqual(self.wait_job()['state'], 'done')


if __name__ == '__main__':
    unittest.main()
