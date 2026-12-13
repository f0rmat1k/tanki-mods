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
 * Step 1 (this file): measuring only. call_cost() times calls of a Python callable from C, so
 * the battle log tells what an engine call (collideAllWorld) costs without the interpreter
 * around it. The hot loop of a pass moves here once that is known.
 *
 * Build: python native/build_native.py (MinGW-w64 gcc; links to the bridge's exports for the
 * game, to C:\Python27's python27 for the offline tests).
 */
#include <Python.h>
#include <windows.h>

#define HEATMAP_NATIVE_VERSION 1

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

static PyMethodDef native_methods[] = {
    {"version", native_version, METH_NOARGS, "The version of the native helpers."},
    {"call_cost", native_call_cost, METH_VARARGS,
     "call_cost(fn, args, n): seconds for n calls of fn(*args) made from C."},
    {"spin", native_spin, METH_VARARGS, "spin(n): seconds of n rounds of float work in C."},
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
    Py_InitModule4("heatmap_native", native_methods, "Native helpers of the heatmap mod.",
                   (PyObject *)NULL, PYTHON_API_VERSION);
}
