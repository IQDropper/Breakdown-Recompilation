"""Checks for tools/tex_extract.py that need no game files."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import tex_extract as t  # noqa: E402


class TexExtract(unittest.TestCase):
    def test_hash_empty_is_seed_mix(self):
        h, p, m = t.SEED, t.PRIME, t.M64
        want = ((h ^ ((h ^ 1) << 1) ^ ((h ^ 2) << 2) ^ ((h ^ 3) << 3)) * p) & m
        self.assertEqual(t.tex_hash(b''), want)

    def test_hash_changes_with_one_byte(self):
        a = bytes(64)
        b = bytes(63) + b'\x01'
        self.assertNotEqual(t.tex_hash(a), t.tex_hash(b))

    def test_unswizzle_square(self):
        # 4x4: x bit0 -> bit0, y bit0 -> bit1, x bit1 -> bit2, y bit1 -> bit3
        self.assertEqual(t.unswizzle_index(1, 0, 4, 4), 1)
        self.assertEqual(t.unswizzle_index(0, 1, 4, 4), 2)
        self.assertEqual(t.unswizzle_index(2, 0, 4, 4), 4)
        self.assertEqual(t.unswizzle_index(3, 3, 4, 4), 15)

    def test_unswizzle_wide_keeps_extra_x_bits_on_top(self):
        # 8x2: x0 y0 x1 x2
        self.assertEqual(t.unswizzle_index(0, 1, 8, 2), 2)
        self.assertEqual(t.unswizzle_index(4, 0, 8, 2), 8)
        idx = sorted(t.unswizzle_index(x, y, 8, 2) for x in range(8) for y in range(2))
        self.assertEqual(idx, list(range(16)))

    def test_p8_uses_palette_bgra(self):
        clut = bytes((10, 20, 30, 255)) + bytes((1, 2, 3, 4))
        img = bytes((1, 0, 0, 0))   # 2x2, swizzled order (0,0) (1,0) (0,1) (1,1)
        out = t.decode_p8(img, clut, 2, 2)
        self.assertEqual(out[0:4], bytes((1, 2, 3, 4)))
        self.assertEqual(out[4:8], bytes((10, 20, 30, 255)))

    def test_dxt1_solid_red(self):
        blk = struct.pack('<HHI', 0xF800, 0xF800, 0)   # both endpoints pure red, all texels index 0
        out = t.decode_dxt(blk, 4, 4, False)
        self.assertEqual(out[0:4], bytes((0, 0, 255, 255)))
        self.assertEqual(len(out), 64)

    def test_dxt5_alpha_endpoints(self):
        alpha = bytes((255, 0)) + bytes(6)              # every texel uses a0 = 255
        color = struct.pack('<HHI', 0x07E0, 0x07E0, 0)  # pure green
        out = t.decode_dxt(alpha + color, 4, 4, True)
        self.assertEqual(out[0:4], bytes((0, 255, 0, 255)))

    def test_level0_sizes(self):
        self.assertEqual(len(t.level0(bytes(100), 8, 8, 0x0B)), 64)
        self.assertEqual(len(t.level0(bytes(100), 8, 8, 0x0C)), 32)
        self.assertEqual(len(t.level0(bytes(100), 8, 8, 0x0F)), 64)

    def _run(self, types):
        """Run main() on a made-up game folder holding one 4x4 picture per image type; return (exit code, out dir)."""
        import tempfile
        root, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        body = b''
        for i, it in enumerate(types):
            img = bytes([i + 1]) * 16
            body += struct.pack('<IIIHHBBBBHH', 0x30 + len(img), 0, len(img), 0x30, 0, 0, 1, 0, it, 4, 4)
            body += bytes(0x30 - 24) + img
        data = b'TIM2' + bytes((4, 0)) + struct.pack('<H', len(types)) + bytes(8) + body
        os.makedirs(os.path.join(root, 'common'))
        with open(os.path.join(root, 'common', 'x.pak'), 'wb') as f:
            f.write(data)
        old_root, old_argv, old_out = t.ROOT, sys.argv, sys.stdout
        t.ROOT, sys.argv, sys.stdout = root, ['tex_extract.py', out], open(os.devnull, 'w')
        try:
            return t.main(), out
        finally:
            sys.stdout.close()
            t.ROOT, sys.argv, sys.stdout = old_root, old_argv, old_out

    def test_index_rows_equal_files_written(self):
        code, out = self._run([8, 12])
        rows = open(os.path.join(out, 'index.csv')).read().split()[1:]
        files = sorted(f for f in os.listdir(out) if f.endswith('.tga'))
        self.assertEqual(code, 0)
        self.assertEqual(sorted(r.split(',')[0] for r in rows), files)
        self.assertEqual(len(files), 2)
        self.assertFalse(os.path.exists(os.path.join(out, 'not_written.csv')))

    def test_unknown_type_is_not_listed_as_written(self):
        code, out = self._run([8, 3])
        rows = open(os.path.join(out, 'index.csv')).read().split('\n')[1:]
        files = sorted(f for f in os.listdir(out) if f.endswith('.tga'))
        self.assertEqual(code, 2)
        self.assertEqual(sorted(r.split(',')[0] for r in rows if r), files)
        self.assertEqual(len(files), 1)
        missed = open(os.path.join(out, 'not_written.csv')).read().split('\n')
        self.assertEqual(missed[0], 'name,source,image_type,reason')
        self.assertIn('_FF.tga,common/x.pak,3,', missed[1])


if __name__ == '__main__':
    unittest.main()
