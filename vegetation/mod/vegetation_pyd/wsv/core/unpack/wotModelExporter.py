import os, struct
from xml.sax.saxutils import escape
ROOT_PREFIX = struct.pack('<I', 1117867621)
SHADER_PATH = 'shaders/std_effects/lightonly_alpha.fx'

def _hexToBytes(value):
    try:
        return value.decode('hex')
    except AttributeError:
        return bytes.fromhex(value)

    return


VERTEX_HEADER = '78797a6e75767462000000000000000000000000000000000000c84200000000bb4c93b20000803fdfee8233f202501b0070686572653100617065310000703f4f000000'
VERTEX_HEADER = _hexToBytes(VERTEX_HEADER)
INDEX_HEADER = '6c6973740000000039000000000000000000000000000000000000000000000000000000000000000000000000dad116000000000000c84200000000bb4c93b25001000001000000'
INDEX_HEADER = _hexToBytes(INDEX_HEADER)

def exportColliderModel(modelPath, meshes, textureResourcePath, resourceBase=None):
    base = os.path.splitext(modelPath)[0]
    visualPath = base + '.visual'
    primitivesPath = base + '.primitives'
    if resourceBase is None:
        resourceBase = _resourceBaseFromPath(base)
    vertices, indices, mins, maxs = _meshesToExportData(meshes)
    _writePrimitives(primitivesPath, vertices, indices)
    _writeVisual(visualPath, textureResourcePath, mins, maxs)
    _writeModel(modelPath, resourceBase, mins, maxs)
    return {'model': modelPath,
       'visual': visualPath,
       'primitives': primitivesPath,
       'resourceBase': resourceBase,
       'vertices': (len(vertices)),
       'triangles': (len(indices) // 3),
       'bbox': {'min': mins, 'max': maxs}}


def writeColliderModel(modelPath, resourceBase, bbox):
    _writeModel(modelPath, resourceBase, bbox['min'], bbox['max'])
    return


def _resourceBaseFromPath(base):
    return base.replace('\\', '/')


def _meshesToExportData(meshes):
    vertices = []
    indices = []
    mins = [
     float('inf'), float('inf'), float('inf')]
    maxs = [float('-inf'), float('-inf'), float('-inf')]
    for mesh in meshes:
        for a, b, c in mesh.triangles:
            p0 = mesh.vertices[a]
            p1 = mesh.vertices[b]
            p2 = mesh.vertices[c]
            normal = _triangleNormal(p0, p1, p2)
            tangent = _fallbackTangent(normal)
            binormal = _normalize(_cross(normal, tangent), (0.0, 0.0, 1.0))
            for position in (p0, p1, p2):
                if len(vertices) >= 65535:
                    raise ValueError('WOT simple export uses 16-bit indices; reduce the mesh below 65535 exported vertices.')
                _extendBounds(mins, maxs, position)
                vertices.append((position, normal, (0.0, 0.0), tangent, binormal))
                indices.append(len(vertices) - 1)

    if not vertices or not indices:
        raise ValueError('No triangles were found to export.')
    return (vertices, indices, tuple(mins), tuple(maxs))


def _extendBounds(mins, maxs, position):
    for axis in range(3):
        mins[axis] = min(mins[axis], position[axis])
        maxs[axis] = max(maxs[axis], position[axis])

    return


def _triangleNormal(p0, p1, p2):
    edge1 = _sub(p1, p0)
    edge2 = _sub(p2, p0)
    return _normalize(_cross(edge1, edge2), (0.0, 1.0, 0.0))


def _fallbackTangent(normal):
    axis = (1.0, 0.0, 0.0)
    if abs(_dot(normal, axis)) > 0.85:
        axis = (0.0, 1.0, 0.0)
    projected = _sub(axis, _mul(normal, _dot(axis, normal)))
    return _normalize(projected, (0.0, 0.0, 1.0))


def _sub(a, b):
    return (
     a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a, scalar):
    return (
     a[0] * scalar, a[1] * scalar, a[2] * scalar)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (
     a[1] * b[2] - a[2] * b[1],
     a[2] * b[0] - a[0] * b[2],
     a[0] * b[1] - a[1] * b[0])


def _normalize(value, fallback):
    lengthSq = _dot(value, value)
    if lengthSq <= 1e-12:
        return fallback
    length = lengthSq ** 0.5
    return (value[0] / length, value[1] / length, value[2] / length)


def _formatVec(vec):
    return '%.6f %.6f %.6f' % (vec[0], vec[1], vec[2])


def _pad4(data):
    pad = -len(data) % 4
    if pad:
        return data + '\x00' * pad
    return data


def _sectionTable(sections):
    parts = []
    for name, data in sections:
        nameBytes = name.encode('ascii')
        parts.append(struct.pack('<I', len(data)))
        parts.append('\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00')
        parts.append(struct.pack('<I', len(nameBytes)))
        parts.append(_pad4(nameBytes))

    table = ('').join(parts)
    return table + struct.pack('<I', len(table))


def _signedBits(value, bits, scale):
    value = max(-1.0, min(1.0, float(value)))
    encoded = int(round(value * scale))
    if encoded < 0:
        encoded += 1 << bits
    return encoded & (1 << bits) - 1


def _packNormal(vec):
    return _signedBits(vec[0], 11, 1023) | _signedBits(vec[1], 11, 1023) << 11 | _signedBits(vec[2], 10, 511) << 22


def _buildVerticesSection(vertices):
    header = bytearray(VERTEX_HEADER)
    struct.pack_into('<I', header, 64, len(vertices))
    parts = [
     _bytearrayToBytes(header)]
    for position, normal, texcoord, tangent, binormal in vertices:
        parts.append(struct.pack('<3fI2f2I', position[0], position[1], position[2], _packNormal(normal), texcoord[0], texcoord[1], _packNormal(tangent), _packNormal(binormal)))

    return ('').join(parts)


def _buildIndicesSection(indices, vertexCount):
    header = bytearray(INDEX_HEADER)
    struct.pack_into('<I', header, 64, len(indices))
    parts = [
     _bytearrayToBytes(header)]
    for index in indices:
        parts.append(struct.pack('<H', index))

    parts.append(struct.pack('<4I', 0, len(indices) // 3, 0, vertexCount))
    return ('').join(parts)


def _bytearrayToBytes(value):
    if not value:
        return ''
    return struct.pack(('<' + str(len(value)) + 'B'), *value)


def _writePrimitives(path, vertices, indices):
    _ensureParent(path)
    sections = [
     (
      'vertices', _buildVerticesSection(vertices)),
     (
      'indices', _buildIndicesSection(indices, len(vertices)))]
    with open(path, 'wb') as handle:
        handle.write(ROOT_PREFIX)
        for _name, data in sections:
            handle.write(data)

        handle.write(_sectionTable(sections))
    return


def _writeModel(path, resourceBase, mins, maxs):
    _ensureParent(path)
    if not isinstance(resourceBase, str):
        resourceBase = resourceBase.encode('utf-8')
    resourceBase = escape(resourceBase)
    content = ('<?xml version="1.0" encoding="utf-8"?>\n<root>\n\t<nodelessVisual>{resourceBase}</nodelessVisual>\n\t<materialNames/>\n\t<visibilityBox>\n\t\t<min>{mins}</min>\n\t\t<max>{maxs}</max>\n\t</visibilityBox>\n</root>\n').format(resourceBase=resourceBase, mins=_formatVec(mins), maxs=_formatVec(maxs))
    with open(path, 'w') as handle:
        handle.write(content)
    return


def _writeVisual(path, textureResourcePath, mins, maxs):
    _ensureParent(path)
    texturePath = escape(textureResourcePath)
    shaderPath = escape(SHADER_PATH)
    content = ('<?xml version="1.0" encoding="utf-8"?>\n<root>\n\t<node>\n\t\t<identifier>Scene Root</identifier>\n\t\t<transform>\n\t\t\t<row0>1.000000 0.000000 0.000000</row0>\n\t\t\t<row1>0.000000 1.000000 0.000000</row1>\n\t\t\t<row2>0.000000 0.000000 1.000000</row2>\n\t\t\t<row3>0.000000 0.000000 0.000000</row3>\n\t\t</transform>\n\t</node>\n\t<renderSet>\n\t\t<treatAsWorldSpaceObject>false</treatAsWorldSpaceObject>\n\t\t<node>Scene Root</node>\n\t\t<geometry>\n\t\t\t<vertices>vertices</vertices>\n\t\t\t<primitive>indices</primitive>\n\t\t\t<primitiveGroup>\n\t\t\t\t0\n\t\t\t\t<material>\n\t\t\t\t\t<identifier>vegetationCollider</identifier>\n\t\t\t\t\t<fx>{shaderPath}</fx>\n\t\t\t\t\t<collisionFlags>0</collisionFlags>\n\t\t\t\t\t<materialKind>0</materialKind>\n\t\t\t\t\t<property>\n\t\t\t\t\t\tlightEnable\n\t\t\t\t\t\t<Bool>false</Bool>\n\t\t\t\t\t</property>\n\t\t\t\t\t<property>\n\t\t\t\t\t\talphaReference\n\t\t\t\t\t\t<Int>0</Int>\n\t\t\t\t\t</property>\n\t\t\t\t\t<property>\n\t\t\t\t\t\talphaTestEnable\n\t\t\t\t\t\t<Bool>false</Bool>\n\t\t\t\t\t</property>\n\t\t\t\t\t<property>\n\t\t\t\t\t\tdoubleSided\n\t\t\t\t\t\t<Bool>false</Bool>\n\t\t\t\t\t</property>\n\t\t\t\t\t<property>\n\t\t\t\t\t\tdiffuseMap\n\t\t\t\t\t\t<Texture>{texturePath}</Texture>\n\t\t\t\t\t</property>\n\t\t\t\t</material>\n\t\t\t</primitiveGroup>\n\t\t</geometry>\n\t</renderSet>\n\t<boundingBox>\n\t\t<min>{mins}</min>\n\t\t<max>{maxs}</max>\n\t</boundingBox>\n</root>\n').format(shaderPath=shaderPath, texturePath=texturePath, mins=_formatVec(mins), maxs=_formatVec(maxs))
    with open(path, 'w') as handle:
        handle.write(content)
    return


def _ensureParent(path):
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    return
