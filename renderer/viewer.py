import os
import sys
import time
from pathlib import Path

import vtk
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS


def load_model(path):
    if Path(path).suffix.lower() == '.stl':
        reader = vtk.vtkSTLReader()
        reader.SetFileName(str(path))
        reader.MergingOn()
        reader.Update()
        data = reader.GetOutput()
        if reader.GetErrorCode() or not data.GetNumberOfCells():
            raise ValueError('Cannot read this STL file or it has no surfaces.')
        result = vtk.vtkPolyData()
        result.ShallowCopy(data)
        return result
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError('Cannot read this STEP file.')
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape.IsNull():
        raise ValueError('The file has no model.')
    BRepMesh_IncrementalMesh(shape, 0.001, True, 0.25, True).Perform()
    points, cells = vtk.vtkPoints(), vtk.vtkCellArray()
    faces = TopExp_Explorer(shape, TopAbs_FACE)
    while faces.More():
        face = TopoDS.Face(faces.Current())
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is not None:
            offset = points.GetNumberOfPoints()
            transform = location.Transformation()
            for i in range(1, mesh.NbNodes() + 1):
                p = mesh.Node(i).Transformed(transform)
                points.InsertNextPoint(p.X(), p.Y(), p.Z())
            for i in range(1, mesh.NbTriangles() + 1):
                indices = list(mesh.Triangle(i).Get())
                if face.Orientation() == TopAbs_REVERSED:
                    indices.reverse()
                cells.InsertNextCell(3)
                for index in indices:
                    cells.InsertCellPoint(offset + index - 1)
        faces.Next()
    if not cells.GetNumberOfCells():
        raise ValueError('The file has no surfaces to show.')
    data = vtk.vtkPolyData()
    data.SetPoints(points)
    data.SetPolys(cells)
    return data


def main():
    args = sys.argv[1:]
    smoke = '--smoke-test' in args
    args = [a for a in args if a != '--smoke-test']
    if not args:
        args = os.environ.get('NAUTILUS_SCRIPT_SELECTED_FILE_PATHS', '').splitlines()
    paths = [Path(p).absolute() for p in args if Path(p).suffix.lower() in ('.step', '.stp', '.stl')]
    if not paths:
        raise ValueError('Select a STEP, STP, or STL file first.')
    renderer = vtk.vtkRenderer()
    renderer.SetBackground(0.08, 0.10, 0.15)
    renderer.SetBackground2(0.20, 0.25, 0.32)
    renderer.GradientBackgroundOn()
    for path in paths:
        normals = vtk.vtkPolyDataNormals()
        normals.SetInputData(load_model(path))
        normals.SetFeatureAngle(45)
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(normals.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(0.50, 0.74, 0.93)
        actor.GetProperty().SetSpecular(0.35)
        actor.GetProperty().SetSpecularPower(35)
        renderer.AddActor(actor)
    window = vtk.vtkRenderWindow()
    window.SetWindowName('Spin STEP model — ' + ', '.join(p.name for p in paths))
    window.SetSize(1000, 760)
    window.AddRenderer(renderer)
    interactor = vtk.vtkRenderWindowInteractor()
    interactor.SetRenderWindow(window)
    interactor.SetInteractorStyle(vtk.vtkInteractorStyleTrackballCamera())
    label = vtk.vtkTextActor()
    label.SetInput('Space: stop/start rotation   |   Drag: rotate   |   Wheel: zoom   |   R: reset   |   Esc: close')
    label.SetPosition(18, 18)
    label.GetTextProperty().SetFontSize(15)
    renderer.AddViewProp(label)
    camera = renderer.GetActiveCamera()
    camera.SetPosition(1, -1, 0.7)
    camera.SetViewUp(0, 0, 1)
    renderer.ResetCamera()
    state = {'spin': True, 'drag': False, 'last': time.monotonic(), 'frames': 0}

    def tick(obj, event):
        now = time.monotonic()
        delta = min(now - state['last'], 0.1)
        state['last'] = now
        if state['spin'] and not state['drag']:
            camera.Azimuth(24 * delta)
            renderer.ResetCameraClippingRange()
            window.Render()
        state['frames'] += 1
        if smoke and state['frames'] >= 20:
            print('PASS: STEP load, 3D render, and rotation timer', flush=True)
            interactor.TerminateApp()

    def key(obj, event):
        symbol = obj.GetKeySym().lower()
        if symbol == 'space':
            state['spin'] = not state['spin']
        elif symbol == 'escape':
            interactor.TerminateApp()
        elif symbol == 'r':
            renderer.ResetCamera()
            window.Render()

    def press(obj, event):
        state['drag'] = True

    def release(obj, event):
        state['drag'] = False

    interactor.AddObserver('TimerEvent', tick)
    interactor.AddObserver('KeyPressEvent', key)
    interactor.AddObserver('StartInteractionEvent', press)
    interactor.AddObserver('EndInteractionEvent', release)
    interactor.Initialize()
    window.Render()
    interactor.CreateRepeatingTimer(33)
    interactor.Start()
    window.Finalize()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        import subprocess
        if '--smoke-test' not in sys.argv:
            subprocess.run(['zenity', '--error', '--title=Spin STEP model', '--text=' + str(error)])
        raise
