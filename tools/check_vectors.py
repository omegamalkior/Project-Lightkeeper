"""Checks the frames saved by --dump-frame: do depth, constants and vectors really say where each pixel was a frame before?
Each pixel is looked up in the frame before it with several readings of the data; the right one gives the smallest difference.
Run: python -I tools/check_vectors.py runtime/frames/0.json    Needs numpy. The files are the user's game data: do not share them."""
import json, os, sys
import numpy as np

NO_OBJECT = 9  # the engine clears the vectors to a large value

def load(folder, p):
    raw = open(os.path.join(folder, os.path.basename(p['file'])), 'rb').read()
    w, h, f = p['width'], p['height'], p['format']
    if f == 122:  # B10G11R11
        v = np.frombuffer(raw, '<u4').reshape(h, w)
        def small(bits, m):  # 5 bits of exponent, m of mantissa, no sign
            e, x = bits >> m, bits & ((1 << m) - 1)
            return np.where(e == 0, x * 2.0 ** (-14 - m), (1 + x / (1 << m)) * 2.0 ** (e.astype(int) - 15))
        return np.stack([small(v & 2047, 6), small(v >> 11 & 2047, 6), small(v >> 22, 5)], -1).astype('f4')
    kind, n = {83: ('<f2', 2), 97: ('<f2', 4), 76: ('<f2', 1), 100: ('<f4', 1), 126: ('<f4', 1), 130: ('<f4', 1), 37: ('u1', 4)}[f]
    v = np.frombuffer(raw, kind).reshape(h, w, n).astype('f4')
    return v / 255 if f == 37 else v

def sample(im, u, v):  # bilinear, at texture coordinates
    h, w = im.shape[:2]
    x, y = np.clip(u * w - 0.5, 0, w - 1.001), np.clip(v * h - 0.5, 0, h - 1.001)
    i, j = x.astype(int), y.astype(int)
    a, b = (x - i)[..., None], (y - j)[..., None]
    return (im[j, i] * (1 - a) + im[j, i + 1] * a) * (1 - b) + (im[j + 1, i] * (1 - a) + im[j + 1, i + 1] * a) * b

def main(path):
    folder, frames = os.path.dirname(path), json.load(open(path))['frames']
    data = []
    for k, f in enumerate(frames):
        missing = [n for n in ('colour', 'linear_depth', 'velocity', 'depth') if n not in f] + ([] if len(f['constants']) == 41 else ['constants'])
        if missing:
            sys.exit('frame %d has no %s' % (k, ', '.join(missing)))
        data.append(dict(c=np.array(f['constants']), **{n: load(folder, f[n]) for n in ('colour', 'linear_depth', 'velocity', 'depth')}))
        print('frame %d: %s' % (k, ', '.join('%s %dx%d format %d' % (n, f[n]['width'], f[n]['height'], f[n]['format']) for n in f if n != 'constants')))
    good = True
    for k in range(1, len(data)):
        now, was = data[k], data[k - 1]
        c, h, w = now['c'], *now['colour'].shape[:2]
        if now['velocity'].shape[:2] != (h, w) or now['depth'].shape[:2] != (h, w):
            sys.exit('the pictures do not have the same size')
        jitter, before = c[36:38], was['c'][36:38]
        print('\nframe %d: sizes %s, jitter %s, blend %s' % (k, c[4:8], jitter, c[38:41]))
        u, v = np.meshgrid((np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h)
        z = now['linear_depth'][..., 0]
        z = z if z.shape == (h, w) else sample(now['linear_depth'], u, v)[..., 0]
        point = (c[32:35] + u[..., None] * c[24:27] + v[..., None] * c[28:31]) * z[..., None] + c[0:3]
        clip = point @ c[8:24].reshape(4, 4)[:, :3].T + c[8:24].reshape(4, 4)[:, 3]
        camera = np.stack([clip[..., 0] / clip[..., 3] * 0.5 + 0.5 - u, 0.5 - clip[..., 1] / clip[..., 3] * 0.5 - v], -1)
        vel = now['velocity'][..., :2]
        objects = np.abs(vel).max(-1) < NO_OBJECT
        # the lens and the planes, from the constants and from both depths
        middle = c[32:35] + (c[24:27] + c[28:31]) / 2
        fov = 2 * np.degrees(np.arctan(np.linalg.norm(c[28:31]) / 2 / np.linalg.norm(middle)))
        d = now['depth'][..., 0]
        ok = (d > 0) & (z > 0) & np.isfinite(z)
        b, a = np.polyfit(1 / z[ok], d[ok], 1)
        far = '%.0f' % (-b / a) if a < -1e-9 else 'none'
        print('  vertical angle %.1f degrees, length of the central ray %.4f; depth = %.3g + %.4g / distance (near %.3g, far %s), largest error %.2g'
              % (fov, np.linalg.norm(middle), a, b, b / (1 - a), far, np.abs(a + b / z[ok] - d[ok]).max()))
        print('  pixels of moving objects: %.2f %%; camera moves pixels by %.2f (median), objects by %.2f' %
              (objects.mean() * 100, np.median(np.hypot(camera[..., 0] * w, camera[..., 1] * h)), np.median(np.hypot(vel[..., 0] * w, vel[..., 1] * h)[objects]) if objects.any() else 0))
        def difference(m, area, sign=0):
            su, sv = u + m[..., 0] + sign * (before[0] - jitter[0]) / w, v + m[..., 1] + sign * (before[1] - jitter[1]) / h
            inside = area & (su > 0.01) & (su < 0.99) & (sv > 0.01) & (sv < 0.99)
            return float(np.abs(sample(was['colour'], su, sv) - now['colour'])[inside].mean()) * 1000 if inside.any() else float('nan')
        rest, none = ~objects, np.zeros_like(camera)
        def report(title, area, readings):
            print('  ' + title)
            values = {n: difference(m, area, s) for n, m, s in readings}
            for n, x in values.items():
                print('    %-44s %7.2f%s' % (n, x, '  <- smallest' if x == np.nanmin(list(values.values())) else ''))
            return min(values, key=values.get)
        best = report('where only the camera moves (difference x 1000):', rest, [
            ('no vectors', none, 0), ('camera, jitter + down and right', camera, 1), ('camera, jitter ignored', camera, 0), ('camera, jitter turned', camera, -1), ('camera turned', -camera, 1)])
        good &= best.startswith('camera, jitter +')
        if objects.any():
            best = report('moving objects:', objects, [
                ('no vectors', none, 0), ('camera only', camera, 1), ('the vectors: was minus is', vel, 1), ('the vectors turned', -vel, 1), ('the vectors plus the camera', vel + camera, 1),
                ('the vectors, y turned', vel * [1, -1], 1)])
            good &= best == 'the vectors: was minus is'
    print('\n' + ('OK: everything reads as FSR 3.1 needs it.' if good else 'NOT as expected: see which reading is the smallest.'))
    return 0 if good else 1

if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
