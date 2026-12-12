import hashlib
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import zlib
from check_protected_pixels import inspect


def png(path, pixels, w=8, h=8):
    def chunk(name, value):
        return struct.pack('!I', len(value)) + name + value + struct.pack('!I', zlib.crc32(name + value))
    data = b''.join(b'\x00' + pixels[y * w * 4:(y + 1) * w * 4] for y in range(h))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', w, h, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(data)) + chunk(b'IEND', b''))


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe required')
class PreservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.a, self.b, self.m = [self.root / n for n in ['a.png', 'b.png', 'mask.png']]
        self.pixels = bytes([80, 90, 100, 255] * 64)
        png(self.a, self.pixels)
        self.mask = bytes([0, 0, 0, 255] * 32 + [255, 255, 255, 255] * 32)
        png(self.m, self.mask)
        self.sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()

    def run_check(self, regions=()):
        return inspect(self.a, self.b, self.m, self.sha(self.a), self.sha(self.m), regions)

    def test_inside_change_passes_and_reports_region(self):
        changed = bytearray(self.pixels)
        changed[40 * 4] = 81
        png(self.b, changed)
        r = self.run_check([('face', 0, 0, 8, 2)])
        self.assertTrue(r['passed'])
        self.assertEqual(r['changed_allowed_pixels'], 1)
        self.assertEqual(r['protected_regions'][0]['changed_pixels'], 0)

    def test_one_protected_pixel_rejects(self):
        changed = bytearray(self.pixels)
        changed[0] = 81
        png(self.b, changed)
        self.assertFalse(self.run_check()['passed'])

    def test_all_white_mask_rejects(self):
        png(self.m, bytes([255] * 256))
        png(self.b, self.pixels)
        with self.assertRaisesRegex(ValueError, 'edit_and_protected'):
            self.run_check()

    def test_changed_mask_hash_rejects(self):
        png(self.b, self.pixels)
        with self.assertRaisesRegex(ValueError, 'digest_mismatch'):
            inspect(self.a, self.b, self.m, self.sha(self.a), '0' * 64)

    def test_resized_candidate_is_not_aligned_implicitly(self):
        png(self.b, bytes([80, 90, 100, 255] * 32), 8, 4)
        with self.assertRaisesRegex(ValueError, 'dimension_mismatch'):
            self.run_check()

    def test_protected_region_cannot_overlap_edit_area(self):
        png(self.b, self.pixels)
        with self.assertRaisesRegex(ValueError, 'overlaps_edit_mask'):
            self.run_check([('background', 0, 0, 8, 8)])


if __name__ == '__main__':
    unittest.main()
