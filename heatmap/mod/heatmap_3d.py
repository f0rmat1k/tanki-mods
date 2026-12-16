# -*- coding: utf-8 -*-
"""Scene projection for visible vehicle maps. Python 2.7, client 1.47.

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
PROBE_PERIOD = 0.12
# Interior of the hull and turret, in fractions along each bounding box axis.
PROBES = ((1, .5, .56, .5), (2, .5, .67, .5),
          (1, .18, .45, .5), (1, .82, .45, .5),
          (1, .5, .55, .18), (1, .5, .55, .82))


class Surface(object):
    """Numeric snapshot for one pass. XY are metres on the camera's projection
    plane, Z is distance along its forward axis. No extra collision queries."""

    def __init__(self, target, view, step):
        self.view = view
        self.step = step
        self.gaps = []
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

    def hit(self, part, index, nx, ny, z, obscured=False):
        # A cell goes to exactly one layer, never to a full-screen duplicate.
        if obscured:
            self.gaps.append(index)
        elif part in self.samples:
            self.samples[part].append((index, nx * z, ny * z, z))

    def patches(self, codes):
        """Sparse screen layer. Use the final codes, including overlap seams."""
        if not self.gaps:
            return None
        cells = bytearray(len(codes))
        for index in self.gaps:
            cells[index] = codes[index]
        return cells

    def _point(self, inv, x, y, z):
        v = self.view
        return inv.applyPoint(Math.Vector3(*[
            v.pos[i] + v.right[i] * x + v.up[i] * y + v.fwd[i] * z for i in xrange(3)]))

    def textures(self, codes, palette, encode, result, columns=0):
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
            source = [-1] * (side * side) if columns else None
            for n, (idx, x, y, z) in enumerate(hits):
                col = left + int(.5 + (x - x0) / pitch)
                row = top + int(.5 + (y1 - y) / pitch)
                k = row * side + col
                if z < depths[k]:
                    pixels[k], depths[k] = codes[idx], z
                    if columns:
                        source[k] = idx
                if not n & 127:
                    yield
            # Perspective stretches the far side of a sloped plate. Cover a
            # one-texel crack only between adjacent *measured* cells of the
            # same part. Never cross an unseen cell or a depth break.
            if columns:
                for j in xrange(top, top + height):
                    begin = j * side + left
                    for k in xrange(begin, begin + width):
                        if pixels[k]:
                            continue
                        a, b = k - 1, k + 1
                        if (source[a] < 0 or source[b] != source[a] + 1 or
                                source[b] % columns == 0):
                            a, b = k - side, k + side
                            if source[a] < 0 or source[b] != source[a] + columns:
                                continue
                        if abs(depths[a] - depths[b]) < 3. * pitch:
                            pixels[k] = pixels[a if depths[a] <= depths[b] else b]
                    if not j & 7:
                        yield
            rows = [palette[0] * side] * side
            pick = palette.__getitem__
            for j in xrange(top, top + height):
                rows[j] = b''.join(map(pick, pixels[j * side:(j + 1) * side]))
                if not j & 15:
                    yield
            inv = self.inverse[part]
            start = self._point(inv, cx, cy, z0 - MARGIN)
            end = self._point(inv, cx, cy, z1 + MARGIN)
            up = inv.applyVector(Math.Vector3(*self.view.up))
            # Avoid sub-32px source images for thin parts and distant targets.
            # Repeat texels exactly, preserving their world-space footprint.
            if side < 32:
                repeat = 32 // side
                rows = [b''.join(row[i:i + 4] * repeat for i in xrange(0, len(row), 4))
                        for row in rows]
                rows = [row for row in rows for _ in xrange(repeat)]
                side = 32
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
        self.auto = False
        self.probe_id = self.probe_mask = None
        self.next_probe = 0.
        self.probe_failed = False
        self.trace_failed = False
        self.failed_id = None
        self.retry_at = 0.

    def secondary(self):
        peer = Projector(self.log)
        peer.auto = self.auto
        peer.colours = self.colours
        return peer

    def handoff(self, peer):
        """Move live decals with the vehicle when it gains or loses focus.
        No duplicate node attachments, engine calls or sharing of active jobs."""
        assert not peer.layers and self.space == peer.space
        peer.target_id, self.target_id = self.target_id, None
        peer.layers, self.layers = self.layers, {}
        peer.probe_id, self.probe_id = self.probe_id, None
        peer.probe_mask, self.probe_mask = self.probe_mask, None
        peer.next_probe = self.next_probe

    def _visual(self, a, b):
        try:
            return BigWorld.collideSegment(self.space, a, b, 0) is not None
        except Exception as error:
            self.probe_failed = True
            self.log('visual probe unavailable, using physical cover: %s' % error)
            return True

    def cell(self, cover, a, b, kinetic):
        # Mask 0 includes the physical scene (128) and visual-only objects.
        # On an open ray there is no second engine call.
        if not self.probe_failed and not self._visual(a, b):
            return 0, False
        crossed = cover.trace(self.space, a, b, kinetic)
        return crossed, crossed > 0 or (crossed == 0 and not self.probe_failed)

    def changed(self, target_id, corners, view, now, cover):
        """Revisit stationary scenery. Probes can request a new grid but never
        change renderer or discard decals on the strength of a few samples."""
        if self.failed_id == target_id and now >= self.retry_at:
            self.failed_id = None
            return True
        same = target_id == self.probe_id
        if self.trace_failed or (same and now < self.next_probe):
            return False
        self.next_probe = now + PROBE_PERIOD
        visual = not self.probe_failed
        origin = Math.Vector3(*view.pos)
        mask = 0
        for bit, (part, x, y, z) in enumerate(PROBES):
            base = part * 8
            if base + 8 > len(corners):
                continue
            a, b, c, d = (corners[base + k] for k in (0, 4, 2, 1))
            point = Math.Vector3(*[a[i] + x * (b[i] - a[i]) + y * (c[i] - a[i])
                                   + z * (d[i] - a[i]) for i in xrange(3)])
            try:
                crossed, patch = self.cell(cover, origin, point, cover.kinetic)
            except Exception:
                self.trace_failed = True
                return True
            # A solid obstruction can appear behind a visual-only fence
            # while the broad collision mask remains exactly the same.
            state = 0 if crossed < 0 else (2 + crossed if patch else 1)
            mask |= state << (3 * bit)
        changed = same and self.probe_mask != mask
        self.probe_id, self.probe_mask = target_id, mask
        # If the visual mask is unavailable, physical traces still notice a
        # disappearing destructible on a completely stationary target.
        return changed or (visual and self.probe_failed)

    def unavailable(self, target_id, error):
        self.clear()
        self.failed_id = target_id
        self.retry_at = BigWorld.time() + 2.
        self.log('vehicle %s: temporary 2D fallback: %s' % (target_id, error))

    def begin(self, target, view, step):
        if not self.auto:
            return Surface(target, view, step)
        if self.failed_id == target.id and BigWorld.time() < self.retry_at:
            return None
        try:
            self.failed_id = None
            return Surface(target, view, step)
        except Exception as error:
            self.unavailable(target.id, error)
            return None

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
