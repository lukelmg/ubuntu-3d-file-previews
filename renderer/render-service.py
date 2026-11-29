"""Persistent offscreen STEP renderer with lossless luminance/alpha output."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import select
import socket
import subprocess
import struct
import tempfile
import time

os.environ.setdefault('__GL_SYNC_TO_VBLANK', '0')

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy
import zstandard
from viewer import load_model

FRAME_COUNT = 720
COLUMNS = 30
MAGIC = b'STPATL04'
SCHEMA = 'io.github.lukelmg.StepSpin'
DEFAULTS = {'resolution': 512, 'ambient-occlusion': True, 'max-file-size-mb': 256, 'cache-limit-mb': 256}


def setting(key):
    """Read a Files preview setting at request time; fall back to the default."""
    try:
        text = subprocess.run(['gsettings', 'get', SCHEMA, key], capture_output=True, text=True,
                              timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return DEFAULTS[key]
    if text in ('true', 'false'):
        return text == 'true'
    return int(text)
SOCKET_PATH = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'step-spin-render.sock'


def load_cached_model(source):
    with source.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if source.suffix.lower() == '.stl':
        digest = 'stl-' + digest
    cache = Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'step-spin' / 'mesh-v1'
    path = cache / (digest + '.vtp')
    if path.exists():
        reader = vtk.vtkXMLPolyDataReader()
        reader.SetFileName(str(path))
        reader.Update()
        data = reader.GetOutput()
        if data.GetNumberOfCells():
            result = vtk.vtkPolyData()
            result.ShallowCopy(data)
            return result
    data = load_model(source)
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.mesh-', dir=cache)
    os.close(fd)
    try:
        writer = vtk.vtkXMLPolyDataWriter()
        writer.SetInputData(data)
        writer.SetFileName(temporary)
        writer.SetDataModeToAppended()
        writer.EncodeAppendedDataOff()
        writer.SetCompressorTypeToLZ4()
        if writer.Write():
            os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    total = 0
    entries = []
    for item in cache.glob('*.vtp'):
        try:
            stat = item.stat()
            entries.append((stat.st_mtime_ns, stat.st_size, item))
        except FileNotFoundError:
            pass
    for _, size, item in sorted(entries, reverse=True):
        total += size
        if total > 256 * 1024 * 1024 and item != path:
            item.unlink(missing_ok=True)
    return data


def orbit_pose(phase, center, radius):
    azimuth = phase - math.pi / 4
    elevation = math.radians(76) * math.sin(phase)
    cos_e, sin_e = math.cos(elevation), math.sin(elevation)
    cos_a, sin_a = math.cos(azimuth), math.sin(azimuth)
    return ((center[0] + radius * 5 * cos_e * cos_a,
             center[1] + radius * 5 * cos_e * sin_a,
             center[2] + radius * 5 * sin_e),
            (-sin_e * cos_a, -sin_e * sin_a, cos_e))


class Renderer:
    def __init__(self):
        self.normals = vtk.vtkPolyDataNormals()
        self.normals.SetFeatureAngle(45)
        self.mapper = vtk.vtkPolyDataMapper()
        self.mapper.SetInputConnection(self.normals.GetOutputPort())
        self.actor = vtk.vtkActor()
        self.actor.SetMapper(self.mapper)
        material = self.actor.GetProperty()
        material.SetColor(1, 1, 1)
        material.SetSpecular(0.35)
        material.SetSpecularPower(35)
        self.renderer = vtk.vtkRenderer()
        self.renderer.SetBackground(0, 0, 0)
        self.renderer.SetBackgroundAlpha(0)
        self.renderer.AddActor(self.actor)
        self.window = vtk.vtkEGLRenderWindow()
        self.window.SetOffScreenRendering(1)
        self.window.SetSwapBuffers(0)
        self.window.SetAlphaBitPlanes(1)
        self.window.SetMultiSamples(4)
        self.window.AddRenderer(self.renderer)
        self.camera = self.renderer.GetActiveCamera()
        self.camera.ParallelProjectionOn()
        self.steps = vtk.vtkRenderStepsPass()
        self.ao = vtk.vtkSSAOPass()
        self.ao.SetDelegatePass(self.steps)
        self.ao.SetKernelSize(64)
        self.ao.BlurOn()
        self.capture = vtk.vtkWindowToImageFilter()
        self.capture.SetInput(self.window)
        self.capture.SetInputBufferTypeToRGBA()
        self.capture.ReadFrontBufferOff()
        self.capture.ShouldRerenderOff()
        self.compressor = zstandard.ZstdCompressor(level=1)
        # Compile shaders and allocate GPU buffers before the first request.
        sphere = vtk.vtkSphereSource()
        sphere.Update()
        self.normals.SetInputData(sphere.GetOutput())
        self.camera.SetPosition(0, 0, 5)
        self.camera.SetFocalPoint(0, 0, 0)
        self.camera.SetParallelScale(1)
        self.ao.SetRadius(0.08)
        self.ao.SetBias(0.001)
        self.window.Render()

    def render(self, source, destination, client=None):
        start = time.perf_counter()
        size = setting('resolution')
        width, height = size * COLUMNS, size * (FRAME_COUNT // COLUMNS)
        self.window.SetSize(size, size)
        self.renderer.SetPass(self.ao if setting('ambient-occlusion') else None)
        data = load_cached_model(source)
        loaded = time.perf_counter()
        self.normals.SetInputData(data)
        bounds = data.GetBounds()
        center = [(bounds[i * 2] + bounds[i * 2 + 1]) / 2 for i in range(3)]
        radius = math.sqrt(sum((bounds[i * 2 + 1] - bounds[i * 2]) ** 2 for i in range(3))) / 2
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError('The model has invalid dimensions.')
        self.camera.SetFocalPoint(*center)
        self.camera.SetParallelScale(radius * 1.08)
        self.ao.SetRadius(radius * 0.10)
        self.ao.SetBias(radius * 0.001)
        atlas = np.empty((height, width, 2), dtype=np.uint8)
        for frame in range(FRAME_COUNT):
            if client is not None and frame % 24 == 0:
                readable, _, _ = select.select([client], [], [], 0)
                if readable and client.recv(1, socket.MSG_PEEK) == b'':
                    raise ConnectionAbortedError('Preview request cancelled')
            position, up = orbit_pose(2 * math.pi * frame / FRAME_COUNT, center, radius)
            self.camera.SetPosition(*position)
            self.camera.SetViewUp(*up)
            self.renderer.ResetCameraClippingRange()
            self.window.Render()
            self.capture.Modified()
            self.capture.Update()
            pixels = vtk_to_numpy(self.capture.GetOutput().GetPointData().GetScalars())
            pixels = pixels.reshape(size, size, 4)[::-1]
            x, y = (frame % COLUMNS) * size, (frame // COLUMNS) * size
            atlas[y:y + size, x:x + size, 0] = pixels[:, :, 0]
            atlas[y:y + size, x:x + size, 1] = pixels[:, :, 3]
        rendered = time.perf_counter()
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temporary = tempfile.mkstemp(prefix='.atlas-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                if destination.suffix == '.png':
                    from PIL import Image
                    Image.fromarray(atlas, 'LA').save(stream, format='PNG')
                else:
                    stream.write(struct.pack('<8sIIQ', MAGIC, width, height, atlas.nbytes))
                    stream.write(self.compressor.compress(atlas))
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        saved = time.perf_counter()
        self.normals.SetInputData(vtk.vtkPolyData())
        result = {'file': str(source), 'load_s': loaded - start, 'render_s': rendered - loaded,
                  'save_s': saved - rendered, 'total_s': saved - start}
        print(result, flush=True)
        return result


def receive_exact(client, size):
    data = bytearray()
    while len(data) < size:
        chunk = client.recv(size - len(data))
        if not chunk:
            raise ConnectionAbortedError('Preview request cancelled')
        data.extend(chunk)
    return bytes(data)


def serve():
    import fcntl
    lock = open(str(SOCKET_PATH) + '.lock', 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    renderer = Renderer()
    SOCKET_PATH.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(SOCKET_PATH))
        SOCKET_PATH.chmod(0o600)
        server.listen(8)
        print('STEP renderer ready', flush=True)
        while True:
            client, _ = server.accept()
            with client:
                try:
                    source_size, output_size = struct.unpack('<II', receive_exact(client, 8))
                    if not (0 < source_size <= 16384 and 0 < output_size <= 16384):
                        raise ValueError('Invalid request size')
                    source = Path(os.fsdecode(receive_exact(client, source_size)))
                    destination = Path(os.fsdecode(receive_exact(client, output_size)))
                    if source.suffix.lower() not in ('.step', '.stp', '.stl'):
                        raise ValueError('Unsupported 3D model format')
                    if not source.is_file() or source.stat().st_size > setting('max-file-size-mb') * 1024 * 1024:
                        raise ValueError('Invalid 3D model file or size')
                    cache = Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'step-spin' / 'v5'
                    if destination.parent.resolve() != cache.resolve():
                        raise ValueError('Invalid cache destination')
                    if not destination.exists():
                        renderer.render(source, destination, client)
                    client.sendall(struct.pack('<BI', 0, 0))
                    # Eviction is outside the request's critical path.
                    entries = []
                    for item in cache.glob('*.stpz'):
                        try:
                            stat = item.stat()
                            entries.append((stat.st_mtime_ns, stat.st_size, item))
                        except FileNotFoundError:
                            pass
                    total = 0
                    for _, size, item in sorted(entries, reverse=True):
                        total += size
                        if total > setting('cache-limit-mb') * 1024 * 1024 and item != destination:
                            item.unlink(missing_ok=True)
                except Exception as error:
                    message = str(error).encode('utf-8', errors='replace')[:4096]
                    try:
                        client.sendall(struct.pack('<BI', 1, len(message)) + message)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    print('STEP render error:', str(error), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path, nargs='?')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--serve', action='store_true')
    options = parser.parse_args()
    if options.serve:
        serve()
    else:
        if options.source is None or options.output is None:
            parser.error('source and --output are required')
        renderer = Renderer()
        renderer.render(options.source, options.output)
        renderer.window.Finalize()
