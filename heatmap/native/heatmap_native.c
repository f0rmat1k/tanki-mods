/*
 * heatmap_native - native helpers of the heatmap mod (Python 2.7 extension).
 *
 * In the Lesta client there is no python27.dll: the interpreter is inside Tanki.exe. A bridge
 * python27.dll (OpenWG's, shipped with XVM) finds its functions there and exports them; once
 * the bridge is loaded, this module links to it like to any python27.dll. The mod loads it only
 * when that works and keeps its Python code otherwise.
 *
 * The bridge exports a subset of the C API (133 functions, see build/native/game/python27.def)
 * and no data: no type objects, no PyExc_*, no _Py_NoneStruct. So this file uses only exported
 * functions: references through Py_IncRef / Py_DecRef (not the macros, in case the client's
 * objects keep their counts otherwise), exceptions looked up in __builtins__ at import, any
 * sequence turned into a tuple with PySequence_Tuple instead of checking types.
 *
 * call_cost() and spin() measure (the probe of 1.14.0: an engine ray costs the same from C and
 * from Python, some 6 us). pass_new / pass_run / pass_result run the cells of a heatmap pass
 * (2, since 1.17.0); the shell rules (shot_code) stay in Python, called on a plate cache miss.
 *
 * Build: python native/build_native.py (MinGW-w64 gcc; links to the bridge's exports for the
 * game, to C:\Python27's python27 for the offline tests).
 */
#include <Python.h>
#include <windows.h>
#include <math.h>
#include <string.h>

#define HEATMAP_NATIVE_VERSION 2

static PyObject *type_error = NULL;     /* TypeError, from __builtins__ */

static double now_seconds(void)
{
    static LARGE_INTEGER freq;
    LARGE_INTEGER t;
    if (!freq.QuadPart)
        QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart / (double)freq.QuadPart;
}

/* version() -> int */
static PyObject *native_version(PyObject *self, PyObject *args)
{
    return PyInt_FromLong(HEATMAP_NATIVE_VERSION);
}

/* call_cost(fn, args, n) -> seconds for n calls of fn(*args), made from C */
static PyObject *native_call_cost(PyObject *self, PyObject *args)
{
    PyObject *fn, *seq, *call_args, *result;
    long n, i;
    double t0, took;
    if (!PyArg_ParseTuple(args, "OOl", &fn, &seq, &n))
        return NULL;
    if (!PyCallable_Check(fn)) {
        PyErr_SetString(type_error, "call_cost: fn is not callable");
        return NULL;
    }
    call_args = PySequence_Tuple(seq);
    if (call_args == NULL)
        return NULL;
    t0 = now_seconds();
    for (i = 0; i < n; i++) {
        result = PyObject_CallObject(fn, call_args);
        if (result == NULL) {
            Py_DecRef(call_args);
            return NULL;
        }
        Py_DecRef(result);
    }
    took = now_seconds() - t0;
    Py_DecRef(call_args);
    return PyFloat_FromDouble(took);
}

/* spin(n) -> seconds for n rounds of the float work a cell's geometry takes, in C */
static PyObject *native_spin(PyObject *self, PyObject *args)
{
    long n, i;
    volatile double acc = 0.0;
    double t0, x = 0.5, y = 0.25, z = 0.125;
    if (!PyArg_ParseTuple(args, "l", &n))
        return NULL;
    t0 = now_seconds();
    for (i = 0; i < n; i++) {
        double k = 1.0 / (x * x + y * y + z * z + (double)(i & 7));
        acc = acc + x * k + y * k * 0.5 + z * k * 0.25;
    }
    (void)acc;
    return PyFloat_FromDouble(now_seconds() - t0);
}


/* ======================================================================================
 * The pass: the cells of a heatmap grid, cast a slice per frame (mod_heatmap Heatmap._pass,
 * the same cells in the same order with the same results; the Python loop stays as the
 * fallback and is the reference the offline tests compare this with).
 *
 * The state (codes, the done mask, the spiral order, the plate cache) lives here, not in
 * Python objects: the bridge has no buffer functions. pass_run() takes the engine callables
 * afresh on every call (a vehicle that dies swaps its collision model, and a call into the
 * old one crashes the game) and returns when the time it was given is up.
 * ====================================================================================== */

#define PASS_CAPSULE "heatmap_native.pass"
#define CAT_PEN 1
#define CAT_MARGINAL 2

typedef struct {
    long hash;
    long off;               /* where its key starts in keys */
    long len;               /* longs in the key: 3 a hit */
    long code;
} PlateEntry;

typedef struct {
    int gw, gh, n;
    int *order;             /* the spiral order of the cells */
    int pos;                /* the next one */
    unsigned char *codes, *done, *mask, *hitm, cat[256];   /* hitm: the camera ray hit */
    double cam[3], right[3], up[3], fwd[3], gun[3];
    double tan_x, tan_y, left, top, cw, ch, t0, t1;
    int cover, covered_code, scene_flags;
    double cover_gap, parallax_cos, trace_back, trace_forward;
    long outside, hit, covered;
    double *open;           /* the open cells' points (x, y, z), as the pass began */
    long n_open, cap_open;
    PlateEntry *plates;     /* hash table, size a power of two */
    long cap_plates, n_plates;
    long *keys;
    long n_keys, cap_keys;
    PyObject *cover_error;  /* what the scene call raised, if it did */
    /* where the time goes: seconds in, and calls of, the camera rays, the cover rays against
     * the scene, the other vehicles' models on the cover line, the shot rays from the gun,
     * the shell rules (plate cache misses) */
    double t_ray, t_scene, t_occluders, t_shot, t_rules;
    long n_ray, n_scene, n_occluders, n_shot, n_rules;
} Pass;

static PyObject *none_object = NULL;        /* None, from Py_BuildValue("") */

static void pass_free(Pass *s)
{
    if (s == NULL)
        return;
    PyMem_Free(s->order);
    PyMem_Free(s->codes);
    PyMem_Free(s->done);
    PyMem_Free(s->mask);
    PyMem_Free(s->hitm);
    PyMem_Free(s->open);
    PyMem_Free(s->plates);
    PyMem_Free(s->keys);
    if (s->cover_error != NULL)
        Py_DecRef(s->cover_error);
    PyMem_Free(s);
}

static void pass_capsule_free(PyObject *capsule)
{
    pass_free((Pass *)PyCapsule_GetPointer(capsule, PASS_CAPSULE));
}

/* the cells from the grid center outward, as mod_heatmap._spiral_order yields them */
static void spiral_order(int gw, int gh, int *out)
{
    int ci = gw >> 1, cj = gh >> 1, r, rmax = ci, k = 0, i, j;
    if (gw - 1 - ci > rmax) rmax = gw - 1 - ci;
    if (cj > rmax) rmax = cj;
    if (gh - 1 - cj > rmax) rmax = gh - 1 - cj;
    for (r = 0; r <= rmax; r++) {
        int i0 = ci - r > 0 ? ci - r : 0, i1 = ci + r < gw - 1 ? ci + r : gw - 1;
        int j0 = cj - r > 0 ? cj - r : 0, j1 = cj + r < gh - 1 ? cj + r : gh - 1;
        int left = ci - r >= 0, right = r > 0 && ci + r <= gw - 1;
        for (j = j0; j <= j1; j++) {
            int row = j * gw;
            if (j == cj - r || j == cj + r) {
                for (i = i0; i <= i1; i++)
                    out[k++] = row + i;
            } else {
                if (left)
                    out[k++] = row + ci - r;
                if (right)
                    out[k++] = row + ci + r;
            }
        }
    }
}

static Pass *pass_of(PyObject *capsule)
{
    return (Pass *)PyCapsule_GetPointer(capsule, PASS_CAPSULE);
}

/* pass_new(gw, gh, mask, cat, view, consts) -> the state of a pass
 * mask: gw * gh bytes, 1 where the target can be (Footprint); cat: _GRAD_CAT, 256 bytes;
 * view: (camera xyz, right xyz, up xyz, fwd xyz, tan_x, tan_y, left, top, cw, ch, t0, t1,
 *        gun xyz);
 * consts: (cover, covered code or -1, SCENE_FLAGS, COVER_GAP, PARALLAX_COS, TRACE_BACK,
 *          TRACE_FORWARD) */
static PyObject *native_pass_new(PyObject *self, PyObject *args)
{
    int gw, gh, mask_len, cat_len;
    const char *mask, *cat;
    Pass *s;
    PyObject *capsule;
    s = (Pass *)PyMem_Malloc(sizeof(Pass));
    if (s == NULL)
        return PyErr_NoMemory();
    memset(s, 0, sizeof(Pass));
    if (!PyArg_ParseTuple(args, "iis#s#(ddddddddddddddddddddddd)(iiidddd)",
                          &gw, &gh, &mask, &mask_len, &cat, &cat_len,
                          &s->cam[0], &s->cam[1], &s->cam[2],
                          &s->right[0], &s->right[1], &s->right[2],
                          &s->up[0], &s->up[1], &s->up[2],
                          &s->fwd[0], &s->fwd[1], &s->fwd[2],
                          &s->tan_x, &s->tan_y, &s->left, &s->top, &s->cw, &s->ch,
                          &s->t0, &s->t1, &s->gun[0], &s->gun[1], &s->gun[2],
                          &s->cover, &s->covered_code, &s->scene_flags, &s->cover_gap,
                          &s->parallax_cos, &s->trace_back, &s->trace_forward)) {
        PyMem_Free(s);
        return NULL;
    }
    if (gw < 1 || gh < 1 || gw > 4096 || gh > 4096 || mask_len != gw * gh || cat_len != 256) {
        PyMem_Free(s);
        PyErr_SetString(type_error, "pass_new: wrong grid, mask or category table");
        return NULL;
    }
    s->gw = gw;
    s->gh = gh;
    s->n = gw * gh;
    s->order = (int *)PyMem_Malloc(sizeof(int) * s->n);
    s->codes = (unsigned char *)PyMem_Malloc(s->n);
    s->done = (unsigned char *)PyMem_Malloc(s->n);
    s->mask = (unsigned char *)PyMem_Malloc(s->n);
    s->hitm = (unsigned char *)PyMem_Malloc(s->n);
    s->cap_plates = 256;
    s->plates = (PlateEntry *)PyMem_Malloc(sizeof(PlateEntry) * s->cap_plates);
    s->cap_keys = 1024;
    s->keys = (long *)PyMem_Malloc(sizeof(long) * s->cap_keys);
    if (!s->order || !s->codes || !s->done || !s->mask || !s->hitm || !s->plates || !s->keys) {
        pass_free(s);
        return PyErr_NoMemory();
    }
    memset(s->codes, 0, s->n);
    memset(s->done, 0, s->n);
    memset(s->hitm, 0, s->n);
    memcpy(s->mask, mask, s->n);
    memcpy(s->cat, cat, 256);
    memset(s->plates, 0, sizeof(PlateEntry) * s->cap_plates);
    spiral_order(gw, gh, s->order);
    capsule = PyCapsule_New(s, PASS_CAPSULE, pass_capsule_free);
    if (capsule == NULL)
        pass_free(s);
    return capsule;
}

/* ---- the plate cache: (part, material, cos * 40) of every hit -> the shot's code ---- */

static long key_hash(const long *key, long len)
{
    unsigned long h = 2166136261UL;
    long i;
    for (i = 0; i < len; i++)
        h = (h ^ (unsigned long)key[i]) * 16777619UL;
    return (long)(h & 0x7FFFFFFF);
}

static PlateEntry *plate_find(Pass *s, const long *key, long len, long hash)
{
    long mask = s->cap_plates - 1, k = hash & mask;
    for (;;) {
        PlateEntry *e = &s->plates[k];
        if (e->len == 0)
            return e;               /* an empty one: not there */
        if (e->hash == hash && e->len == len
                && memcmp(s->keys + e->off, key, sizeof(long) * len) == 0)
            return e;
        k = (k + 1) & mask;
    }
}

static int plate_add(Pass *s, const long *key, long len, long hash, long code)
{
    PlateEntry *e;
    if ((s->n_plates + 1) * 2 > s->cap_plates) {
        long old_cap = s->cap_plates, k;
        PlateEntry *old = s->plates;
        s->cap_plates = old_cap * 2;
        s->plates = (PlateEntry *)PyMem_Malloc(sizeof(PlateEntry) * s->cap_plates);
        if (s->plates == NULL) {
            s->plates = old;
            s->cap_plates = old_cap;
            return -1;
        }
        memset(s->plates, 0, sizeof(PlateEntry) * s->cap_plates);
        for (k = 0; k < old_cap; k++)
            if (old[k].len)
                *plate_find(s, s->keys + old[k].off, old[k].len, old[k].hash) = old[k];
        PyMem_Free(old);
    }
    if (s->n_keys + len > s->cap_keys) {
        long cap = s->cap_keys * 2;
        long *keys;
        while (cap < s->n_keys + len)
            cap *= 2;
        keys = (long *)PyMem_Realloc(s->keys, sizeof(long) * cap);
        if (keys == NULL)
            return -1;
        s->keys = keys;
        s->cap_keys = cap;
    }
    memcpy(s->keys + s->n_keys, key, sizeof(long) * len);
    e = plate_find(s, key, len, hash);
    e->hash = hash;
    e->off = s->n_keys;
    e->len = len;
    e->code = code;
    s->n_keys += len;
    s->n_plates++;
    return 0;
}

static int add_open(Pass *s, double x, double y, double z)
{
    if (s->n_open == s->cap_open) {
        long cap = s->cap_open ? s->cap_open * 2 : 64;
        double *p = (double *)PyMem_Realloc(s->open, sizeof(double) * 3 * cap);
        if (p == NULL)
            return -1;
        s->open = p;
        s->cap_open = cap;
    }
    s->open[s->n_open * 3] = x;
    s->open[s->n_open * 3 + 1] = y;
    s->open[s->n_open * 3 + 2] = z;
    s->n_open++;
    return 0;
}

/* a point as Math.Vector3, moved by the drift (o, X, Y, Z) when there is one */
static PyObject *vec(PyObject *v3, const double *drift, double x, double y, double z)
{
    if (drift != NULL) {
        double px = drift[0] + x * drift[3] + y * drift[6] + z * drift[9];
        double py = drift[1] + x * drift[4] + y * drift[7] + z * drift[10];
        double pz = drift[2] + x * drift[5] + y * drift[8] + z * drift[11];
        x = px; y = py; z = pz;
    }
    return PyObject_CallFunction(v3, "ddd", x, y, z);
}

/* fn(a, b) with two new references, released here; the time of the call itself added to *t */
static PyObject *call2(PyObject *fn, PyObject *a, PyObject *b, double *t, long *n)
{
    PyObject *r;
    double t0;
    if (a == NULL || b == NULL) {
        if (a) Py_DecRef(a);
        if (b) Py_DecRef(b);
        return NULL;
    }
    t0 = now_seconds();
    r = PyObject_CallFunctionObjArgs(fn, a, b, NULL);
    *t += now_seconds() - t0;
    (*n)++;
    Py_DecRef(a);
    Py_DecRef(b);
    return r;
}

/* the item k of a sequence as a new reference (a tuple or a list from the engine) */
static PyObject *item(PyObject *seq, long k)
{
    PyObject *t = PySequence_Tuple(seq), *it;
    if (t == NULL)
        return NULL;
    it = PyTuple_GetItem(t, k);
    if (it != NULL)
        Py_IncRef(it);
    Py_DecRef(t);
    return it;
}

/* the shot code of the hits: from the plate cache, or shot_code(hits, *shot_args) */
static long code_of(Pass *s, PyObject *hits, PyObject *shot_code, PyObject *shot_args)
{
    long key_buf[96], *key = key_buf, len, n, k, hash, code;
    PyObject *t = PySequence_Tuple(hits), *call, *r;
    PlateEntry *e;
    if (t == NULL)
        return -1;
    n = (long)PyTuple_Size(t);
    len = n * 3;
    if (len > 96) {
        key = (long *)PyMem_Malloc(sizeof(long) * len);
        if (key == NULL) {
            Py_DecRef(t);
            PyErr_NoMemory();
            return -1;
        }
    }
    for (k = 0; k < n; k++) {
        PyObject *h = PySequence_Tuple(PyTuple_GetItem(t, k));
        double c;
        if (h == NULL)
            goto fail;
        key[k * 3] = PyInt_AsLong(PyTuple_GetItem(h, 3));
        key[k * 3 + 1] = PyInt_AsLong(PyTuple_GetItem(h, 2));
        c = PyFloat_AsDouble(PyTuple_GetItem(h, 1));
        key[k * 3 + 2] = (long)(c * 40.0);
        Py_DecRef(h);
        if (PyErr_Occurred())
            goto fail;
    }
    Py_DecRef(t);
    t = NULL;
    hash = key_hash(key, len);
    e = plate_find(s, key, len, hash);
    if (e->len != 0) {                  /* there: the code it got before */
        code = e->code;
        if (key != key_buf)
            PyMem_Free(key);
        return code;
    }
    /* shot_code(hits, mats, get_mat, full_pp, rules, lo, hi) */
    n = (long)PyTuple_Size(shot_args);
    call = PyTuple_New(n + 1);
    if (call == NULL)
        goto fail;
    Py_IncRef(hits);
    PyTuple_SetItem(call, 0, hits);
    for (k = 0; k < n; k++) {
        PyObject *a = PyTuple_GetItem(shot_args, k);
        Py_IncRef(a);
        PyTuple_SetItem(call, k + 1, a);
    }
    {
        double t0 = now_seconds();
        r = PyObject_CallObject(shot_code, call);
        s->t_rules += now_seconds() - t0;
        s->n_rules++;
    }
    Py_DecRef(call);
    if (r == NULL)
        goto fail;
    code = PyInt_AsLong(r);
    Py_DecRef(r);
    if (code == -1 && PyErr_Occurred())
        goto fail;
    if (len > 0 && plate_add(s, key, len, hash, code) < 0) {
        PyErr_NoMemory();
        goto fail;
    }
    if (key != key_buf)
        PyMem_Free(key);
    return code;
fail:
    if (t != NULL)
        Py_DecRef(t);
    if (key != key_buf)
        PyMem_Free(key);
    return -1;
}

/* whether the camera's line to a point is hidden: the static scene, then the occluders */
static int hidden_from_camera(Pass *s, PyObject *v3, PyObject *scene, PyObject *space,
                              PyObject *occluders, double dx, double dy, double dz, double seen)
{
    double *c = s->cam;
    PyObject *a, *b, *r;
    long k, n;
    int hidden = 0;
    a = PyObject_CallFunction(v3, "ddd", c[0] + dx, c[1] + dy, c[2] + dz);
    b = PyObject_CallFunction(v3, "ddd", c[0] + dx * seen, c[1] + dy * seen, c[2] + dz * seen);
    if (a == NULL || b == NULL) {
        if (a) Py_DecRef(a);
        if (b) Py_DecRef(b);
        return -1;
    }
    {
        double t0 = now_seconds();
        r = PyObject_CallFunction(scene, "OOOi", space, a, b, s->scene_flags);
        s->t_scene += now_seconds() - t0;
        s->n_scene++;
    }
    if (r == NULL) {
        /* the engine call is not what the scripts suggest: do without, as the Python does */
        PyObject *type, *value, *tb;
        PyErr_Fetch(&type, &value, &tb);
        if (s->cover_error == NULL) {
            s->cover_error = value != NULL ? value : (type != NULL ? type : none_object);
            Py_IncRef(s->cover_error);
        }
        if (type) Py_DecRef(type);
        if (value) Py_DecRef(value);
        if (tb) Py_DecRef(tb);
        s->cover = 0;
        Py_DecRef(a);
        Py_DecRef(b);
        return 0;
    }
    hidden = r != none_object;
    Py_DecRef(r);
    if (!hidden && occluders != none_object) {
        PyObject *t = PySequence_Tuple(occluders);
        if (t == NULL) {
            PyErr_Clear();
        } else {
            n = (long)PyTuple_Size(t);
            for (k = 0; k < n && !hidden; k++) {
                double t0 = now_seconds();
                r = PyObject_CallFunctionObjArgs(PyTuple_GetItem(t, k), a, b, NULL);
                s->t_occluders += now_seconds() - t0;
                s->n_occluders++;
                if (r == NULL) {
                    PyErr_Clear();
                    continue;
                }
                hidden = PyObject_IsTrue(r) > 0;
                Py_DecRef(r);
            }
            Py_DecRef(t);
        }
    }
    Py_DecRef(a);
    Py_DecRef(b);
    return hidden;
}

/* one cast cell; 0 or -1 (an exception set) */
static int cast_cell(Pass *s, int idx, PyObject *v3, PyObject *collide, PyObject *scene,
                     PyObject *space, PyObject *occluders, const double *drift,
                     PyObject *shot_code, PyObject *shot_args)
{
    int i = idx % s->gw, j = idx / s->gw, hidden = 0;
    double ny = (s->top - (j + 0.5) * s->ch) * s->tan_y;
    double nx = (s->left + (i + 0.5) * s->cw) * s->tan_x;
    double ax = s->fwd[0] + s->up[0] * ny, ay = s->fwd[1] + s->up[1] * ny;
    double az = s->fwd[2] + s->up[2] * ny;
    double dx = ax + s->right[0] * nx, dy = ay + s->right[1] * nx, dz = az + s->right[2] * nx;
    double k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz);
    double sx, sy, sz, d0;
    PyObject *hits, *first, *dist;
    long code;
    dx *= k; dy *= k; dz *= k;
    sx = s->cam[0] + dx * s->t0;
    sy = s->cam[1] + dy * s->t0;
    sz = s->cam[2] + dz * s->t0;
    hits = call2(collide, vec(v3, drift, sx, sy, sz),
                 vec(v3, drift, s->cam[0] + dx * s->t1, s->cam[1] + dy * s->t1,
                     s->cam[2] + dz * s->t1), &s->t_ray, &s->n_ray);
    if (hits == NULL)
        return -1;
    if (hits == none_object || PyObject_IsTrue(hits) <= 0) {
        Py_DecRef(hits);
        return PyErr_Occurred() ? -1 : 0;
    }
    s->hit++;
    s->hitm[idx] = 1;
    first = item(hits, 0);
    dist = first != NULL ? item(first, 0) : NULL;
    if (first) Py_DecRef(first);
    if (dist == NULL) {
        Py_DecRef(hits);
        return -1;
    }
    d0 = PyFloat_AsDouble(dist);
    Py_DecRef(dist);
    if (PyErr_Occurred()) {
        Py_DecRef(hits);
        return -1;
    }
    /* cover first: a cell hidden and not drawn needs no shell */
    if (s->cover && scene != none_object) {
        double seen = s->t0 + d0 - s->cover_gap;
        if (seen > 1.0) {
            hidden = hidden_from_camera(s, v3, scene, space, occluders, dx, dy, dz, seen);
            if (hidden < 0) {
                Py_DecRef(hits);
                return -1;
            }
        }
    }
    if (hidden)
        s->covered++;
    if (hidden && s->covered_code < 0) {
        code = 0;                       /* MISS */
    } else {
        /* the point the camera sees, and the shot from the gun to it */
        double hx = sx + dx * d0, hy = sy + dy * d0, hz = sz + dz * d0;
        double qx = hx - s->gun[0], qy = hy - s->gun[1], qz = hz - s->gun[2];
        double ql = sqrt(qx * qx + qy * qy + qz * qz);
        if (ql > 0.01) {
            qx /= ql; qy /= ql; qz /= ql;
            if (dx * qx + dy * qy + dz * qz < s->parallax_cos) {
                PyObject *shot_hits = call2(
                    collide,
                    vec(v3, drift, hx - qx * s->trace_back, hy - qy * s->trace_back,
                        hz - qz * s->trace_back),
                    vec(v3, drift, hx + qx * s->trace_forward, hy + qy * s->trace_forward,
                        hz + qz * s->trace_forward), &s->t_shot, &s->n_shot);
                if (shot_hits == NULL) {
                    Py_DecRef(hits);
                    return -1;
                }
                if (shot_hits != none_object && PyObject_IsTrue(shot_hits) > 0) {
                    Py_DecRef(hits);
                    hits = shot_hits;
                } else {
                    Py_DecRef(shot_hits);
                    if (PyErr_Occurred()) {
                        Py_DecRef(hits);
                        return -1;
                    }
                }
            }
        }
        code = code_of(s, hits, shot_code, shot_args);
        if (code < 0) {
            Py_DecRef(hits);
            return -1;
        }
        if (hidden)
            code |= s->covered_code;
    }
    Py_DecRef(hits);
    s->codes[idx] = (unsigned char)code;
    if (s->cover && !hidden) {
        int c = s->cat[code & 0xFF];
        if ((c == CAT_PEN || c == CAT_MARGINAL)
                && add_open(s, sx + dx * d0, sy + dy * d0, sz + dz * d0) < 0) {
            PyErr_NoMemory();
            return -1;
        }
    }
    return 0;
}

/* the adaptive grid: fill the cell from its computed neighbours when at least two agree */
static int fill_from_neighbours(Pass *s, int idx, int *code)
{
    int i = idx % s->gw, j = idx / s->gw, gw = s->gw;
    int cat = -1, nbr = -1, n_ok = 0, k, nb[4], have[4];
    nb[0] = idx - 1; have[0] = i > 0;
    nb[1] = idx + 1; have[1] = i < gw - 1;
    nb[2] = idx - gw; have[2] = j > 0;
    nb[3] = idx + gw; have[3] = j < s->gh - 1;
    for (k = 0; k < 4; k++) {
        int nc, ncat;
        if (!have[k] || !s->done[nb[k]])
            continue;
        nc = s->codes[nb[k]];
        ncat = s->cat[nc];
        if (n_ok == 0) {
            nbr = nc;
            cat = ncat;
            n_ok = 1;
        } else if (cat != -2) {
            if (ncat == cat) {
                n_ok++;
                nbr = nc;
            } else {
                cat = -2;
            }
        }
    }
    *code = nbr;
    return n_ok >= 2 && cat > 0;
}

/* pass_run(state, seconds, V3, collide, scene or None, space, occluders, drift or None,
 *          shot_code, shot_args) -> True when the pass is done, False when the time is up.
 * drift: (origin xyz, X xyz, Y xyz, Z xyz) of the target's move since the pass began. */
static PyObject *native_pass_run(PyObject *self, PyObject *args)
{
    PyObject *capsule, *v3, *collide, *scene, *space, *occluders, *drift_obj, *shot_code,
             *shot_args;
    double seconds, end, drift[12], *dp = NULL;
    Pass *s;
    if (!PyArg_ParseTuple(args, "OdOOOOOOOO", &capsule, &seconds, &v3, &collide, &scene,
                          &space, &occluders, &drift_obj, &shot_code, &shot_args))
        return NULL;
    s = pass_of(capsule);
    if (s == NULL)
        return NULL;
    if (drift_obj != none_object) {
        if (!PyArg_ParseTuple(drift_obj, "dddddddddddd", &drift[0], &drift[1], &drift[2],
                              &drift[3], &drift[4], &drift[5], &drift[6], &drift[7],
                              &drift[8], &drift[9], &drift[10], &drift[11]))
            return NULL;
        dp = drift;
    }
    end = now_seconds() + seconds;
    while (s->pos < s->n) {
        int idx = s->order[s->pos++], code;
        if (!s->mask[idx]) {
            /* no part of the target there: the ray would miss */
            s->codes[idx] = 0;
            s->outside++;
        } else if (fill_from_neighbours(s, idx, &code)) {
            s->codes[idx] = (unsigned char)code;
        } else if (cast_cell(s, idx, v3, collide, scene, space, occluders, dp, shot_code,
                             shot_args) < 0) {
            return NULL;
        }
        s->done[idx] = 1;
        if (now_seconds() > end)
            break;
    }
    return PyBool_FromLong(s->pos >= s->n);
}

/* pass_result(state, k) -> (codes, outside cells, hit cells, covered cells, k of the open
 *     points spread over them, how many there are, what the scene call raised or None,
 *     (calls, seconds) of the camera rays, cover rays, occluders, shot rays, shell rules),
 *     the cells whose camera ray hit the target (1 a byte)
 * The k points are those CoverProbes.set picks: the point k * n // K of the n. */
static PyObject *native_pass_result(PyObject *self, PyObject *args)
{
    PyObject *capsule, *codes, *points, *err, *out, *hitm;
    int k_want, k;
    Pass *s;
    if (!PyArg_ParseTuple(args, "Oi", &capsule, &k_want))
        return NULL;
    s = pass_of(capsule);
    if (s == NULL)
        return NULL;
    codes = PyString_FromStringAndSize((const char *)s->codes, s->n);
    if (codes == NULL)
        return NULL;
    hitm = PyString_FromStringAndSize((const char *)s->hitm, s->n);
    if (hitm == NULL) {
        Py_DecRef(codes);
        return NULL;
    }
    points = PyList_New(0);
    if (points == NULL) {
        Py_DecRef(codes);
        Py_DecRef(hitm);
        return NULL;
    }
    if (s->n_open > 0) {
        long n = s->n_open, count = n > k_want ? k_want : n;
        for (k = 0; k < count; k++) {
            long at = n > k_want ? (long)((long long)k * n / k_want) : k;
            PyObject *p = Py_BuildValue("(ddd)", s->open[at * 3], s->open[at * 3 + 1],
                                        s->open[at * 3 + 2]);
            if (p == NULL || PyList_Append(points, p) < 0) {
                if (p) Py_DecRef(p);
                Py_DecRef(codes);
                Py_DecRef(hitm);
                Py_DecRef(points);
                return NULL;
            }
            Py_DecRef(p);
        }
    }
    err = s->cover_error != NULL ? s->cover_error : none_object;
    out = Py_BuildValue("(OlllOlO(ldldldldld)O)", codes, s->outside, s->hit, s->covered, points,
                        s->n_open, err, s->n_ray, s->t_ray, s->n_scene, s->t_scene,
                        s->n_occluders, s->t_occluders, s->n_shot, s->t_shot, s->n_rules,
                        s->t_rules, hitm);
    Py_DecRef(codes);
    Py_DecRef(hitm);
    Py_DecRef(points);
    return out;
}

static PyMethodDef native_methods[] = {
    {"version", native_version, METH_NOARGS, "The version of the native helpers."},
    {"call_cost", native_call_cost, METH_VARARGS,
     "call_cost(fn, args, n): seconds for n calls of fn(*args) made from C."},
    {"spin", native_spin, METH_VARARGS, "spin(n): seconds of n rounds of float work in C."},
    {"pass_new", native_pass_new, METH_VARARGS, "The state of a pass over a heatmap grid."},
    {"pass_run", native_pass_run, METH_VARARGS,
     "Cast the cells of a pass until the time given is up; True when it is done."},
    {"pass_result", native_pass_result, METH_VARARGS, "The codes and the counts of a pass."},
    {NULL, NULL, 0, NULL}
};

PyMODINIT_FUNC initheatmap_native(void)
{
    PyObject *builtins = PyEval_GetBuiltins();     /* borrowed */
    if (builtins != NULL)
        type_error = PyDict_GetItemString(builtins, "TypeError");
    if (type_error == NULL)
        return;                                     /* an import error follows */
    Py_IncRef(type_error);
    none_object = Py_BuildValue("");                /* None, kept for good */
    if (none_object == NULL)
        return;
    Py_InitModule4("heatmap_native", native_methods, "Native helpers of the heatmap mod.",
                   (PyObject *)NULL, PYTHON_API_VERSION);
}
