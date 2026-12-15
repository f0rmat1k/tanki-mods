# -*- coding: utf-8 -*-
"""Opt-in scene projection for the primary map. Python 2.7, client 1.47.

The client uses StickerModel to put a PNG from memory on a vehicle part. We
create separate sticker models, never editing the vehicle's own decorations.
Only the three parts used by VehicleStickers receive projected images.
"""
import time

import BigWorld
import Math


NODES = {1: 'hull', 2: 'turret', 3: 'Gun'}
PLANE_PROJECTION = 32   # VehicleStickers.StickerAttributes.IS_PLANE_PROJECTION
MAX_SIDE = 128
MARGIN = 0.25          # extend the projection segment past the sampled surface


class Surface(object):
    """Numeric snapshot for one pass. XY are metres on the camera's projection
    plane, Z is distance along its forward axis. No extra collision queries."""

    def __init__(self, target, view, step):
        self.view = view
        self.step = step
        self.samples = {}
        self.inverse = {}
        compound = target.appearance.compoundModel
        for part, name in NODES.iteritems():
            node = compound.node(name)
            if node is None:
                continue
            inv = Math.Matrix(node)
            inv.invert()
            self.inverse[part] = inv
            self.samples[part] = []
        if 1 not in self.inverse:
            raise ValueError('missing hull node')

    def hit(self, part, index, nx, ny, z):
        hits = self.samples.get(part)
        if hits is not None:
            hits.append((index, nx * z, ny * z, z))

    def _point(self, inv, x, y, z):
        v = self.view
        return inv.applyPoint(Math.Vector3(*[
            v.pos[i] + v.right[i] * x + v.up[i] * y + v.fwd[i] * z for i in xrange(3)]))

    def textures(self, codes, palette, encode, result):
        """Reproject actual hits, after occlusion and seams, into each part's own
        square image. A closer surface wins when two samples land on one texel."""
        for part, hits in self.samples.iteritems():
            if not hits:
                continue
            x0 = y0 = z0 = 1e9
            x1 = y1 = z1 = -1e9
            for n, (_, x, y, z) in enumerate(hits):
                if x < x0: x0 = x
                if x > x1: x1 = x
                if y < y0: y0 = y
                if y > y1: y1 = y
                if z < z0: z0 = z
                if z > z1: z1 = z
                if not n & 255:
                    yield
            extent = max(x1 - x0, y1 - y0)
            pitch = max(0.001, (z0 + z1) * 0.5 * self.step, extent / (MAX_SIDE - 4))
            # Keep a small set of texture dimensions. Anchor the first sample
            # on a texel centre on each axis, even for an odd-by-even grid.
            width = int(round((x1 - x0) / pitch)) + 1
            height = int(round((y1 - y0) / pitch)) + 1
            side = 8
            while side < max(width, height) + 2:
                side *= 2
            size = side * pitch
            left, top = (side - width) // 2, (side - height) // 2
            cx = x0 + (side * .5 - left - .5) * pitch
            cy = y1 - (side * .5 - top - .5) * pitch
            pixels, depths = bytearray(side * side), [1e9] * (side * side)
            for n, (idx, x, y, z) in enumerate(hits):
                col = left + int(.5 + (x - x0) / pitch)
                row = top + int(.5 + (y1 - y) / pitch)
                k = row * side + col
                if z < depths[k]:
                    pixels[k], depths[k] = codes[idx], z
                if not n & 127:
                    yield
            rows = [palette[0] * side] * side
            for j in xrange(top, top + height):
                rows[j] = b''.join(palette[c] for c in pixels[j * side:(j + 1) * side])
                if not j & 15:
                    yield
            inv = self.inverse[part]
            start = self._point(inv, cx, cy, z0 - MARGIN)
            end = self._point(inv, cx, cy, z1 + MARGIN)
            up = inv.applyVector(Math.Vector3(*self.view.up))
            result[part] = (encode(side, side, rows), start, end, size, up)
            yield


class Projector(object):
    """Independent stickers attached to nodes in the current space. A cancelled
    pass has no side effects until it hands all its images to show()."""

    def __init__(self, log, previous_cost=None):
        if not callable(getattr(BigWorld, 'StickerModel', None)):
            raise RuntimeError('BigWorld.StickerModel unavailable')
        self.log = log
        self.previous_cost = previous_cost
        self.space = BigWorld.player().spaceID
        self.target_id = None
        self.layers = {}
        self.updates = 0
        self.peak = 0.0

    def begin(self, target, view, step):
        return Surface(target, view, step)

    def _live(self):
        player = BigWorld.player()
        if getattr(player, 'spaceID', None) != self.space:
            return None
        return BigWorld.entities.get(self.target_id)

    def _remove(self, part):
        sticker, _, _ = self.layers.pop(part)
        try:
            target = self._live()
            if target is None or not getattr(target, 'isStarted', True):
                return
            node = target.appearance.compoundModel.node(NODES[part])
            if node is not None and sticker.attached:
                node.detach(sticker)
            sticker.clear()
        except Exception as error:
            self.log('3D release: %s' % error)

    def clear(self):
        for part in self.layers.keys():
            self._remove(part)
        self.target_id = None

    def show(self, target, images):
        if self.target_id != target.id:
            self.clear()
            self.target_id = target.id
        if self._live() is not target or not target.isAlive():
            raise ValueError('target or space changed')
        started = time.clock()
        model = target.appearance.compoundModel
        for part in self.layers.keys():
            if part not in images:
                self._remove(part)
        for part, (data, start, end, size, up) in images.iteritems():
            signature = (data, size, start.x, start.y, start.z, end.x, end.y, end.z,
                         up.x, up.y, up.z)
            if part in self.layers:
                sticker, handle, old = self.layers[part]
                if not sticker.attached:
                    raise RuntimeError('attachment changed')
                if signature == old:
                    continue
                sticker.delSticker(handle)
            else:
                node = model.node(NODES[part])
                link = model.getPartGeometryLink(part)
                if node is None or link is None:
                    raise ValueError('missing geometry for part %d' % part)
                sticker = BigWorld.StickerModel(self.space)
                sticker.setLODDistance(1000.0)
                sticker.setupSuperModel(link, Math.createIdentityMatrix())
                self.layers[part] = (sticker, None, None)
                node.attach(sticker)
                sticker.setAlpha(1.0)
            if sticker.setTextureData(data) is False:
                raise RuntimeError('texture rejected')
            handle = sticker.addSticker('', '', start, end, (size, size), up, PLANE_PROJECTION)
            if handle is None or handle < 0:
                raise RuntimeError('projection rejected for part %d' % part)
            self.layers[part] = (sticker, handle, signature)
        self.updates += 1
        elapsed = time.clock() - started
        self.peak = max(self.peak, elapsed)
        if self.updates == 1 or self.updates % 60 == 0 or elapsed >= .005:
            self.log('3D map: %d updates, parts %s, peak bind %.2f ms' %
                     (self.updates, sorted(images), self.peak * 1000))
            self.peak = 0.0
